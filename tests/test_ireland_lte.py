"""Independent specification tests for Ireland 4G LTE preprocessing."""

from dataclasses import FrozenInstanceError, is_dataclass
from datetime import datetime
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import warnings
import zipfile

from ml.environments.ireland_lte import Run, overlap_groups, parse_lte
from ml.environments.trace_clock import finish_time_exact_s
from ml.environments.trace_csv import load_trace_csv
from scripts.preprocess_ireland import build


def _get(obj, key):
    return obj[key] if isinstance(obj, dict) else getattr(obj, key)


def _make_csv(
    rows: list[tuple[str, str, str, str]],
    *,
    bom: bool = False,
    crlf: bool = False,
    extra_cols: bool = True,
) -> bytes:
    """Build synthetic Ireland LTE CSV with optional GPS/CellID decoy columns."""
    sep = "\r\n" if crlf else "\n"
    if extra_cols:
        header = "Timestamp,Longitude,Latitude,Speed,Operatorname,CellID,NetworkMode,RSRP,State,DL_bitrate"
        body = [
            f"{ts},-8.4999,51.8999,12,OpA,99999,{mode},-90,{state},{rate}"
            for ts, state, rate, mode in rows
        ]
    else:
        header = "NetworkMode,DL_bitrate,State,Timestamp"
        body = [f"{mode},{rate},{state},{ts}" for ts, state, rate, mode in rows]
    text = sep.join([header] + body) + sep
    prefix = b"\xef\xbb\xbf" if bom else b""
    return prefix + text.encode("utf-8")


def _make_135_zip(
    path: Path,
    custom: dict[str, bytes] | None = None,
) -> tuple[Path, str]:
    """Create a synthetic 135-CSV archive matching the expected archive cardinality."""
    custom = custom or {}
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx in range(135):
            name = f"car/A_2018.01.01_{idx:03d}.csv"
            if name in custom:
                payload = custom[name]
            else:
                hour = (idx * 2) // 60
                minute = (idx * 2) % 60
                payload = _make_csv([
                    (f"2018.01.01_{hour:02d}.{minute:02d}.00", "D", str(1000 + idx), "LTE"),
                    (f"2018.01.01_{hour:02d}.{minute:02d}.01", "D", str(2000 + idx), "LTE"),
                ])
            zf.writestr(name, payload)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return path, digest


