"""Independent specification tests for route-based trace splitting."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from scripts import split_traces


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_synthetic_snapshot(
    folder: Path,
    *,
    corrupt_csv_file: str | None = None,
    corrupt_part_hash: bool = False,
) -> tuple[Path, str, dict[str, bytes]]:
    """Build a synthetic S10-like network-v1 folder in tempfile."""
    folder.mkdir(parents=True, exist_ok=True)
    csv_payloads = {
        "trace_000_000.csv": b"second,rate_mbps\n0,1.000000\n1,2.000000\n",
        "trace_001_000.csv": b"second,rate_mbps\n0,0.000000\n1,3.000000\n",
        "trace_001_001.csv": b"second,rate_mbps\n0,1.500000\n",
        "trace_002_000.csv": b"second,rate_mbps\n0,4.000000\n1,4.000000\n2,4.000000\n",
        "trace_003_000.csv": b"second,rate_mbps\n0,2.000000\n",
        "trace_004_001.csv": b"second,rate_mbps\n0,5.000000\n1,5.000000\n",
        "trace_005_000.csv": b"second,rate_mbps\n0,6.000000\n",
    }
    for fname, raw in csv_payloads.items():
        if fname == corrupt_csv_file:
            (folder / fname).write_bytes(raw + b"tampered")
        else:
            (folder / fname).write_bytes(raw)

    def _part_entry(fname: str, seconds: int) -> dict:
        digest = _sha256(csv_payloads[fname])
        if corrupt_part_hash and fname == "trace_000_000.csv":
            digest = ("0" if digest[0] != "0" else "1") + digest[1:]
        return {
            "file": fname,
            "seconds": seconds,
            "sha256": digest,
            "start_ms": 0,
            "duration_ms": seconds * 1000,
            "gap_before_ms": 0,
            "adjusted_ms": 0,
            "input_bytes": 125_000 * seconds,
            "tail_ms": 0,
            "tail_bytes": 0,
        }

    index_obj = {
        "version": 1,
        "max_jitter_ms": 20,
        "logs": [
            {
                "source": "ghent/logs_all.zip!report_bicycle_0001.log",
                "raw_sha256": "a" * 64,
                "log_sha256": "b" * 64,
                "status": "converted",
                "reversed": False,
                "parts": [_part_entry("trace_000_000.csv", 2)],
            },
            {
                # Multi-part Norway tram log (reversed direction endpoint order).
                "source": "norway/tram.ljabru-jernbanetorget/report.2010-12-21_1134CET.log",
                "raw_sha256": "c" * 64,
                "log_sha256": "c" * 64,
                "status": "converted",
                "reversed": False,
                "parts": [
                    _part_entry("trace_001_000.csv", 2),
                    _part_entry("trace_001_001.csv", 1),
                ],
            },
            {
                # Bidirectional counterpart of tram above -> same normalized group.
                "source": "norway/tram.jernbanetorget-ljabru/report.2010-12-21_1200CET.log",
                "raw_sha256": "d" * 64,
                "log_sha256": "d" * 64,
                "status": "converted",
                "reversed": False,
                "parts": [_part_entry("trace_002_000.csv", 3)],
            },
            {
                # Railway train log -> validation split (normalized oslo-vestby).
                "source": "norway/train.vestby-oslo/report.2011-02-11_1729CET.log",
                "raw_sha256": "e" * 64,
                "log_sha256": "e" * 64,
                "status": "converted",
                "reversed": False,
                "parts": [_part_entry("trace_003_000.csv", 1)],
            },
            {
                # Metro log with a leading short (<1s) part without "file" plus a full part.
                "source": "norway/metro.kalbakken-jernbanetorget/report.2011-01-31_1935CET.log",
                "raw_sha256": "f" * 64,
                "log_sha256": "f" * 64,
                "status": "converted",
                "reversed": False,
                "parts": [
                    {
                        "start_ms": 0,
                        "duration_ms": 687,
                        "gap_before_ms": 0,
                        "adjusted_ms": 0,
                        "input_bytes": 90_654,
                        "seconds": 0,
                        "tail_ms": 687,
                        "tail_bytes": 90_654,
                    },
                    _part_entry("trace_004_001.csv", 2),
                ],
            },
            {
                # Quarantined car log -> split must become "excluded" with files == [].
                "source": "norway/car.oslo-grimstad/report.2011-04-21_1135CEST.log",
                "raw_sha256": "1" * 64,
                "log_sha256": "1" * 64,
                "status": "quarantined",
                "reason": "mixed or duplicate timestamps",
                "parts": [],
            },
            {
                # Train forward direction -> same normalized group as vestby-oslo.
                "source": "norway/train.oslo-vestby/report.2011-02-14_0644CET.log",
                "raw_sha256": "2" * 64,
                "log_sha256": "2" * 64,
                "status": "converted",
                "reversed": False,
                "parts": [_part_entry("trace_005_000.csv", 1)],
            },
        ],
    }
    index_bytes = (json.dumps(index_obj, indent=2) + "\n").encode("utf-8")
    (folder / "index.json").write_bytes(index_bytes)
    return folder, _sha256(index_bytes), csv_payloads


class TestSplitTraces(unittest.TestCase):
    def test_assignment_bidirectional_normalization_modes_ghent_and_invalid_sources(self) -> None:
        cases = [
            ("norway/bus.ljansbakken-oslo/report.2010-09-29_1823CEST.log", ("bus.ljansbakken-oslo", "train")),
            ("norway/car.snaroya-smestad/report.2011-02-14_2051CET.log", ("car.smestad-snaroya", "train")),
            ("norway/car.aarnes-elverum/report.2011-02-10_1611CET.log", ("car.aarnes-elverum", "train")),
            ("norway/car.oslo-grimstad/report.2011-04-21_1135CEST.log", ("car.grimstad-oslo", "train")),
            ("norway/ferry.nesoddtangen-oslo/report.2010-09-23_1001CEST.log", ("ferry.nesoddtangen-oslo", "train")),
            ("norway/tram.jernbanetorget-ljabru/report.2010-11-23_1515CET.log", ("tram.jernbanetorget-ljabru", "train")),
            ("norway/tram.ljabru-jernbanetorget/report.2010-12-21_1134CET.log", ("tram.jernbanetorget-ljabru", "train")),
            (
                "norway/tram.jernbanetorget-universitetssykehuset/report.2010-11-23_1606CET.log",
                ("tram.jernbanetorget-universitetssykehuset", "train"),
            ),
            ("norway/train.oslo-vestby/report.2011-02-14_0644CET.log", ("train.oslo-vestby", "validation")),
            ("norway/train.vestby-oslo/report.2011-02-11_1729CET.log", ("train.oslo-vestby", "validation")),
            ("norway/metro.kalbakken-jernbanetorget/report.2011-01-31_1935CET.log", ("metro.jernbanetorget-kalbakken", "test")),
            ("ghent/logs_all.zip!report_foot_0001.log", ("ghent", "external_test")),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(split_traces.assignment(source), expected)

        # Bidirectional pairs produce identical normalized group and split.
        self.assertEqual(
            split_traces.assignment("norway/train.oslo-vestby/report.2011-02-14_0644CET.log"),
            split_traces.assignment("norway/train.vestby-oslo/report.2011-02-11_1729CET.log"),
        )
        self.assertEqual(
            split_traces.assignment("norway/tram.jernbanetorget-ljabru/report.2010-11-23_1515CET.log"),
            split_traces.assignment("norway/tram.ljabru-jernbanetorget/report.2010-12-21_1134CET.log"),
        )

        # Unknown Norway modes, Ireland sources, malformed paths and traversal must raise ValueError.
        invalid_sources = [
            "norway/bike.oslo-bergen/report.2011-01-01_0000CET.log",
            "norway/walk.a-b/report.2011-01-01_0000CET.log",
            "norway/bus.single/report.2011-01-01_0000CET.log",
            "norway/bus.a-b-c/report.2011-01-01_0000CET.log",
            "norway/../ghent/logs_all.zip!a.log",
            "ireland/LTE_Dataset.zip",
            "ireland/LTE_Dataset.zip!Dataset/car/A_2018.01.01_00.00.00.csv",
            "ghent/logs_all.zip",
            "ghent/other.zip!report.log",
            "",
            "unknown/file.log",
        ]
        for bad in invalid_sources:
            with self.subTest(bad_source=bad):
                with self.assertRaises(ValueError):
                    split_traces.assignment(bad)

    def test_build_preserves_order_skips_short_parts_excludes_quarantined_and_prevents_leakage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder, expected_index_sha, csv_payloads = _write_synthetic_snapshot(Path(tmp) / "network-v1")
            with mock.patch.object(split_traces, "INDEX", expected_index_sha):
                manifest = split_traces.build(folder)

            self.assertEqual(manifest["version"], 1)
            self.assertEqual(manifest["index_sha256"], expected_index_sha)
            logs = manifest["logs"]
            self.assertEqual(len(logs), 7)

            # Verify exact source order matches index.json.
            self.assertEqual(
                [r["source"] for r in logs],
                [
                    "ghent/logs_all.zip!report_bicycle_0001.log",
                    "norway/tram.ljabru-jernbanetorget/report.2010-12-21_1134CET.log",
                    "norway/tram.jernbanetorget-ljabru/report.2010-12-21_1200CET.log",
                    "norway/train.vestby-oslo/report.2011-02-11_1729CET.log",
                    "norway/metro.kalbakken-jernbanetorget/report.2011-01-31_1935CET.log",
                    "norway/car.oslo-grimstad/report.2011-04-21_1135CEST.log",
                    "norway/train.oslo-vestby/report.2011-02-14_0644CET.log",
                ],
            )

            # Ghent kept strictly in external_test.
            self.assertEqual((logs[0]["group"], logs[0]["split"]), ("ghent", "external_test"))
            self.assertEqual(len(logs[0]["files"]), 1)

            # Multi-part tram log keeps both CSVs in order under train; bidirectional pair shares group.
            self.assertEqual((logs[1]["group"], logs[1]["split"]), ("tram.jernbanetorget-ljabru", "train"))
            self.assertEqual([f["file"] for f in logs[1]["files"]], ["trace_001_000.csv", "trace_001_001.csv"])
            self.assertEqual((logs[2]["group"], logs[2]["split"]), ("tram.jernbanetorget-ljabru", "train"))

            # Short (<1s) part without "file" in metro log is omitted; full part is preserved with exact SHA-256.
            self.assertEqual((logs[4]["group"], logs[4]["split"]), ("metro.jernbanetorget-kalbakken", "test"))
            self.assertEqual(
                logs[4]["files"],
                [{
                    "file": "trace_004_001.csv",
                    "seconds": 2,
                    "sha256": _sha256(csv_payloads["trace_004_001.csv"]),
                }],
            )

            # Quarantined car log is kept as split="excluded" with empty files list.
            self.assertEqual((logs[5]["group"], logs[5]["split"]), ("car.grimstad-oslo", "excluded"))
            self.assertEqual(logs[5]["files"], [])

            # Both train directions land in validation under same group.
            self.assertEqual((logs[3]["group"], logs[3]["split"]), ("train.oslo-vestby", "validation"))
            self.assertEqual((logs[6]["group"], logs[6]["split"]), ("train.oslo-vestby", "validation"))

            # Zero group leakage across train, validation, test, external_test.
            by_split: dict[str, set[str]] = {}
            for entry in logs:
                if entry["split"] == "excluded":
                    continue
                by_split.setdefault(entry["split"], set()).add(entry["group"])
            split_names = list(by_split.keys())
            for i, s1 in enumerate(split_names):
                for s2 in split_names[i + 1:]:
                    self.assertTrue(by_split[s1].isdisjoint(by_split[s2]))

            # Serialize formatting: UTF-8/ASCII JSON, sort_keys=True, indent=2, LF-only with trailing newline.
            serialized = split_traces.serialize(manifest)
            self.assertIsInstance(serialized, bytes)
            self.assertNotIn(b"\r", serialized)
            self.assertTrue(serialized.endswith(b"\n"))
            expected_json = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
            self.assertEqual(serialized, expected_json)
            self.assertEqual(json.loads(serialized.decode("utf-8")), manifest)

    def test_build_rejects_wrong_index_hash_csv_hash_duplicates_and_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 0. Unpatched INDEX rejects any index.json with a different SHA-256 -> ValueError.
            f_unpinned, _, _ = _write_synthetic_snapshot(root / "unpinned_index")
            with self.assertRaises(ValueError):
                split_traces.build(f_unpinned)

            # 1. Corrupted CSV bytes on disk -> ValueError.
            f_bad_bytes, sha_bad_bytes, _ = _write_synthetic_snapshot(
                root / "bad_csv_bytes",
                corrupt_csv_file="trace_001_000.csv",
            )
            with mock.patch.object(split_traces, "INDEX", sha_bad_bytes):
                with self.assertRaises(ValueError):
                    split_traces.build(f_bad_bytes)

            # 2. Tampered part sha256 inside index.json -> ValueError.
            f_bad_hash, sha_bad_hash, _ = _write_synthetic_snapshot(
                root / "bad_part_hash",
                corrupt_part_hash=True,
            )
            with mock.patch.object(split_traces, "INDEX", sha_bad_hash):
                with self.assertRaises(ValueError):
                    split_traces.build(f_bad_hash)

            # 3. Duplicate CSV content hash across two parts -> ValueError.
            f_dup_csv, _, _ = _write_synthetic_snapshot(root / "dup_csv")
            idx_dup_csv = json.loads((f_dup_csv / "index.json").read_text(encoding="utf-8"))
            same_bytes = (f_dup_csv / "trace_000_000.csv").read_bytes()
            (f_dup_csv / "trace_003_000.csv").write_bytes(same_bytes)
            idx_dup_csv["logs"][3]["parts"][0]["sha256"] = _sha256(same_bytes)
            raw_dup_csv = (json.dumps(idx_dup_csv, indent=2) + "\n").encode("utf-8")
            (f_dup_csv / "index.json").write_bytes(raw_dup_csv)
            with mock.patch.object(split_traces, "INDEX", _sha256(raw_dup_csv)):
                with self.assertRaises(ValueError):
                    split_traces.build(f_dup_csv)

            # 4. Duplicate log_sha256 across two logs -> ValueError.
            f_dup_log, _, _ = _write_synthetic_snapshot(root / "dup_log")
            idx_dup_log = json.loads((f_dup_log / "index.json").read_text(encoding="utf-8"))
            idx_dup_log["logs"][2]["log_sha256"] = idx_dup_log["logs"][1]["log_sha256"]
            raw_dup_log = (json.dumps(idx_dup_log, indent=2) + "\n").encode("utf-8")
            (f_dup_log / "index.json").write_bytes(raw_dup_log)
            with mock.patch.object(split_traces, "INDEX", _sha256(raw_dup_log)):
                with self.assertRaises(ValueError):
                    split_traces.build(f_dup_log)

            # 5. Missing CSV referenced in index.json -> FileNotFoundError.
            f_missing, sha_missing, _ = _write_synthetic_snapshot(root / "missing_csv")
            (f_missing / "trace_002_000.csv").unlink()
            with mock.patch.object(split_traces, "INDEX", sha_missing):
                with self.assertRaises(FileNotFoundError):
                    split_traces.build(f_missing)

            # 6. Exclusive file creation check using tempfile (anti-overwrite).
            f_ok, sha_ok, _ = _write_synthetic_snapshot(root / "ok_snap")
            out_file = root / "splits-v1.json"
            with mock.patch.object(split_traces, "INDEX", sha_ok):
                payload = split_traces.serialize(split_traces.build(f_ok))
            with out_file.open("xb") as fh:
                fh.write(payload)
            with self.assertRaises(FileExistsError):
                with out_file.open("xb") as fh:
                    fh.write(b"overwrite")
            self.assertEqual(out_file.read_bytes(), payload)


if __name__ == "__main__":
    unittest.main()
