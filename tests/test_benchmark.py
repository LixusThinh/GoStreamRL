"""Offline synthetic unit tests for the paired baseline benchmark."""

from fractions import Fraction
from hashlib import sha256
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from ml.environments.abr import BITRATES_KBPS
from ml.environments.episodes import iter_windows, load_window
import ml.evaluation.benchmark as benchmark_module
from ml.evaluation.benchmark import (
    ALLOWED_SPLITS,
    BENCHMARK_VERSION,
    BUFFER_CAPACITY_S,
    CBR_SEGMENT_SIZES_BYTES,
    SEGMENT_COUNT,
    SEGMENT_DURATION_S,
    SLICE_START_S,
    SPLITS_V1_SHA256,
    WEIGHTING,
    WINDOW_S,
    benchmark_split,
    cbr_video_segments,
    load_verified_manifest,
    run_benchmark,
    serialize_benchmark,
)
from ml.evaluation.paired import Scenario, compare_baselines

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_SCRIPT = REPO_ROOT / "scripts" / "benchmark_baselines.py"
POLICY_ORDER = [
    "FixedPolicy",
    "ThroughputPolicy",
    "LinearBufferPolicy",
    "NominalBolaPolicy",
]
SUMMARY_KEYS = {
    "policy",
    "completed",
    "exhausted",
    "matched",
    "mean_qoe_per_segment",
    "mean_bitrate_kbps",
    "mean_rebuffer_ratio",
    "mean_startup_s",
    "mean_switch_count",
}
ROW_KEYS = {
    "scenario",
    "source",
    "group",
    "policy",
    "exhausted_at",
    "qoe_per_segment",
    "bitrate_kbps",
    "rebuffer_ratio",
    "startup_s",
    "switch_count",
}


def _write_trace_csv(folder: Path, rel_path: str, rates: list[str]) -> tuple[Path, str]:
    lines = ["second,rate_mbps"] + [f"{i},{val}" for i, val in enumerate(rates)]
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    target = folder / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return target, sha256(payload).hexdigest()


def _write_manifest(folder: Path, manifest: dict) -> tuple[Path, str]:
    payload = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    path = folder / "splits-synthetic.json"
    path.write_bytes(payload)
    return path, sha256(payload).hexdigest()


def _build_synthetic_fixture(root: Path) -> tuple[Path, Path, str, dict]:
    traces_dir = root / "traces"
    traces_dir.mkdir()

    # Window 0: fast steady 6 Mbps (all 4 complete).
    # Window 1: drops from 2 Mbps to 0.4 Mbps (FixedPolicy completes, higher policies exhaust).
    # Plus a 16-second tail that iter_windows(window_s=192) must drop without looping/concat.
    train_multi_rates = ["6.0"] * 192 + ["2.0"] * 100 + ["0.4"] * 92 + ["5.0"] * 16
    _, h_train_multi = _write_trace_csv(traces_dir, "train_multi.csv", train_multi_rates)

    # All 4 policies complete with stalls/switches after a 10-second outage.
    train_stall_rates = ["1.5"] * 60 + ["0"] * 10 + ["4.0"] * 122
    _, h_train_stall = _write_trace_csv(traces_dir, "train_stall.csv", train_stall_rates)

    # Validation window 0: total outage (all 4 exhaust at segment 0).
    _, h_val_zero = _write_trace_csv(traces_dir, "val_zero.csv", ["0"] * 192)

    # Validation window 1: partial exhaustion (FixedPolicy completes, others exhaust -> 0 matched).
    val_partial_rates = ["2.0"] * 100 + ["0.4"] * 92
    _, h_val_partial = _write_trace_csv(traces_dir, "val_partial.csv", val_partial_rates)

    manifest = {
        "version": 1,
        "index_sha256": "0" * 64,
        "logs": [
            {
                "source": "norway/bus.a-b/run1.log",
                "group": "bus.a-b",
                "split": "train",
                "files": [
                    {"file": "train_multi.csv", "seconds": len(train_multi_rates), "sha256": h_train_multi},
                ],
            },
            {
                "source": "norway/car.c-d/run2.log",
                "group": "car.c-d",
                "split": "train",
                "files": [
                    {"file": "train_stall.csv", "seconds": len(train_stall_rates), "sha256": h_train_stall},
                ],
            },
            {
                "source": "norway/train.oslo-vestby/val1.log",
                "group": "train.oslo-vestby",
                "split": "validation",
                "files": [
                    {"file": "val_zero.csv", "seconds": 192, "sha256": h_val_zero},
                    {"file": "val_partial.csv", "seconds": 192, "sha256": h_val_partial},
                ],
            },
            {
                "source": "norway/metro.jernbanetorget-kalbakken/test1.log",
                "group": "metro.jernbanetorget-kalbakken",
                "split": "test",
                "files": [
                    {"file": "missing_test.csv", "seconds": 384, "sha256": "1" * 64},
                ],
            },
            {
                "source": "ghent/logs_all.zip!report_1.log",
                "group": "ghent",
                "split": "external_test",
                "files": [
                    {"file": "missing_ghent.csv", "seconds": 384, "sha256": "2" * 64},
                ],
            },
            {
                "source": "norway/car.oslo-grimstad/quarantined.log",
                "group": "car.grimstad-oslo",
                "split": "excluded",
                "files": [
                    {"file": "missing_excluded.csv", "seconds": 384, "sha256": "3" * 64},
                ],
            },
        ],
    }
    manifest_path, digest = _write_manifest(root, manifest)
    return manifest_path, traces_dir, digest, manifest


