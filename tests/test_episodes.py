"""Independent unit tests for non-overlapping episode network trace windows."""

import copy
from dataclasses import FrozenInstanceError, fields, is_dataclass
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import ml.environments.episodes as episodes_module
from ml.environments.episodes import Window, iter_windows, load_window
from ml.environments.trace_clock import TraceExhausted, finish_time_exact_s
from ml.environments.trace_csv import load_trace_csv


def _write_trace_csv(
    folder: Path,
    rel_path: str,
    rates: list[str],
    *,
    bom: bool = False,
    crlf: bool = False,
) -> tuple[Path, str]:
    eol = "\r\n" if crlf else "\n"
    lines = ["second,rate_mbps"] + [f"{i},{val}" for i, val in enumerate(rates)]
    text = eol.join(lines) + eol
    payload = ("\ufeff" + text if bom else text).encode("utf-8")
    target = folder / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return target, sha256(payload).hexdigest()


class TestEpisodeWindows(unittest.TestCase):
    def test_window_dataclass_contract_and_default_duration(self) -> None:
        self.assertTrue(is_dataclass(Window))
        self.assertEqual(
            tuple(f.name for f in fields(Window)),
            ("source", "group", "split", "file", "sha256", "start_s", "duration_s"),
        )

        manifest = {
            "version": 1,
            "index_sha256": "0" * 64,
            "logs": [
                {
                    "source": "norway/bus.a-b/report.log",
                    "group": "bus.a-b",
                    "split": "train",
                    "files": [
                        {"file": "s0.csv", "seconds": 0, "sha256": "a" * 64},
                        {"file": "s191.csv", "seconds": 191, "sha256": "b" * 64},
                        {"file": "s192.csv", "seconds": 192, "sha256": "c" * 64},
                        {"file": "s383.csv", "seconds": 383, "sha256": "d" * 64},
                        {"file": "s384.csv", "seconds": 384, "sha256": "e" * 64},
                    ],
                }
            ],
        }
        snapshot = copy.deepcopy(manifest)

        windows = list(iter_windows(manifest))
        self.assertEqual(manifest, snapshot)
        self.assertEqual(
            windows,
            [
                Window("norway/bus.a-b/report.log", "bus.a-b", "train", "s192.csv", "c" * 64, 0, 192),
                Window("norway/bus.a-b/report.log", "bus.a-b", "train", "s383.csv", "d" * 64, 0, 192),
                Window("norway/bus.a-b/report.log", "bus.a-b", "train", "s384.csv", "e" * 64, 0, 192),
                Window("norway/bus.a-b/report.log", "bus.a-b", "train", "s384.csv", "e" * 64, 192, 192),
            ],
        )

        with self.assertRaises(FrozenInstanceError):
            windows[0].start_s = 1  # type: ignore[misc]

    def test_boundaries_fragmentation_multi_split_and_excluded(self) -> None:
        manifest = {
            "version": 1,
            "index_sha256": "1" * 64,
            "logs": [
                {
                    "source": "ghent/logs_all.zip!report_1.log",
                    "group": "ghent",
                    "split": "external_test",
                    "files": [
                        {"file": "g0.csv", "seconds": 10, "sha256": "1" * 64},
                    ],
                },
                {
                    "source": "norway/car.oslo-grimstad/bad.log",
                    "group": "car.grimstad-oslo",
                    "split": "excluded",
                    "files": [],
                },
                {
                    "source": "norway/car.oslo-grimstad/bad_with_files.log",
                    "group": "car.grimstad-oslo",
                    "split": "excluded",
                    "files": [
                        {"file": "ignored.csv", "seconds": 25, "sha256": "2" * 64},
                    ],
                },
                {
                    "source": "norway/train.vestby-oslo/fragmented.log",
                    "group": "train.oslo-vestby",
                    "split": "validation",
                    "files": [
                        {"file": "f0.csv", "seconds": 3, "sha256": "3" * 64},
                        {"file": "f1.csv", "seconds": 4, "sha256": "4" * 64},
                        {"file": "f2.csv", "seconds": 2, "sha256": "5" * 64},
                        {"file": "f3.csv", "seconds": 11, "sha256": "6" * 64},
                        {"file": "f4.csv", "seconds": 5, "sha256": "7" * 64},
                    ],
                },
                {
                    "source": "norway/metro.jernbanetorget-kalbakken/m1.log",
                    "group": "metro.jernbanetorget-kalbakken",
                    "split": "test",
                    "files": [
                        {"file": "m0.csv", "seconds": 6, "sha256": "8" * 64},
                    ],
                },
                {
                    "source": "custom/route/extra.log",
                    "group": "custom.group",
                    "split": "custom_split",
                    "files": [
                        {"file": "c0.csv", "seconds": 15, "sha256": "9" * 64},
                    ],
                },
            ],
        }
        original = copy.deepcopy(manifest)

        # Fragments f0 (3 s) + f1 (4 s) + f2 (2 s) = 9 s total, yet each is < 5 s,
        # so none may be concatenated into a 5 s window.
        windows = list(iter_windows(manifest, window_s=5))
        self.assertEqual(manifest, original)
        self.assertEqual(
            windows,
            [
                Window("ghent/logs_all.zip!report_1.log", "ghent", "external_test", "g0.csv", "1" * 64, 0, 5),
                Window("ghent/logs_all.zip!report_1.log", "ghent", "external_test", "g0.csv", "1" * 64, 5, 5),
                Window("norway/train.vestby-oslo/fragmented.log", "train.oslo-vestby", "validation", "f3.csv", "6" * 64, 0, 5),
                Window("norway/train.vestby-oslo/fragmented.log", "train.oslo-vestby", "validation", "f3.csv", "6" * 64, 5, 5),
                Window("norway/train.vestby-oslo/fragmented.log", "train.oslo-vestby", "validation", "f4.csv", "7" * 64, 0, 5),
                Window("norway/metro.jernbanetorget-kalbakken/m1.log", "metro.jernbanetorget-kalbakken", "test", "m0.csv", "8" * 64, 0, 5),
                Window("custom/route/extra.log", "custom.group", "custom_split", "c0.csv", "9" * 64, 0, 5),
                Window("custom/route/extra.log", "custom.group", "custom_split", "c0.csv", "9" * 64, 5, 5),
                Window("custom/route/extra.log", "custom.group", "custom_split", "c0.csv", "9" * 64, 10, 5),
            ],
        )

        # window_s = 1 yields every individual second in exact order.
        single_sec = list(iter_windows({"logs": [manifest["logs"][4]]}, window_s=1))
        self.assertEqual([w.start_s for w in single_sec], [0, 1, 2, 3, 4, 5])
        self.assertTrue(all(w.duration_s == 1 for w in single_sec))

        # Empty logs list yields nothing.
        self.assertEqual(list(iter_windows({"logs": []}, window_s=4)), [])

    def test_iter_windows_validation_on_iteration(self) -> None:
        valid_manifest = {
            "logs": [
                {
                    "source": "norway/bus.a-b/r.log",
                    "group": "bus.a-b",
                    "split": "train",
                    "files": [{"file": "a.csv", "seconds": 10, "sha256": "a" * 64}],
                }
            ]
        }

        for bad_window in (0, -1, -192, True, False, 1.0, 192.0, Fraction(192, 1), "192", None):
            with self.subTest(bad_window=bad_window):
                gen = iter_windows(valid_manifest, window_s=bad_window)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    next(gen)

        # Invalid window_s must still raise even when logs is empty.
        gen_empty = iter_windows({"logs": []}, window_s=0)
        with self.assertRaises(ValueError):
            next(gen_empty)

        for bad_seconds in (-1, -50, True, False, 0.0, 10.0, Fraction(10, 1), "10", None):
            with self.subTest(bad_seconds=bad_seconds):
                manifest = {
                    "logs": [
                        {
                            "source": "norway/bus.a-b/ok.log",
                            "group": "bus.a-b",
                            "split": "train",
                            "files": [{"file": "ok.csv", "seconds": 10, "sha256": "a" * 64}],
                        },
                        {
                            "source": "norway/bus.a-b/bad.log",
                            "group": "bus.a-b",
                            "split": "train",
                            "files": [{"file": "bad.csv", "seconds": bad_seconds, "sha256": "b" * 64}],
                        },
                    ]
                }
                gen = iter_windows(manifest, window_s=5)
                with self.assertRaises(ValueError):
                    next(gen)

        for bad_manifest in (
            None,
            [],
            {},
            {"logs": "not-a-list"},
            {"logs": ["not-a-dict"]},
            {"logs": [{"source": "s", "group": "g", "split": "train"}]},
            {"logs": [{"source": 1, "group": "g", "split": "train", "files": []}]},
            {"logs": [{"source": "s", "group": "g", "split": "train", "files": "bad"}]},
            {"logs": [{"source": "s", "group": "g", "split": "train", "files": [{}]}]},
        ):
            with self.subTest(bad_manifest=bad_manifest):
                gen = iter_windows(bad_manifest, window_s=5)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    next(gen)

    def test_load_window_slicing_zeros_types_and_load_trace_csv_delegation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, h_mix = _write_trace_csv(
                root,
                "mix.csv",
                ["0", "0.30", "2.00", "0.00", "1.25", "0", "4.0", "0.75", "3"],
                bom=True,
                crlf=True,
            )
            _, h_zero = _write_trace_csv(
                root,
                "sub/all_zero.csv",
                ["0", "0.0", "0.00", "0"],
            )
            _, h_short = _write_trace_csv(
                root,
                "short.csv",
                ["5.5", "6.0", "7.5"],
            )

            manifest = {
                "version": 1,
                "index_sha256": "f" * 64,
                "logs": [
                    {
                        "source": "norway/bus.a-b/r1.log",
                        "group": "bus.a-b",
                        "split": "train",
                        "files": [
                            {"file": "mix.csv", "seconds": 9, "sha256": h_mix},
                            {"file": "short.csv", "seconds": 3, "sha256": h_short},
                        ],
                    },
                    {
                        "source": "ghent/logs_all.zip!outage.log",
                        "group": "ghent",
                        "split": "external_test",
                        "files": [
                            {"file": "sub/all_zero.csv", "seconds": 4, "sha256": h_zero},
                        ],
                    },
                ],
            }

            windows = list(iter_windows(manifest, window_s=4))
            self.assertEqual(len(windows), 3)
            self.assertEqual(
                [(w.file, w.start_s, w.duration_s, w.split) for w in windows],
                [
                    ("mix.csv", 0, 4, "train"),
                    ("mix.csv", 4, 4, "train"),
                    ("sub/all_zero.csv", 0, 4, "external_test"),
                ],
            )

            with mock.patch.object(
                episodes_module, "load_trace_csv", wraps=load_trace_csv
            ) as spy:
                w0 = load_window(root, windows[0])
                w1 = load_window(str(root), windows[1])
                w2 = load_window(root, windows[2])
                self.assertEqual(spy.call_count, 3)

            self.assertEqual(w0, (0, 0.3, 2, 0))
            self.assertEqual(tuple(type(v) for v in w0), (int, float, int, int))
            self.assertEqual(w1, (1.25, 0, 4, 0.75))
            self.assertEqual(tuple(type(v) for v in w1), (float, int, int, float))
            # All-zero outage window is retained without filtering.
            self.assertEqual(w2, (0, 0, 0, 0))
            self.assertEqual(tuple(type(v) for v in w2), (int, int, int, int))

            # A 4-second network window does not guarantee completing a 4-second video.
            with self.assertRaises(TraceExhausted):
                finish_time_exact_s(w2, 0, 1)

            # Exact end slice [8, 9) succeeds while [8, 10) exceeds bounds.
            tail_window = Window("src", "grp", "train", "mix.csv", h_mix, 8, 1)
            self.assertEqual(load_window(root, tail_window), (3,))
            with self.assertRaises(ValueError):
                load_window(root, Window("src", "grp", "train", "mix.csv", h_mix, 8, 2))

    def test_load_window_hash_bounds_and_invalid_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, digest = _write_trace_csv(root, "trace.csv", ["1.0", "0", "2.5", "3"])

            valid = Window("src", "grp", "train", "trace.csv", digest, 1, 3)
            self.assertEqual(load_window(root, valid), (0, 2.5, 3))

            # Bad SHA-256 values (wrong hex, uppercase, empty, non-str).
            wrong_hex = ("0" if digest[0] != "0" else "1") + digest[1:]
            for bad_hash in (wrong_hex, digest.upper(), "", None, 123):
                with self.subTest(bad_hash=bad_hash):
                    w = Window("src", "grp", "train", "trace.csv", bad_hash, 0, 2)  # type: ignore[arg-type]
                    with self.assertRaises(ValueError):
                        load_window(root, w)

            # Invalid start_s (negative, float, bool, Fraction, str, None).
            for bad_start in (-1, -100, True, False, 0.0, 1.5, Fraction(0, 1), "0", None):
                with self.subTest(bad_start=bad_start):
                    w = Window("src", "grp", "train", "trace.csv", digest, bad_start, 2)  # type: ignore[arg-type]
                    with self.assertRaises(ValueError):
                        load_window(root, w)

            # Invalid duration_s (zero, negative, float, bool, Fraction, str, None).
            for bad_dur in (0, -1, -4, True, False, 1.0, 2.5, Fraction(2, 1), "2", None):
                with self.subTest(bad_dur=bad_dur):
                    w = Window("src", "grp", "train", "trace.csv", digest, 0, bad_dur)  # type: ignore[arg-type]
                    with self.assertRaises(ValueError):
                        load_window(root, w)

            # Out-of-bounds slices must raise ValueError (never truncate, loop, or concat).
            for start_s, dur_s in ((0, 5), (1, 4), (3, 2), (4, 1), (10, 1), (10**100, 1)):
                with self.subTest(bounds=(start_s, dur_s)):
                    w = Window("src", "grp", "train", "trace.csv", digest, start_s, dur_s)
                    with self.assertRaises(ValueError):
                        load_window(root, w)

            # Bad folder or window object types.
            for bad_folder in (None, 123, True, b"."):
                with self.subTest(bad_folder=bad_folder):
                    with self.assertRaises(ValueError):
                        load_window(bad_folder, valid)  # type: ignore[arg-type]
            for bad_window in (None, {}, ("src", "grp", "train", "trace.csv", digest, 0, 2)):
                with self.subTest(bad_window=bad_window):
                    with self.assertRaises(ValueError):
                        load_window(root, bad_window)  # type: ignore[arg-type]

            # Path traversal, absolute path, empty path rejected.
            outside_path, outside_hash = _write_trace_csv(root, "outside.csv", ["1", "2"])
            sub = root / "nested"
            sub.mkdir()
            for bad_rel in ("", ".", "../outside.csv", str(outside_path), "/outside.csv"):
                with self.subTest(bad_rel=bad_rel):
                    w = Window("src", "grp", "train", bad_rel, outside_hash, 0, 2)
                    with self.assertRaises(ValueError):
                        load_window(sub, w)

            # Missing file raises FileNotFoundError.
            missing = Window("src", "grp", "train", "missing.csv", digest, 0, 2)
            with self.assertRaises(FileNotFoundError):
                load_window(root, missing)

            # Corrupt CSV that matches its own SHA-256 still fails load_trace_csv validation.
            bad_csv = root / "bad_format.csv"
            bad_payload = b"second,rate_mbps\n0,-1.0\n1,2.0\n"
            bad_csv.write_bytes(bad_payload)
            bad_csv_hash = sha256(bad_payload).hexdigest()
            with self.assertRaises(ValueError):
                load_window(root, Window("src", "grp", "train", "bad_format.csv", bad_csv_hash, 0, 2))

            # Tampering with a single byte on disk breaks SHA-256 verification.
            path.write_bytes(path.read_bytes() + b"\n")
            with self.assertRaises(ValueError):
                load_window(root, valid)


if __name__ == "__main__":
    unittest.main()