class TestIrelandLtePreprocessing(unittest.TestCase):
    def test_valid_bom_crlf_column_reordering_zero_rate_and_midnight_rollover(self) -> None:
        rows = [
            ("2018.01.31_23.59.58", "D", "0", "LTE"),
            ("2018.01.31_23.59.59", "D", "1", "LTE"),
            ("2018.02.01_00.00.00", "D", "1250", "HSPA+"),
            ("2018.02.01_00.00.01", "D", "5000", "LTE"),
        ]
        # Test both UTF-8+BOM+CRLF with extra columns and plain LF with reordered 4 columns.
        for bom, crlf, extra in ((True, True, True), (False, False, False)):
            with self.subTest(bom=bom, crlf=crlf, extra=extra):
                stats, runs = parse_lte(_make_csv(rows, bom=bom, crlf=crlf, extra_cols=extra))
                self.assertEqual(_get(stats, "rows"), 4)
                self.assertEqual(_get(stats, "idle_rows"), 0)
                self.assertEqual(_get(stats, "duplicate_rows"), 0)
                self.assertEqual(_get(stats, "conflicts"), 0)
                self.assertEqual(_get(stats, "missing_seconds"), 0)
                self.assertEqual(_get(stats, "backwards"), 0)
                self.assertEqual(_get(stats, "start"), "2018-01-31T23:59:58")
                self.assertEqual(_get(stats, "end"), "2018-02-01T00:00:01")
                self.assertEqual(dict(_get(stats, "modes")), {"LTE": 3, "HSPA+": 1})

                self.assertIsInstance(runs, tuple)
                self.assertEqual(len(runs), 1)
                run = runs[0]
                self.assertIsInstance(run, Run)
                self.assertTrue(is_dataclass(run))
                with self.assertRaises(FrozenInstanceError):
                    run.kbps = (0,)  # type: ignore[misc]
                self.assertEqual(run.start, datetime(2018, 1, 31, 23, 59, 58))
                self.assertIsNone(run.start.tzinfo)
                self.assertEqual(run.kbps, (0, 1, 1250, 5000))

                rendered = run.csv_bytes()
                self.assertEqual(
                    rendered,
                    b"second,rate_mbps\n0,0.000\n1,0.001\n2,1.250\n3,5.000\n",
                )
                self.assertNotIn(b"\r", rendered)

                # Roundtrip through S08 load_trace_csv and S01 trace_clock.
                with tempfile.TemporaryDirectory() as tmp:
                    csv_path = Path(tmp) / "run.csv"
                    csv_path.write_bytes(rendered)
                    rates = load_trace_csv(csv_path)
                    self.assertEqual(rates, (0, 0.001, 1.25, 5))
                    self.assertEqual(tuple(type(v) for v in rates), (int, float, float, int))
                    # 0 B in [0,1), 125 B in [1,2), 156_250 B in [2,3), 625_000 B in [3,4).
                    self.assertEqual(finish_time_exact_s(rates, 0, 125), Fraction(2))
                    self.assertEqual(
                        finish_time_exact_s(rates, 0, 125 + 156_250 + 625_000),
                        Fraction(4),
                    )

    def test_duplicates_conflicts_idle_missing_seconds_and_run_splitting(self) -> None:
        # Timeline from 10:00:00 to 10:00:09 (10 integer seconds):
        # 00: D, 1000, LTE
        # 01: D, 2000, LTE + duplicate D, 2000, HSPA+ (same state & rate, diff mode -> merged! NOT conflict!)
        # 02: D, 3000, LTE + D, 3500, LTE (diff rate -> conflict! dropped, splits run!)
        # 03: D, 0, LTE (State D with 0 kbps -> kept!)
        # 04: I, 0, LTE (State I -> dropped, splits run!)
        # 05: D, 4000, LTE + I, 0, LTE (diff state D/I -> conflict! dropped!)
        # 06: D, 5000, LTE
        # 07: MISSING! (missing_seconds = 1, splits run!)
        # 08: I, 0, LTE + I, 0, LTE (duplicate Idle -> merged, still I -> dropped)
        # 09: D, 6000, 3G
        rows = [
            ("2018.06.15_10.00.00", "D", "1000", "LTE"),
            ("2018.06.15_10.00.01", "D", "2000", "LTE"),
            ("2018.06.15_10.00.01", "D", "2000", "HSPA+"),
            ("2018.06.15_10.00.02", "D", "3000", "LTE"),
            ("2018.06.15_10.00.02", "D", "3500", "LTE"),
            ("2018.06.15_10.00.03", "D", "0", "LTE"),
            ("2018.06.15_10.00.04", "I", "0", "LTE"),
            ("2018.06.15_10.00.05", "D", "4000", "LTE"),
            ("2018.06.15_10.00.05", "I", "0", "LTE"),
            ("2018.06.15_10.00.06", "D", "5000", "LTE"),
            ("2018.06.15_10.00.08", "I", "0", "LTE"),
            ("2018.06.15_10.00.08", "I", "0", "LTE"),
            ("2018.06.15_10.00.09", "D", "6000", "3G"),
        ]
        stats, runs = parse_lte(_make_csv(rows))

        # 13 raw rows over 9 unique timestamps (00..06, 08, 09) -> 4 duplicate_rows.
        # 10 total integer seconds in [00, 09] - 9 unique = 1 missing_second (07).
        # 2 conflicted seconds (02: rate mismatch; 05: D/I mismatch).
        # 4 idle raw rows (04, 05, 08, 08).
        self.assertEqual(_get(stats, "rows"), 13)
        self.assertEqual(_get(stats, "idle_rows"), 4)
        self.assertEqual(_get(stats, "duplicate_rows"), 4)
        self.assertEqual(_get(stats, "conflicts"), 2)
        self.assertEqual(_get(stats, "missing_seconds"), 1)
        self.assertEqual(_get(stats, "backwards"), 0)
        self.assertEqual(_get(stats, "start"), "2018-06-15T10:00:00")
        self.assertEqual(_get(stats, "end"), "2018-06-15T10:00:09")
        self.assertEqual(dict(_get(stats, "modes")), {"LTE": 11, "HSPA+": 1, "3G": 1})

        # Kept D seconds: 00 (1000), 01 (2000) | 03 (0) | 06 (5000) | 09 (6000).
        self.assertEqual(
            runs,
            (
                Run(datetime(2018, 6, 15, 10, 0, 0), (1000, 2000)),
                Run(datetime(2018, 6, 15, 10, 0, 3), (0,)),
                Run(datetime(2018, 6, 15, 10, 0, 6), (5000,)),
                Run(datetime(2018, 6, 15, 10, 0, 9), (6000,)),
            ),
        )

    def test_backwards_timestamp_returns_stats_and_empty_runs(self) -> None:
        # Clock jumps backward twice: 10:00:05 -> 10:00:03 and 10:00:06 -> 10:00:04.
        rows = [
            ("2018.06.15_10.00.05", "D", "1000", "LTE"),
            ("2018.06.15_10.00.03", "D", "2000", "LTE"),
            ("2018.06.15_10.00.06", "I", "0", "LTE"),
            ("2018.06.15_10.00.04", "D", "3000", "LTE"),
        ]
        stats, runs = parse_lte(_make_csv(rows))
        self.assertEqual(runs, ())
        self.assertEqual(_get(stats, "backwards"), 2)
        self.assertEqual(_get(stats, "rows"), 4)
        self.assertEqual(_get(stats, "idle_rows"), 1)
        self.assertEqual(_get(stats, "start"), "2018-06-15T10:00:03")
        self.assertEqual(_get(stats, "end"), "2018-06-15T10:00:06")
        self.assertEqual(_get(stats, "missing_seconds"), 0)

    def test_invalid_csv_headers_timestamps_states_and_rates_raise_value_error(self) -> None:
        invalid_payloads = [
            ("empty", b""),
            ("bom_only", b"\xef\xbb\xbf"),
            ("header_only", b"Timestamp,State,DL_bitrate,NetworkMode\n"),
            ("missing_required_col", b"Timestamp,State,DL_bitrate\n2018.01.01_00.00.00,D,100\n"),
            ("duplicate_header_col", b"Timestamp,State,DL_bitrate,NetworkMode,State\n2018.01.01_00.00.00,D,100,LTE,D\n"),
            ("short_row", b"Timestamp,State,DL_bitrate,NetworkMode\n2018.01.01_00.00.00,D,100\n"),
            ("extra_col_row", b"Timestamp,State,DL_bitrate,NetworkMode\n2018.01.01_00.00.00,D,100,LTE,x\n"),
            ("blank_row", b"Timestamp,State,DL_bitrate,NetworkMode\n2018.01.01_00.00.00,D,100,LTE\n\n"),
            ("invalid_leap_day", _make_csv([("2018.02.29_12.00.00", "D", "100", "LTE")])),
            ("invalid_hour_24", _make_csv([("2018.01.01_24.00.00", "D", "100", "LTE")])),
            ("unpadded_timestamp", _make_csv([("2018.1.1_00.00.00", "D", "100", "LTE")])),
            ("iso_timestamp_wrong_fmt", _make_csv([("2018-01-01T00:00:00", "D", "100", "LTE")])),
            ("bad_state_lower", _make_csv([("2018.01.01_00.00.00", "d", "100", "LTE")])),
            ("bad_state_other", _make_csv([("2018.01.01_00.00.00", "U", "100", "LTE")])),
            ("negative_rate", _make_csv([("2018.01.01_00.00.00", "D", "-1", "LTE")])),
            ("decimal_rate", _make_csv([("2018.01.01_00.00.00", "D", "10.5", "LTE")])),
            ("space_in_rate", _make_csv([("2018.01.01_00.00.00", "D", " 10", "LTE")])),
            ("unicode_digit_rate", _make_csv([("2018.01.01_00.00.00", "D", "\u0661\u0660", "LTE")])),
            ("strict_csv_unclosed_quote", b'Timestamp,State,DL_bitrate,NetworkMode\n"2018.01.01_00.00.00,D,100,LTE\n'),
            ("invalid_utf8", b"Timestamp,State,DL_bitrate,NetworkMode\n2018.01.01_00.00.00,D,\xff,LTE\n"),
        ]
        for label, payload in invalid_payloads:
            with self.subTest(case=label):
                with self.assertRaises(ValueError):
                    parse_lte(payload)

        # Leap day in leap year 2020 must succeed.
        stats, runs = parse_lte(_make_csv([("2020.02.29_23.59.59", "D", "100", "LTE")]))
        self.assertEqual(len(runs), 1)
        self.assertEqual(_get(stats, "start"), "2020-02-29T23:59:59")

    def test_overlap_groups_closed_intervals_transitive_closure_and_quarantined(self) -> None:
        # Group 1 (transitive + endpoint touch + quarantined included):
        #   a: [10:00:00, 10:05:00]
        #   b: [10:05:00, 10:10:00] (touches a at 10:05:00 -> same group!)
        #   c (quarantined): [10:09:59, 10:15:00] (overlaps b -> transitive with a!)
        # Group 2 (1 second after group 1 ends -> disjoint!):
        #   d: [10:15:01, 10:20:00]
        # Group 3 (unsorted input order -> still ordered by time):
        #   e: [09:00:00, 09:01:00] -> gets group 1!
        records = [
            {"source": "d.csv", "start": "2018-01-01T10:15:01", "end": "2018-01-01T10:20:00", "status": "converted"},
            {"source": "c_q.csv", "start": "2018-01-01T10:09:59", "end": "2018-01-01T10:15:00", "status": "quarantined"},
            {"source": "a.csv", "start": "2018-01-01T10:00:00", "end": "2018-01-01T10:05:00", "status": "converted"},
            {"source": "b.csv", "start": "2018-01-01T10:05:00", "end": "2018-01-01T10:10:00", "status": "converted"},
            {"source": "e_early.csv", "start": "2018-01-01T09:00:00", "end": "2018-01-01T09:01:00", "status": "converted"},
        ]
        groups = overlap_groups(records)
        self.assertEqual(
            groups,
            {
                "e_early.csv": 1,
                "a.csv": 2,
                "b.csv": 2,
                "c_q.csv": 2,
                "d.csv": 3,
            },
        )

    def test_build_zip_manifest_reproducibility_no_gps_no_overwrite_and_error_abort(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Customize 2 files: one overlapping/multi-run, one backwards (quarantined).
            custom = {
                "car/A_2018.01.01_000.csv": _make_csv([
                    ("2018.01.01_00.00.00", "D", "1500", "LTE"),
                    ("2018.01.01_00.00.01", "I", "0", "LTE"),
                    ("2018.01.01_00.00.02", "D", "0", "LTE"),
                ]),
                "car/A_2018.01.01_001.csv": _make_csv([
                    ("2018.01.01_00.00.02", "D", "1000", "LTE"),
                    ("2018.01.01_00.00.01", "D", "2000", "LTE"),
                ]),
            }
            src_zip, digest = _make_135_zip(root / "src.zip", custom=custom)

            dest_a = root / "out_a"
            dest_b = root / "out_b"
            build(src_zip, digest, dest_a)
            build(src_zip, digest, dest_b)

            # Only traces.zip and index.json exist (no raw CSVs extracted onto disk).
            top_files = sorted(p.relative_to(dest_a).as_posix() for p in dest_a.rglob("*") if p.is_file())
            self.assertEqual(top_files, ["index.json", "traces.zip"])

            # Reproducibility: index.json and traces.zip are byte-for-byte identical across runs.
            index_text_a = (dest_a / "index.json").read_text(encoding="utf-8")
            index_text_b = (dest_b / "index.json").read_text(encoding="utf-8")
            self.assertEqual(index_text_a, index_text_b)
            self.assertEqual(
                (dest_a / "traces.zip").read_bytes(),
                (dest_b / "traces.zip").read_bytes(),
            )

            # No GPS coordinates or CellID leaked into index.json or traces.zip.
            for forbidden in ("Longitude", "Latitude", "CellID", "-8.4999", "51.8999", "99999"):
                self.assertNotIn(forbidden, index_text_a)

            index = json.loads(index_text_a)
            logs = index["logs"]
            self.assertEqual(len(logs), 135)
            by_src = {r["source"]: r for r in logs}

            # File 000 and quarantined file 001 overlap in time -> must share the same overlap group!
            rec_0 = by_src["car/A_2018.01.01_000.csv"]
            rec_1 = by_src["car/A_2018.01.01_001.csv"]
            self.assertEqual(rec_0["group"], rec_1["group"])
            self.assertEqual(rec_0["status"], "converted")
            self.assertEqual(rec_1["status"], "quarantined")
            self.assertEqual(len(rec_0["parts"]), 2)
            self.assertEqual(rec_1["parts"], [])
            self.assertEqual(rec_1["backwards"], 1)

            # Verify every CSV inside traces.zip matches its manifest SHA-256, has no GPS/CellID,
            # and roundtrips cleanly through S08 load_trace_csv.
            with zipfile.ZipFile(dest_a / "traces.zip") as zf_a, zipfile.ZipFile(dest_b / "traces.zip") as zf_b:
                self.assertEqual(zf_a.namelist(), zf_b.namelist())
                for name in zf_a.namelist():
                    self.assertEqual(zf_a.read(name), zf_b.read(name))
                for part in rec_0["parts"]:
                    raw_csv = zf_a.read(part["file"])
                    self.assertEqual(hashlib.sha256(raw_csv).hexdigest(), part["sha256"])
                    for forbidden in (b"Longitude", b"Latitude", b"CellID", b"99999"):
                        self.assertNotIn(forbidden, raw_csv)
                    tmp_csv = root / "check.csv"
                    tmp_csv.write_bytes(raw_csv)
                    rates = load_trace_csv(tmp_csv)
                    self.assertEqual(len(rates), part["seconds"])

            # Anti-overwrite: calling build on an existing destination must raise FileExistsError.
            with self.assertRaises(FileExistsError):
                build(src_zip, digest, dest_a)

            # Structural errors must abort build and not leave destination directory behind.
            # (a) Wrong CSV count (134 instead of 135).
            bad_count_zip = root / "bad_count.zip"
            with zipfile.ZipFile(bad_count_zip, "w") as zf:
                zf.writestr("car/only_one.csv", _make_csv([("2018.01.01_00.00.00", "D", "100", "LTE")]))
            dest_bad_1 = root / "out_bad_1"
            with self.assertRaises(ValueError):
                build(bad_count_zip, hashlib.sha256(bad_count_zip.read_bytes()).hexdigest(), dest_bad_1)
            self.assertFalse(dest_bad_1.exists())

            # (b) Corrupt CSV inside 135-CSV zip aborts entire build cleanly.
            corrupt_zip, corrupt_digest = _make_135_zip(
                root / "corrupt.zip",
                custom={"car/A_2018.01.01_005.csv": b"Timestamp,State,DL_bitrate,NetworkMode\nbad_ts,D,100,LTE\n"},
            )
            dest_bad_2 = root / "out_bad_2"
            with self.assertRaises(ValueError):
                build(corrupt_zip, corrupt_digest, dest_bad_2)
            self.assertFalse(dest_bad_2.exists())


            # (c) Duplicate member name inside a 135-entry zip aborts build cleanly.
            dup_zip = root / "dup_member.zip"
            with zipfile.ZipFile(dup_zip, "w") as zf:
                sample = _make_csv([("2018.01.01_00.00.00", "D", "100", "LTE")])
                for idx in range(134):
                    zf.writestr(f"car/A_{idx:03d}.csv", sample)
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    zf.writestr("car/A_000.csv", sample)
            dest_bad_3 = root / "out_bad_3"
            with self.assertRaises(ValueError):
                build(dup_zip, hashlib.sha256(dup_zip.read_bytes()).hexdigest(), dest_bad_3)
            self.assertFalse(dest_bad_3.exists())


if __name__ == "__main__":
    unittest.main()