class TestBaselineBenchmark(unittest.TestCase):
    def test_default_cbr_video_and_constants(self) -> None:
        self.assertEqual(BENCHMARK_VERSION, 1)
        self.assertEqual(ALLOWED_SPLITS, ("train", "validation"))
        self.assertEqual(WINDOW_S, 192)
        self.assertEqual(SLICE_START_S, 0)
        self.assertEqual(BUFFER_CAPACITY_S, 30)
        self.assertEqual(SEGMENT_COUNT, 48)
        self.assertEqual(SEGMENT_DURATION_S, 4)
        self.assertEqual(
            SPLITS_V1_SHA256,
            "d9cdaca10a5aaddf93ef5fb2eadca6b1c677998514d2fa955d2c8d97d262e88f",
        )
        self.assertEqual(
            CBR_SEGMENT_SIZES_BYTES,
            (150_000, 375_000, 600_000, 925_000, 1_425_000, 2_150_000),
        )
        self.assertEqual(CBR_SEGMENT_SIZES_BYTES, tuple(b * 500 for b in BITRATES_KBPS))

        segments = cbr_video_segments()
        self.assertEqual(len(segments), 48)
        self.assertTrue(all(row == (CBR_SEGMENT_SIZES_BYTES, 4) for row in segments))

        for bad in (0, -1, True, False, 4.0, "48", None):
            with self.subTest(bad_count=bad):
                with self.assertRaises(ValueError):
                    cbr_video_segments(segment_count=bad)  # type: ignore[arg-type]
            with self.subTest(bad_duration=bad):
                with self.assertRaises(ValueError):
                    cbr_video_segments(segment_duration_s=bad)  # type: ignore[arg-type]

    def test_partial_and_total_exhaustion_metrics_ordering_and_delegation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, traces_dir, digest, manifest = _build_synthetic_fixture(root)

            with (
                mock.patch.object(
                    benchmark_module, "iter_windows", wraps=iter_windows
                ) as spy_iter,
                mock.patch.object(
                    benchmark_module, "load_window", wraps=load_window
                ) as spy_load,
                mock.patch.object(
                    benchmark_module, "compare_baselines", wraps=compare_baselines
                ) as spy_compare,
            ):
                report = run_benchmark(
                    manifest_path,
                    traces_dir,
                    expected_sha256=digest,
                )

            self.assertEqual(spy_iter.call_count, 2)
            self.assertEqual(spy_compare.call_count, 2)
            # Only 3 train + 2 validation windows were loaded; test/external_test/excluded untouched.
            self.assertEqual(spy_load.call_count, 5)
            loaded_splits = {call.args[1].split for call in spy_load.call_args_list}
            self.assertEqual(loaded_splits, {"train", "validation"})

            self.assertEqual(set(report.keys()), {"config", "train", "validation"})
            config = report["config"]
            self.assertEqual(config["version"], 1)
            self.assertEqual(config["manifest_sha256"], digest)
            self.assertEqual(config["ladder_kbps"], list(BITRATES_KBPS))
            self.assertEqual(config["buffer_capacity_s"], 30)
            self.assertEqual(config["window_s"], 192)
            self.assertEqual(config["start_s"], 0)
            self.assertEqual(config["weighting"], WEIGHTING)
            self.assertEqual(
                config["video"],
                {
                    "kind": "synthetic_cbr",
                    "segment_count": 48,
                    "segment_duration_s": 4,
                    "total_duration_s": 192,
                    "segment_sizes_bytes": list(CBR_SEGMENT_SIZES_BYTES),
                },
            )

            segments = cbr_video_segments()
            for split_name in ("train", "validation"):
                split_data = report[split_name]
                self.assertEqual(set(split_data.keys()), {"rows", "summaries", "matched_names"})

                windows = [w for w in iter_windows(manifest, window_s=192) if w.split == split_name]
                ref_scenarios = [
                    Scenario(
                        name=f"{w.file}@{w.start_s}",
                        rates_mbps=load_window(traces_dir, w),
                        segments=segments,
                        start_s=0,
                        capacity_s=30,
                    )
                    for w in windows
                ]
                ref = compare_baselines(ref_scenarios)
                windows_by_name = {f"{w.file}@{w.start_s}": w for w in windows}

                self.assertEqual(split_data["matched_names"], list(ref.matched_names))
                self.assertEqual([s["policy"] for s in split_data["summaries"]], POLICY_ORDER)
                self.assertEqual(
                    [(r["scenario"], r["policy"]) for r in split_data["rows"]],
                    [(r.scenario, r.policy) for r in ref.rows],
                )

                for got_row, ref_row in zip(split_data["rows"], ref.rows):
                    self.assertEqual(set(got_row.keys()), ROW_KEYS)
                    w = windows_by_name[ref_row.scenario]
                    self.assertEqual(got_row["scenario"], ref_row.scenario)
                    self.assertEqual(got_row["source"], w.source)
                    self.assertEqual(got_row["group"], w.group)
                    self.assertEqual(got_row["policy"], ref_row.policy)
                    if ref_row.episode is None:
                        self.assertIs(type(got_row["exhausted_at"]), int)
                        self.assertEqual(got_row["exhausted_at"], ref_row.exhausted_at)
                        for metric in (
                            "qoe_per_segment",
                            "bitrate_kbps",
                            "rebuffer_ratio",
                            "startup_s",
                            "switch_count",
                        ):
                            self.assertIsNone(got_row[metric])
                    else:
                        ep = ref_row.episode
                        self.assertIsNone(got_row["exhausted_at"])
                        self.assertEqual(got_row["qoe_per_segment"], ep.qoe.mean_qoe)
                        self.assertEqual(
                            got_row["bitrate_kbps"],
                            float(Fraction(sum(ep.bitrates_kbps), len(ep.bitrates_kbps))),
                        )
                        self.assertEqual(got_row["rebuffer_ratio"], float(ep.qoe.rebuffer_ratio))
                        self.assertEqual(got_row["startup_s"], float(ep.playback.startup_s))
                        self.assertIs(type(got_row["switch_count"]), int)
                        self.assertEqual(got_row["switch_count"], ep.qoe.switch_count)

                for got_sum, ref_sum in zip(split_data["summaries"], ref.summaries):
                    self.assertEqual(set(got_sum.keys()), SUMMARY_KEYS)
                    self.assertEqual(got_sum["policy"], ref_sum.policy)
                    self.assertEqual(got_sum["completed"], ref_sum.completed)
                    self.assertEqual(got_sum["exhausted"], ref_sum.exhausted)
                    self.assertEqual(got_sum["matched"], ref_sum.matched)
                    if ref_sum.matched == 0:
                        for key in (
                            "mean_qoe_per_segment",
                            "mean_bitrate_kbps",
                            "mean_rebuffer_ratio",
                            "mean_startup_s",
                            "mean_switch_count",
                        ):
                            self.assertIsNone(got_sum[key])
                    else:
                        self.assertEqual(
                            got_sum["mean_qoe_per_segment"], ref_sum.mean_qoe_per_segment
                        )
                        self.assertEqual(
                            got_sum["mean_bitrate_kbps"], float(ref_sum.mean_bitrate_kbps)
                        )
                        self.assertEqual(
                            got_sum["mean_rebuffer_ratio"], float(ref_sum.mean_rebuffer_ratio)
                        )
                        self.assertEqual(
                            got_sum["mean_startup_s"], float(ref_sum.mean_startup_s)
                        )
                        self.assertEqual(
                            got_sum["mean_switch_count"], float(ref_sum.mean_switch_count)
                        )

            # Verify partial exhaustion in train specifically:
            # train_multi.csv@192 is partially exhausted, so only 2 windows are matched.
            train = report["train"]
            self.assertEqual(train["matched_names"], ["train_multi.csv@0", "train_stall.csv@0"])
            train_summaries = {s["policy"]: s for s in train["summaries"]}
            self.assertEqual(train_summaries["FixedPolicy"]["completed"], 3)
            self.assertEqual(train_summaries["FixedPolicy"]["exhausted"], 0)
            self.assertEqual(train_summaries["FixedPolicy"]["matched"], 2)
            # At least one baseline exhausted on train_multi.csv@192.
            self.assertTrue(any(s["exhausted"] == 1 for s in train["summaries"]))

            # Verify FixedPolicy mean_startup_s excludes the unmatched train_multi.csv@192 window.
            fixed_train_rows = {
                r["scenario"]: r for r in train["rows"] if r["policy"] == "FixedPolicy"
            }
            matched_startups = [
                fixed_train_rows[name]["startup_s"] for name in train["matched_names"]
            ]
            all_three_startups = [r["startup_s"] for r in fixed_train_rows.values()]
            self.assertEqual(
                train_summaries["FixedPolicy"]["mean_startup_s"],
                math.fsum(matched_startups) / 2,
            )
            self.assertNotEqual(
                train_summaries["FixedPolicy"]["mean_startup_s"],
                math.fsum(all_three_startups) / 3,
            )

            # Verify total exhaustion / empty matched set in validation:
            val = report["validation"]
            self.assertEqual(val["matched_names"], [])
            val_zero_rows = [r for r in val["rows"] if r["scenario"] == "val_zero.csv@0"]
            self.assertEqual(len(val_zero_rows), 4)
            for r in val_zero_rows:
                self.assertEqual(r["exhausted_at"], 0)
                self.assertIsNone(r["qoe_per_segment"])
                self.assertIsNone(r["bitrate_kbps"])
                self.assertIsNone(r["rebuffer_ratio"])
                self.assertIsNone(r["startup_s"])
                self.assertIsNone(r["switch_count"])

            val_summaries = {s["policy"]: s for s in val["summaries"]}
            self.assertEqual(val_summaries["FixedPolicy"]["completed"], 1)
            self.assertEqual(val_summaries["FixedPolicy"]["exhausted"], 1)
            for s in val["summaries"]:
                self.assertEqual(s["matched"], 0)
                self.assertEqual(s["completed"] + s["exhausted"], 2)
                self.assertIsNone(s["mean_qoe_per_segment"])
                self.assertIsNone(s["mean_bitrate_kbps"])
                self.assertIsNone(s["mean_rebuffer_ratio"])
                self.assertIsNone(s["mean_startup_s"])
                self.assertIsNone(s["mean_switch_count"])

    def test_split_filtering_rejects_test_external_and_excluded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, traces_dir, digest, manifest = _build_synthetic_fixture(root)

            # test, external_test, and excluded point to missing files; run_benchmark must succeed
            # without ever opening them.
            report = run_benchmark(manifest_path, traces_dir, expected_sha256=digest)
            self.assertEqual(set(report.keys()), {"config", "train", "validation"})
            all_sources = {
                row["source"]
                for split in ("train", "validation")
                for row in report[split]["rows"]
            }
            self.assertFalse(any("metro" in s or "ghent" in s or "quarantined" in s for s in all_sources))

            for forbidden in ("test", "external_test", "excluded", "", "TRAIN", "val", None):
                with self.subTest(forbidden=forbidden):
                    with self.assertRaises(ValueError):
                        benchmark_split(manifest, traces_dir, forbidden)  # type: ignore[arg-type]

    def test_repeatability_and_json_stability(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, traces_dir, digest, _ = _build_synthetic_fixture(root)

            first = run_benchmark(manifest_path, traces_dir, expected_sha256=digest)
            second = run_benchmark(manifest_path, traces_dir, expected_sha256=digest)
            self.assertEqual(first, second)

            json_first = serialize_benchmark(first)
            json_second = serialize_benchmark(second)
            self.assertEqual(json_first, json_second)
            self.assertTrue(json_first.endswith("\n"))
            self.assertNotIn("\r", json_first)
            self.assertEqual(json.loads(json_first), first)

    def test_cli_stdout_json_and_manifest_hash_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path, traces_dir, digest, manifest = _build_synthetic_fixture(root)

            cmd = [
                sys.executable,
                "-B",
                str(CLI_SCRIPT),
                "--manifest",
                str(manifest_path),
                "--traces-dir",
                str(traces_dir),
                "--expected-sha256",
                digest,
            ]
            run1 = subprocess.run(cmd, capture_output=True, check=False)
            run2 = subprocess.run(cmd, capture_output=True, check=False)
            self.assertEqual(run1.returncode, 0, msg=run1.stderr.decode("utf-8", "replace"))
            self.assertEqual(run2.returncode, 0, msg=run2.stderr.decode("utf-8", "replace"))
            self.assertEqual(run1.stderr, b"")
            self.assertEqual(run2.stderr, b"")
            self.assertEqual(run1.stdout, run2.stdout)
            self.assertFalse(run1.stdout.startswith(b"\xef\xbb\xbf"))
            self.assertNotIn(b"\r", run1.stdout)
            self.assertTrue(run1.stdout.endswith(b"\n"))

            stdout_text = run1.stdout.decode("utf-8")
            parsed = json.loads(stdout_text)
            expected = run_benchmark(manifest_path, traces_dir, expected_sha256=digest)
            self.assertEqual(parsed, expected)

            # Uppercase expected hash is accepted and normalized to lowercase in config.
            cmd_upper = cmd[:-1] + [digest.upper()]
            run_upper = subprocess.run(cmd_upper, capture_output=True, check=False)
            self.assertEqual(
                run_upper.returncode, 0, msg=run_upper.stderr.decode("utf-8", "replace")
            )
            self.assertEqual(run_upper.stdout, run1.stdout)
            self.assertEqual(
                json.loads(run_upper.stdout.decode("utf-8"))["config"]["manifest_sha256"],
                digest,
            )

            # Verify locked CLI defaults without running on the real dataset.
            import scripts.benchmark_baselines as cli_module

            self.assertEqual(
                cli_module.DEFAULT_MANIFEST,
                REPO_ROOT / "datasets" / "processed" / "splits-v1.json",
            )
            self.assertEqual(
                cli_module.DEFAULT_TRACES_DIR,
                REPO_ROOT / "datasets" / "processed" / "network-v1",
            )
            self.assertEqual(
                cli_module.SPLITS_V1_SHA256,
                "d9cdaca10a5aaddf93ef5fb2eadca6b1c677998514d2fa955d2c8d97d262e88f",
            )

            # Without --expected-sha256, CLI enforces the locked splits-v1.json hash and fails cleanly.
            cmd_default_hash = [
                sys.executable,
                "-B",
                str(CLI_SCRIPT),
                "--manifest",
                str(manifest_path),
                "--traces-dir",
                str(traces_dir),
            ]
            run_bad_default = subprocess.run(
                cmd_default_hash, capture_output=True, text=True, check=False
            )
            self.assertNotEqual(run_bad_default.returncode, 0)
            self.assertEqual(run_bad_default.stdout, "")
            self.assertIn("sha256 mismatch", run_bad_default.stderr)

            # Hash must be verified BEFORE JSON parsing: invalid JSON bytes + wrong hash raises
            # ValueError("manifest sha256 mismatch..."), not JSONDecodeError.
            garbage = root / "garbage.json"
            garbage.write_bytes(b"{not valid json")
            with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
                load_verified_manifest(garbage, expected_sha256=SPLITS_V1_SHA256)

            # Malformed expected hash strings are rejected.
            for bad_hash in ("", "abc", "g" * 64, digest[:-1], None, 123):
                with self.subTest(bad_hash=bad_hash):
                    with self.assertRaises(ValueError):
                        load_verified_manifest(manifest_path, expected_sha256=bad_hash)  # type: ignore[arg-type]

            # Missing validation windows raises ValueError rather than silently skipping.
            train_only_manifest = {
                "version": 1,
                "index_sha256": "0" * 64,
                "logs": [log for log in manifest["logs"] if log["split"] == "train"],
            }
            train_only_path, train_only_hash = _write_manifest(root, train_only_manifest)
            with self.assertRaises(ValueError):
                run_benchmark(train_only_path, traces_dir, expected_sha256=train_only_hash)

            # Tampering a trace CSV byte breaks load_window SHA-256 verification.
            tampered_csv = traces_dir / "train_stall.csv"
            tampered_csv.write_bytes(tampered_csv.read_bytes() + b"\n")
            with self.assertRaises(ValueError):
                run_benchmark(manifest_path, traces_dir, expected_sha256=digest)


if __name__ == "__main__":
    unittest.main()
