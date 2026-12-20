"""Independent specification tests for Norway and Ghent trace preprocessing."""

from dataclasses import FrozenInstanceError, is_dataclass
from fractions import Fraction
import hashlib
from pathlib import Path
import tempfile
import unittest

from ml.environments.trace_clock import finish_time_exact_s
from ml.environments.trace_csv import load_trace_csv
from ml.environments.trace_preprocess import Part, convert_log, csv_bytes
from scripts.preprocess_traces import write_log


def _make_log(rows: list[tuple[int, int, int]], *, col1: str = "1285777400") -> bytes:
    """Build synthetic 6-column log bytes with dummy unused columns 1, 3, 4."""
    lines = [
        f"{col1} {end_ms} 0.0 0.0 {byte_count} {dur_ms}"
        for end_ms, byte_count, dur_ms in rows
    ]
    return ("\n".join(lines) + "\n").encode("ascii")


def _integrate_part_oracle(
    intervals: list[tuple[int, int, int]],
) -> tuple[int, int, int, tuple[int, ...], int]:
    """Independent overlap-integration oracle for one contiguous Part.

    Each interval is (start_ms, end_ms, bytes_count) with contiguous boundaries.
    Returns (start_ms, duration_ms, input_bytes, seconds_bytes, tail_bytes).
    """
    start_ms = intervals[0][0]
    end_ms = intervals[-1][1]
    duration_ms = end_ms - start_ms
    input_bytes = sum(b for _, _, b in intervals)
    full_seconds = duration_ms // 1000

    rounded_cum = [0]
    for sec in range(1, full_seconds + 1):
        boundary = start_ms + 1000 * sec
        cum = Fraction(0)
        for a, b, byte_count in intervals:
            overlap = max(0, min(b, boundary) - a)
            if overlap:
                cum += Fraction(byte_count * overlap, b - a)
        rounded_cum.append(round(cum))

    seconds = tuple(
        rounded_cum[k + 1] - rounded_cum[k] for k in range(full_seconds)
    )
    tail_bytes = input_bytes - sum(seconds)
    return start_ms, duration_ms, input_bytes, seconds, tail_bytes


def _expected_csv_bytes(seconds: tuple[int, ...]) -> bytes:
    lines = ["second,rate_mbps"]
    for idx, byte_count in enumerate(seconds):
        whole, frac = divmod(byte_count * 8, 1_000_000)
        lines.append(f"{idx},{whole}.{frac:06d}")
    return ("\n".join(lines) + "\n").encode("ascii")


class TestTracePreprocess(unittest.TestCase):
    def test_part_frozen_schema_and_unused_columns_ignored(self) -> None:
        # Columns 1, 3, 4 can hold arbitrary non-whitespace tokens; columns 2, 5, 6 allow leading zeros.
        raw = (
            b"ignored_ts 001000 ignored_a ignored_b 00125000 001000\r\n"
            b"### 002000 ??? --- 000000 001000\n"
        )
        was_reversed, parts = convert_log(raw)
        self.assertIs(was_reversed, False)
        self.assertIsInstance(parts, tuple)
        self.assertEqual(len(parts), 1)

        part = parts[0]
        self.assertIsInstance(part, Part)
        self.assertTrue(is_dataclass(part))
        with self.assertRaises(FrozenInstanceError):
            part.start_ms = 999  # type: ignore[misc]

        self.assertEqual(part.start_ms, 0)
        self.assertEqual(part.duration_ms, 2000)
        self.assertEqual(part.input_bytes, 125_000)
        self.assertEqual(part.seconds, (125_000, 0))
        self.assertEqual(part.gap_before_ms, 0)
        self.assertEqual(part.adjusted_ms, 0)
        self.assertEqual(part.tail_bytes, 0)

    def test_negative_inferred_start_and_multi_second_interval_splitting(self) -> None:
        # First interval has end=400, dur=2400 -> inferred start = -2000 ms (relative clock).
        # Next interval [400, 2900) spans 2.5 seconds; total duration = 4900 ms (4 full s + 900 ms tail).
        raw = _make_log([(400, 240_000, 2400), (2900, 500_000, 2500)])
        was_reversed, parts = convert_log(raw)
        self.assertFalse(was_reversed)
        self.assertEqual(len(parts), 1)
        part = parts[0]

        exp_start, exp_dur, exp_in, exp_secs, exp_tail = _integrate_part_oracle(
            [(-2000, 400, 240_000), (400, 2900, 500_000)]
        )
        # Hand verification:
        # [-2000, -1000): 100_000 B
        # [-1000, 0): 100_000 B
        # [0, 400): 40_000 B + [400, 1000): 600/2500 * 500_000 = 120_000 B -> 160_000 B
        # [1000, 2000): 1000/2500 * 500_000 = 200_000 B
        # tail [2000, 2900): 900/2500 * 500_000 = 180_000 B
        self.assertEqual(exp_start, -2000)
        self.assertEqual(exp_secs, (100_000, 100_000, 160_000, 200_000))
        self.assertEqual(exp_tail, 180_000)

        self.assertEqual(part.start_ms, exp_start)
        self.assertEqual(part.duration_ms, exp_dur)
        self.assertEqual(part.input_bytes, exp_in)
        self.assertEqual(part.seconds, exp_secs)
        self.assertEqual(part.tail_bytes, exp_tail)
        self.assertEqual(sum(part.seconds) + part.tail_bytes, part.input_bytes)

    def test_cumulative_rounding_ties_to_even_and_byte_conservation(self) -> None:
        # Four consecutive 2000 ms intervals with odd byte counts so each midpoint boundary hits .5:
        # Interval 0 [0, 2000): 1 B -> C(1000) = 0.5 -> even 0; C(2000) = 1 -> sec0=0, sec1=1
        # Interval 1 [2000, 4000): 1 B -> C(3000) = 1.5 -> even 2; C(4000) = 2 -> sec2=1, sec3=0
        # Interval 2 [4000, 6000): 1 B -> C(5000) = 2.5 -> even 2; C(6000) = 3 -> sec4=0, sec5=1
        # Interval 3 [6000, 8000): 1 B -> C(7000) = 3.5 -> even 4; C(8000) = 4 -> sec6=1, sec7=0
        rows = [
            (2000, 1, 2000),
            (4000, 1, 2000),
            (6000, 1, 2000),
            (8000, 1, 2000),
        ]
        was_reversed, parts = convert_log(_make_log(rows))
        self.assertFalse(was_reversed)
        self.assertEqual(len(parts), 1)
        part = parts[0]

        self.assertEqual(part.seconds, (0, 1, 1, 0, 0, 1, 1, 0))
        self.assertEqual(part.tail_bytes, 0)
        self.assertEqual(sum(part.seconds), 4)

        # Non-terminating thirds across 3000 ms with 2 bytes:
        # C(1000) = 2/3 -> 1, C(2000) = 4/3 -> 1, C(3000) = 2 -> seconds = (1, 0, 1), sum = 2.
        _, parts_thirds = convert_log(_make_log([(3000, 2, 3000)]))
        self.assertEqual(parts_thirds[0].seconds, (1, 0, 1))
        self.assertEqual(parts_thirds[0].tail_bytes, 0)

        # Cumulative rounding avoids per-bin drift: 1000 ms bin across three 300 ms intervals + tail.
        # Intervals: [0,300):1B, [300,600):1B, [600,900):1B, [900,1200):1B
        # C(1000) = 3 + 100/300 = 10/3 -> 3; tail_bytes = 4 - 3 = 1.
        _, parts_cum = convert_log(
            _make_log([(300, 1, 300), (600, 1, 300), (900, 1, 300), (1200, 1, 300)])
        )
        self.assertEqual(parts_cum[0].seconds, (3,))
        self.assertEqual(parts_cum[0].tail_bytes, 1)
        self.assertEqual(sum(parts_cum[0].seconds) + parts_cum[0].tail_bytes, 4)

    def test_gap_threshold_boundaries_19_20_21_ms(self) -> None:
        # Part 0 starts at 0:
        # row 0: [0, 1000), 100_000 B
        # row 1: raw [1019, 2000) -> gap = 19 ms (<= 20): stretched to [1000, 2000), 200_000 B, adj += 19
        # row 2: raw [2020, 3000) -> gap = 20 ms (<= 20): stretched to [2000, 3000), 300_000 B, adj += 20 (total 39)
        # row 3: raw [3021, 4021) -> gap = 21 ms (> 20): NEW PART starting at 3021 with gap_before_ms = 21!
        # row 4: raw [4021, 5021) -> gap = 0 ms: contiguous in Part 1.
        rows = [
            (1000, 100_000, 1000),
            (2000, 200_000, 981),   # raw start 1019 -> gap 19 ms
            (3000, 300_000, 980),   # raw start 2020 -> gap 20 ms
            (4021, 400_000, 1000),  # raw start 3021 -> gap 21 ms -> split!
            (5021, 500_000, 1000),  # raw start 4021 -> gap 0 ms
        ]
        was_reversed, parts = convert_log(_make_log(rows))
        self.assertFalse(was_reversed)
        self.assertEqual(len(parts), 2)

        p0, p1 = parts
        self.assertEqual(p0.start_ms, 0)
        self.assertEqual(p0.duration_ms, 3000)
        self.assertEqual(p0.input_bytes, 600_000)
        self.assertEqual(p0.seconds, (100_000, 200_000, 300_000))
        self.assertEqual(p0.gap_before_ms, 0)
        self.assertEqual(p0.adjusted_ms, 39)
        self.assertEqual(p0.tail_bytes, 0)

        self.assertEqual(p1.start_ms, 3021)
        self.assertEqual(p1.duration_ms, 2000)
        self.assertEqual(p1.input_bytes, 900_000)
        self.assertEqual(p1.seconds, (400_000, 500_000))
        self.assertEqual(p1.gap_before_ms, 21)
        self.assertEqual(p1.adjusted_ms, 0)
        self.assertEqual(p1.tail_bytes, 0)

        # Verify stretching distributes bytes uniformly over (end_i - prev_end), NOT zero-filling the gap.
        # Row 0: [0, 500), 50_000 B. Row 1: raw [520, 1500), 100_000 B -> gap=20 -> stretched [500, 1500) (1000 ms).
        # At boundary 1000 ms: [0, 500) contributes 50_000 B; [500, 1000) is half of [500, 1500) -> 50_000 B.
        # Total sec0 = 100_000 B, tail = 50_000 B. (If gap were zero-filled, [520, 1000) would give 480/980 * 100_000 = 48_980.)
        _, stretch_parts = convert_log(_make_log([(500, 50_000, 500), (1500, 100_000, 980)]))
        self.assertEqual(len(stretch_parts), 1)
        self.assertEqual(stretch_parts[0].adjusted_ms, 20)
        self.assertEqual(stretch_parts[0].seconds, (100_000,))
        self.assertEqual(stretch_parts[0].tail_bytes, 50_000)

    def test_zero_throughput_outage_and_short_part_under_one_second(self) -> None:
        # Part 0: 999 ms (< 1 s) -> no full seconds, csv_bytes must raise ValueError.
        # Gap 100 ms (> 20 ms) -> Part 1: 3000 ms with explicit 0-byte outage in middle.
        rows = [
            (999, 50_000, 999),
            (2099, 125_000, 1000),  # raw start 1099 -> gap 100 ms
            (3099, 0, 1000),        # zero-byte outage
            (4099, 37_500, 1000),
        ]
        was_reversed, parts = convert_log(_make_log(rows))
        self.assertFalse(was_reversed)
        self.assertEqual(len(parts), 2)

        short_part, main_part = parts
        self.assertEqual(short_part.duration_ms, 999)
        self.assertEqual(short_part.seconds, ())
        self.assertEqual(short_part.input_bytes, 50_000)
        self.assertEqual(short_part.tail_bytes, 50_000)
        with self.assertRaises(ValueError):
            csv_bytes(short_part)

        self.assertEqual(main_part.gap_before_ms, 100)
        self.assertEqual(main_part.seconds, (125_000, 0, 37_500))
        self.assertEqual(main_part.tail_bytes, 0)
        self.assertEqual(
            csv_bytes(main_part),
            b"second,rate_mbps\n0,1.000000\n1,0.000000\n2,0.300000\n",
        )

    def test_strictly_decreasing_timestamps_are_reversed_cleanly(self) -> None:
        forward_rows = [
            (1000, 125_000, 1000),
            (2000, 250_000, 990),  # gap 10 ms
            (3500, 375_000, 1000),  # gap 500 ms -> split
        ]
        rev_flag_fwd, parts_fwd = convert_log(_make_log(forward_rows))
        rev_flag_rev, parts_rev = convert_log(_make_log(list(reversed(forward_rows))))

        self.assertIs(rev_flag_fwd, False)
        self.assertIs(rev_flag_rev, True)
        self.assertEqual(parts_rev, parts_fwd)

    def test_invalid_logs_duplicate_mixed_overlap_zero_duration_and_bad_syntax(self) -> None:
        invalid_logs = [
            ("empty", b""),
            ("blank_only", b"\n\n"),
            ("blank_line_between", b"1 1000 0 0 100 1000\n\n2 2000 0 0 100 1000\n"),
            ("five_columns", b"1 1000 0 0 100\n"),
            ("seven_columns", b"1 1000 0 0 100 1000 extra\n"),
            ("zero_duration", b"1 1000 0 0 100 0\n"),
            ("negative_bytes", b"1 1000 0 0 -10 1000\n"),
            ("negative_duration", b"1 1000 0 0 100 -1000\n"),
            ("negative_timestamp", b"1 -1000 0 0 100 1000\n"),
            ("decimal_bytes", b"1 1000 0 0 100.5 1000\n"),
            ("scientific_dur", b"1 1000 0 0 100 1e3\n"),
            ("unicode_digit_col5", "1 1000 0 0 \u0661\u0660\u0660 1000\n".encode("utf-8")),
            ("duplicate_timestamps", _make_log([(1000, 100, 1000), (1000, 200, 1000)])),
            ("mixed_order_up_down", _make_log([(1000, 100, 1000), (3000, 100, 1000), (2000, 100, 1000)])),
            ("mixed_order_down_up", _make_log([(3000, 100, 1000), (1000, 100, 1000), (2000, 100, 1000)])),
            ("overlap_by_1ms", _make_log([(1000, 100, 1000), (1999, 100, 1000)])),
            ("overlap_reversed_log", _make_log([(1999, 100, 1000), (1000, 100, 1000)])),
        ]
        for label, payload in invalid_logs:
            with self.subTest(case=label):
                with self.assertRaises(ValueError):
                    convert_log(payload)

    def test_csv_bytes_exact_formatting_large_values_and_s08_s01_roundtrip(self) -> None:
        # Exact 6-decimal formatting without float loss even for values > 2**53.
        huge_bytes = 125_000 * 10**16 + 1  # 8 * huge_bytes / 1e6 = 10000000000000000.000008
        _, huge_parts = convert_log(_make_log([(1000, huge_bytes, 1000)]))
        huge_csv = csv_bytes(huge_parts[0])
        self.assertEqual(
            huge_csv,
            b"second,rate_mbps\n0,10000000000000000.000008\n",
        )

        # Roundtrip through S08 load_trace_csv and S01 finish_time_exact_s with zero-byte outage.
        rows = [
            (1000, 37_500, 1000),    # 0.300000 Mbps -> float 0.3
            (2000, 0, 1000),         # 0.000000 Mbps -> int 0
            (3000, 125_001, 1000),   # 1.000008 Mbps -> float 1.000008
            (4000, 250_000, 1000),   # 2.000000 Mbps -> int 2
        ]
        _, parts = convert_log(_make_log(rows))
        rendered = csv_bytes(parts[0])
        self.assertEqual(rendered, _expected_csv_bytes((37_500, 0, 125_001, 250_000)))
        self.assertNotIn(b"\r", rendered)
        self.assertTrue(rendered.endswith(b"\n"))

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "roundtrip.csv"
            csv_path.write_bytes(rendered)
            rates = load_trace_csv(csv_path)
            self.assertEqual(rates, (0.3, 0, 1.000008, 2))
            self.assertEqual(tuple(type(v) for v in rates), (float, int, float, int))

            # Exact S01 conservation: total bytes across [0, 4) = 37_500 + 0 + 125_001 + 250_000 = 412_501.
            self.assertEqual(finish_time_exact_s(rates, 0, 37_500), Fraction(1))
            self.assertEqual(
                finish_time_exact_s(rates, 0, 37_501),
                Fraction(2) + Fraction(1, 125_001),
            )
            self.assertEqual(finish_time_exact_s(rates, 0, 412_501), Fraction(4))

    def test_write_log_manifest_quarantine_short_parts_and_no_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)

            # 1. Valid log with 1 full part (>=1s) and 1 short part (<1s).
            valid_data = _make_log([
                (500, 10_000, 500),      # short part (<1s) -> no CSV
                (1600, 125_000, 1000),   # gap 100ms -> full part 1s -> 1 CSV
                (2600, 250_000, 1000),
            ])
            valid_digest = hashlib.sha256(valid_data).hexdigest()
            entry = write_log(out_dir, 1, "norway/bus.test-a/report.2011-01-01_0000CET.log", valid_digest, valid_data)

            csv_files = sorted(p for p in out_dir.rglob("*.csv") if p.is_file())
            self.assertEqual(len(csv_files), 1)
            written_bytes = csv_files[0].read_bytes()
            self.assertEqual(
                written_bytes,
                b"second,rate_mbps\n0,1.000000\n1,2.000000\n",
            )
            self.assertEqual(load_trace_csv(csv_files[0]), (1, 2))
            self.assertEqual(entry["status"], "converted")
            self.assertIs(entry["reversed"], False)
            self.assertEqual(entry["source"], "norway/bus.test-a/report.2011-01-01_0000CET.log")
            self.assertEqual(entry["raw_sha256"], valid_digest)
            self.assertEqual(entry["log_sha256"], valid_digest)
            self.assertEqual(len(entry["parts"]), 2)
            # Short part (<1s) has no CSV file; full part has file and matching SHA-256.
            self.assertNotIn("file", entry["parts"][0])
            self.assertEqual(entry["parts"][0]["seconds"], 0)
            self.assertEqual(entry["parts"][0]["tail_ms"], 500)
            self.assertEqual(entry["parts"][0]["tail_bytes"], 10_000)
            self.assertEqual(entry["parts"][1]["file"], csv_files[0].name)
            self.assertEqual(entry["parts"][1]["sha256"], hashlib.sha256(written_bytes).hexdigest())
            self.assertEqual(entry["parts"][1]["seconds"], 2)

            # Verify checksum and no-overwrite on rerun with same index.
            orig_bytes = csv_files[0].read_bytes()
            with self.assertRaises(FileExistsError):
                write_log(out_dir, 1, "norway/bus.test-a/report.2011-01-01_0000CET.log", valid_digest, valid_data)
            self.assertEqual(csv_files[0].read_bytes(), orig_bytes)

            # 2. Invalid log (overlap) -> quarantined with reason, empty parts, no CSV written.
            bad_data = _make_log([(1000, 100, 1000), (1999, 100, 1000)])
            bad_digest = hashlib.sha256(bad_data).hexdigest()
            before_files = set(out_dir.rglob("*"))
            q_entry = write_log(out_dir, 2, "ghent/report_bad.log", bad_digest, bad_data)
            after_files = set(out_dir.rglob("*"))

            self.assertEqual(after_files, before_files)
            self.assertEqual(q_entry["status"], "quarantined")
            self.assertTrue(q_entry["reason"])
            self.assertEqual(list(q_entry["parts"]), [])


if __name__ == "__main__":
    unittest.main()
