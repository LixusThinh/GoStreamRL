"""Independent specification tests for gap-filled trace stitching (S08A)."""

from dataclasses import FrozenInstanceError, fields, is_dataclass
from fractions import Fraction
from pathlib import Path
import tempfile
import unittest

from ml.environments.gap_fill import GAP_MODES, Stitched, stitch, stitched_csv_bytes
from ml.environments.trace_clock import finish_time_exact_s
from ml.environments.trace_csv import load_trace_csv
from ml.environments.trace_preprocess import Part, convert_log


def _make_log(rows: list[tuple[int, int, int]], *, col1: str = "1285777400") -> bytes:
    """Build synthetic 6-column log bytes matching trace_preprocess format."""
    lines = [
        f"{col1} {end_ms} 0.0 0.0 {byte_count} {dur_ms}"
        for end_ms, byte_count, dur_ms in rows
    ]
    return ("\n".join(lines) + "\n").encode("ascii")


def _part(
    seconds: tuple[int, ...],
    *,
    start_ms: int = 0,
    duration_ms: int | None = None,
    tail_bytes: int = 0,
    gap_before_ms: int = 0,
    adjusted_ms: int = 0,
) -> Part:
    """Construct a valid Part fixture with explicit small hand-checked numbers."""
    dur = len(seconds) * 1000 if duration_ms is None else duration_ms
    return Part(
        start_ms=start_ms,
        duration_ms=dur,
        input_bytes=sum(seconds) + tail_bytes,
        seconds=seconds,
        gap_before_ms=gap_before_ms,
        adjusted_ms=adjusted_ms,
    )


class TestGapFillContract(unittest.TestCase):
    def assertConservationAndFillLayout(
        self, parts: tuple[Part, ...], result: Stitched, mode: str
    ) -> None:
        """Check universal byte-conservation and fill-span invariants."""
        self.assertIsInstance(result, Stitched)
        total_input = sum(p.input_bytes for p in parts)
        total_measured = sum(sum(p.seconds) for p in parts)
        total_tail = sum(p.tail_bytes for p in parts)

        self.assertEqual(result.measured_bytes, total_measured)
        self.assertEqual(result.measured_bytes, sum(result.seconds) - result.fill_bytes)
        self.assertEqual(result.dropped_tail_bytes, total_tail)
        self.assertEqual(total_input, result.measured_bytes + result.dropped_tail_bytes)
        if mode == "zero":
            self.assertEqual(result.fill_bytes, 0)

        # Fills must be strictly ordered, non-overlapping, non-adjacent, and interior.
        prev_end = 0
        for idx, (start, length) in enumerate(result.fills):
            self.assertIsInstance(start, int)
            self.assertIsInstance(length, int)
            self.assertGreater(length, 0)
            self.assertGreater(start, 0)
            self.assertLess(start + length, len(result.seconds))
            if idx > 0:
                self.assertGreater(start, prev_end)
            prev_end = start + length
            if mode == "zero":
                self.assertEqual(result.seconds[start : start + length], (0,) * length)

    def test_exports_and_stitched_frozen_dataclass_schema(self) -> None:
        self.assertEqual(GAP_MODES, ("hold_last", "zero"))
        self.assertTrue(is_dataclass(Stitched))
        self.assertEqual(
            tuple(f.name for f in fields(Stitched)),
            (
                "seconds",
                "fills",
                "measured_bytes",
                "fill_bytes",
                "dropped_tail_bytes",
                "leading_ms_dropped",
            ),
        )
        sample = stitch((_part((100,)),), "zero")
        with self.assertRaises(FrozenInstanceError):
            sample.fill_bytes = 999  # type: ignore[misc]

    def test_single_part_no_gap_matches_part_seconds_in_both_modes(self) -> None:
        # 1 part: 3 full seconds + 450 ms tail carrying 17 bytes.
        p0 = _part((10, 20, 30), duration_ms=3450, tail_bytes=17, gap_before_ms=0)
        parts = (p0,)
        for mode in GAP_MODES:
            with self.subTest(mode=mode):
                res = stitch(parts, mode)
                self.assertEqual(res.seconds, (10, 20, 30))
                self.assertEqual(res.fills, ())
                self.assertEqual(res.measured_bytes, 60)
                self.assertEqual(res.fill_bytes, 0)
                self.assertEqual(res.dropped_tail_bytes, 17)
                self.assertEqual(res.leading_ms_dropped, 0)
                self.assertConservationAndFillLayout(parts, res, mode)

    def test_exact_1000ms_gap_hold_last_uses_previous_part_last_second_and_zero_uses_zero(
        self,
    ) -> None:
        # Part A ends at 2000 ms with seconds (100, 250); gap = 1000 ms; Part B has (900, 50).
        # Hold-last must repeat 250 (A's last second), NOT 100 (A's first) and NOT 900/50 (B).
        p_a = _part((100, 250), start_ms=0, duration_ms=2000, gap_before_ms=0)
        p_b = _part((900, 50), start_ms=3000, duration_ms=2000, gap_before_ms=1000)
        parts = (p_a, p_b)

        res_hold = stitch(parts, "hold_last")
        self.assertEqual(res_hold.seconds, (100, 250, 250, 900, 50))
        self.assertEqual(res_hold.fills, ((2, 1),))
        self.assertEqual(res_hold.measured_bytes, 1300)
        self.assertEqual(res_hold.fill_bytes, 250)
        self.assertEqual(res_hold.dropped_tail_bytes, 0)
        self.assertEqual(res_hold.leading_ms_dropped, 0)
        self.assertConservationAndFillLayout(parts, res_hold, "hold_last")

        res_zero = stitch(parts, "zero")
        self.assertEqual(res_zero.seconds, (100, 250, 0, 900, 50))
        self.assertEqual(res_zero.fills, ((2, 1),))
        self.assertEqual(res_zero.measured_bytes, 1300)
        self.assertEqual(res_zero.fill_bytes, 0)
        self.assertEqual(res_zero.dropped_tail_bytes, 0)
        self.assertEqual(res_zero.leading_ms_dropped, 0)
        self.assertConservationAndFillLayout(parts, res_zero, "zero")

    def test_rounding_boundaries_499_500_1499_1500_and_2500_half_up_not_bankers(
        self,
    ) -> None:
        # Exact integer half-up rounding:
        # 499 -> 0, 500 -> 1, 1499 -> 1, 1500 -> 2, 2499 -> 2, 2500 -> 3 (banker's round(2.5) would be 2!).
        cases = [
            (499, 0),
            (500, 1),
            (1499, 1),
            (1500, 2),
            (2499, 2),
            (2500, 3),
        ]
        for gap_ms, expected_fill_len in cases:
            p_a = _part((77,), start_ms=0, duration_ms=1000, gap_before_ms=0)
            p_b = _part((88,), start_ms=1000 + gap_ms, duration_ms=1000, gap_before_ms=gap_ms)
            parts = (p_a, p_b)
            with self.subTest(gap_ms=gap_ms):
                res_hold = stitch(parts, "hold_last")
                res_zero = stitch(parts, "zero")

                expected_fills = ((1, expected_fill_len),) if expected_fill_len > 0 else ()
                self.assertEqual(res_hold.fills, expected_fills)
                self.assertEqual(res_zero.fills, expected_fills)
                self.assertEqual(res_hold.seconds, (77,) + (77,) * expected_fill_len + (88,))
                self.assertEqual(res_zero.seconds, (77,) + (0,) * expected_fill_len + (88,))
                self.assertEqual(res_hold.fill_bytes, 77 * expected_fill_len)
                self.assertEqual(res_zero.fill_bytes, 0)
                self.assertConservationAndFillLayout(parts, res_hold, "hold_last")
                self.assertConservationAndFillLayout(parts, res_zero, "zero")

    def test_tail_ms_plus_gap_combines_to_trigger_fill_second(self) -> None:
        # Part A has tail_ms = 320 ms (duration 1320 ms, tail_bytes = 12).
        # With gap_before_ms(B) = 179 -> wait_ms = 499 -> 0 fill seconds.
        # With gap_before_ms(B) = 180 -> wait_ms = 500 -> 1 fill second.
        p_a = _part((40,), start_ms=0, duration_ms=1320, tail_bytes=12)

        p_b_down = _part((90,), start_ms=1499, duration_ms=1000, gap_before_ms=179)
        res_down = stitch((p_a, p_b_down), "hold_last")
        self.assertEqual(res_down.seconds, (40, 90))
        self.assertEqual(res_down.fills, ())
        self.assertEqual(res_down.fill_bytes, 0)
        self.assertEqual(res_down.dropped_tail_bytes, 12)
        self.assertConservationAndFillLayout((p_a, p_b_down), res_down, "hold_last")

        p_b_up = _part((90,), start_ms=1500, duration_ms=1000, gap_before_ms=180)
        res_up = stitch((p_a, p_b_up), "hold_last")
        self.assertEqual(res_up.seconds, (40, 40, 90))
        self.assertEqual(res_up.fills, ((1, 1),))
        self.assertEqual(res_up.fill_bytes, 40)
        self.assertEqual(res_up.dropped_tail_bytes, 12)
        self.assertConservationAndFillLayout((p_a, p_b_up), res_up, "hold_last")

    def test_empty_parts_in_middle_advance_wait_and_drop_bytes(self) -> None:
        # A: [0, 1200) -> 1 sec (50 B), tail_ms=200, tail_bytes=7
        # E1: [1300, 1700) -> empty, gap=100, dur=400, input=11 (all tail)
        # E2: [1900, 2400) -> empty, gap=200, dur=500, input=13 (all tail)
        # B: [2500, 3500) -> 1 sec (99 B), gap=100, tail_bytes=0
        # wait_ms = 200 + (100 + 400) + (200 + 500) + 100 = 1500 ms -> 2 fill seconds.
        p_a = _part((50,), start_ms=0, duration_ms=1200, tail_bytes=7, gap_before_ms=0)
        e1 = _part((), start_ms=1300, duration_ms=400, tail_bytes=11, gap_before_ms=100)
        e2 = _part((), start_ms=1900, duration_ms=500, tail_bytes=13, gap_before_ms=200)
        p_b = _part((99,), start_ms=2500, duration_ms=1000, tail_bytes=0, gap_before_ms=100)
        parts = (p_a, e1, e2, p_b)

        res_hold = stitch(parts, "hold_last")
        self.assertEqual(res_hold.seconds, (50, 50, 50, 99))
        self.assertEqual(res_hold.fills, ((1, 2),))
        self.assertEqual(res_hold.measured_bytes, 149)
        self.assertEqual(res_hold.fill_bytes, 100)
        self.assertEqual(res_hold.dropped_tail_bytes, 31)
        self.assertEqual(res_hold.leading_ms_dropped, 0)
        self.assertConservationAndFillLayout(parts, res_hold, "hold_last")

        res_zero = stitch(parts, "zero")
        self.assertEqual(res_zero.seconds, (50, 0, 0, 99))
        self.assertEqual(res_zero.fills, ((1, 2),))
        self.assertEqual(res_zero.measured_bytes, 149)
        self.assertEqual(res_zero.fill_bytes, 0)
        self.assertEqual(res_zero.dropped_tail_bytes, 31)
        self.assertEqual(res_zero.leading_ms_dropped, 0)
        self.assertConservationAndFillLayout(parts, res_zero, "zero")

    def test_leading_empty_parts_and_leading_ms_dropped_decision(self) -> None:
        # Documented decision: leading_ms_dropped includes gap_before_ms + duration_ms of
        # all leading empty parts PLUS gap_before_ms of the first data-bearing part, so it
        # equals the exact wall-clock offset first_data.start_ms - parts[0].start_ms.
        # E0: [0, 400), gap=0, dur=400, input=19
        # E1: [600, 950), gap=200, dur=350, input=23
        # P2: [1550, 3550), gap=600, dur=2000, seconds=(300, 400), tail=5
        # Expected leading_ms_dropped = (0 + 400) + (200 + 350) + 600 = 1550 ms.
        e0 = _part((), start_ms=0, duration_ms=400, tail_bytes=19, gap_before_ms=0)
        e1 = _part((), start_ms=600, duration_ms=350, tail_bytes=23, gap_before_ms=200)
        p2 = _part((300, 400), start_ms=1550, duration_ms=2000, tail_bytes=5, gap_before_ms=600)
        parts = (e0, e1, p2)

        for mode in GAP_MODES:
            with self.subTest(mode=mode):
                res = stitch(parts, mode)
                self.assertEqual(res.seconds, (300, 400))
                self.assertEqual(res.fills, ())
                self.assertEqual(res.measured_bytes, 700)
                self.assertEqual(res.fill_bytes, 0)
                self.assertEqual(res.dropped_tail_bytes, 47)
                self.assertEqual(res.leading_ms_dropped, 1550)
                self.assertEqual(res.leading_ms_dropped, p2.start_ms - e0.start_ms)
                self.assertConservationAndFillLayout(parts, res, mode)

    def test_trailing_empty_parts_not_filled_and_all_empty_parts_return_empty_stitched(
        self,
    ) -> None:
        # Trailing empty parts must NOT emit fills and must NOT affect leading_ms_dropped,
        # while their bytes still count in dropped_tail_bytes.
        p0 = _part((120,), start_ms=0, duration_ms=1400, tail_bytes=8, gap_before_ms=0)
        e_tail = _part((), start_ms=4400, duration_ms=800, tail_bytes=25, gap_before_ms=3000)
        for mode in GAP_MODES:
            with self.subTest(case="trailing", mode=mode):
                res = stitch((p0, e_tail), mode)
                self.assertEqual(res.seconds, (120,))
                self.assertEqual(res.fills, ())
                self.assertEqual(res.measured_bytes, 120)
                self.assertEqual(res.fill_bytes, 0)
                self.assertEqual(res.dropped_tail_bytes, 33)
                self.assertEqual(res.leading_ms_dropped, 0)
                self.assertConservationAndFillLayout((p0, e_tail), res, mode)

        # All parts empty -> empty Stitched preserving byte conservation; CSV serialization raises.
        e0 = _part((), start_ms=0, duration_ms=300, tail_bytes=9, gap_before_ms=0)
        e1 = _part((), start_ms=800, duration_ms=450, tail_bytes=14, gap_before_ms=500)
        for mode in GAP_MODES:
            with self.subTest(case="all_empty", mode=mode):
                res = stitch((e0, e1), mode)
                self.assertEqual(res.seconds, ())
                self.assertEqual(res.fills, ())
                self.assertEqual(res.measured_bytes, 0)
                self.assertEqual(res.fill_bytes, 0)
                self.assertEqual(res.dropped_tail_bytes, 23)
                self.assertEqual(res.leading_ms_dropped, 1250)
                self.assertConservationAndFillLayout((e0, e1), res, mode)
                with self.assertRaises(ValueError):
                    stitched_csv_bytes(res)

    def test_two_consecutive_gaps_and_zero_valued_hold_last_span(self) -> None:
        # P0: (10, 20) dur=2000 -> gap 1600 ms -> 2 fills of 20 at indices 2..3
        # P1: (0,)     dur=1400 -> gap 1100 ms (wait=1500) -> 2 fills of 0 at indices 5..6
        # P2: (30, 40) dur=2100 -> gap 200 ms (wait=300) -> 0 fills
        # P3: (50,)    dur=1000
        p0 = _part((10, 20), start_ms=0, duration_ms=2000, tail_bytes=0, gap_before_ms=0)
        p1 = _part((0,), start_ms=3600, duration_ms=1400, tail_bytes=3, gap_before_ms=1600)
        p2 = _part((30, 40), start_ms=6100, duration_ms=2100, tail_bytes=4, gap_before_ms=1100)
        p3 = _part((50,), start_ms=8400, duration_ms=1000, tail_bytes=0, gap_before_ms=200)
        parts = (p0, p1, p2, p3)

        res_hold = stitch(parts, "hold_last")
        # Indices: 0:10, 1:20, [2:20, 3:20], 4:0, [5:0, 6:0], 7:30, 8:40, 9:50
        self.assertEqual(res_hold.seconds, (10, 20, 20, 20, 0, 0, 0, 30, 40, 50))
        self.assertEqual(res_hold.fills, ((2, 2), (5, 2)))
        self.assertEqual(res_hold.measured_bytes, 150)
        self.assertEqual(res_hold.fill_bytes, 40)
        self.assertEqual(res_hold.dropped_tail_bytes, 7)
        self.assertEqual(res_hold.leading_ms_dropped, 0)
        self.assertConservationAndFillLayout(parts, res_hold, "hold_last")

        res_zero = stitch(parts, "zero")
        self.assertEqual(res_zero.seconds, (10, 20, 0, 0, 0, 0, 0, 30, 40, 50))
        self.assertEqual(res_zero.fills, ((2, 2), (5, 2)))
        self.assertEqual(res_zero.measured_bytes, 150)
        self.assertEqual(res_zero.fill_bytes, 0)
        self.assertEqual(res_zero.dropped_tail_bytes, 7)
        self.assertConservationAndFillLayout(parts, res_zero, "zero")

    def test_invalid_inputs_raise_value_error(self) -> None:
        valid_part = _part((125_000,))

        for bad_mode in ("", "HOLD_LAST", "linear", "mean", None, 0, b"zero", []):
            with self.subTest(bad_mode=bad_mode):
                with self.assertRaises(ValueError):
                    stitch((valid_part,), bad_mode)  # type: ignore[arg-type]

        for bad_parts in ((), [], None, "abc", b"abc", (123,), (valid_part, "not_a_part")):
            with self.subTest(bad_parts=bad_parts):
                with self.assertRaises(ValueError):
                    stitch(bad_parts, "zero")  # type: ignore[arg-type]

        bad_part_instances = [
            Part(0, -1, 0, (), 0, 0),
            Part(0, 1000, -1, (), 0, 0),
            Part(0, 1000, 100, (100,), -1, 0),
            Part(0, 1000, 50, (100,), 0, 0),  # measured > input_bytes
            Part(0, 1000, 100, (-1,), 0, 0),
            Part(0, 1000, 100, (True,), 0, 0),  # bool in seconds
        ]
        for bad_part in bad_part_instances:
            with self.subTest(bad_part=bad_part):
                with self.assertRaises(ValueError):
                    stitch((bad_part,), "hold_last")

        with self.assertRaises(ValueError):
            stitched_csv_bytes(Stitched((), (), 0, 0, 0, 0))
        with self.assertRaises(ValueError):
            stitched_csv_bytes("not_stitched")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            stitched_csv_bytes(Stitched((-1,), (), 0, 0, 0, 0))

    def test_stitched_csv_bytes_exact_formatting_and_load_trace_csv_fraction_roundtrip(
        self,
    ) -> None:
        # Choose tricky byte counts: exact integer Mbps (125_000 -> 1.000000),
        # 0.3 Mbps (37_500 -> 0.300000), 1 byte (0.000008), 125_001 (1.000008), and 0.
        p_a = _part((37_500, 125_001), start_ms=0, duration_ms=2000)
        p_b = _part((1, 250_000), start_ms=4000, duration_ms=2000, gap_before_ms=2000)

        for mode, expected_secs in (
            ("hold_last", (37_500, 125_001, 125_001, 125_001, 1, 250_000)),
            ("zero", (37_500, 125_001, 0, 0, 1, 250_000)),
        ):
            with self.subTest(mode=mode):
                stitched = stitch((p_a, p_b), mode)
                self.assertEqual(stitched.seconds, expected_secs)
                raw_csv = stitched_csv_bytes(stitched)
                self.assertNotIn(b"\r", raw_csv)
                self.assertTrue(raw_csv.endswith(b"\n"))

                expected_lines = ["second,rate_mbps"]
                for i, n in enumerate(expected_secs):
                    w, f = divmod(n * 8, 1_000_000)
                    expected_lines.append(f"{i},{w}.{f:06d}")
                self.assertEqual(raw_csv, ("\n".join(expected_lines) + "\n").encode("ascii"))

                with tempfile.TemporaryDirectory() as tmp:
                    csv_path = Path(tmp) / f"{mode}.csv"
                    csv_path.write_bytes(raw_csv)
                    rates = load_trace_csv(csv_path)
                    self.assertEqual(len(rates), len(expected_secs))
                    recovered = tuple(Fraction(str(rate)) * 125_000 for rate in rates)
                    self.assertEqual(recovered, tuple(Fraction(n) for n in expected_secs))

        # Verify no float precision loss in stitched_csv_bytes even above 2**53.
        huge = 125_000 * 10**16 + 1
        huge_stitched = stitch((_part((huge,)),), "zero")
        self.assertEqual(
            stitched_csv_bytes(huge_stitched),
            b"second,rate_mbps\n0,10000000000000000.000008\n",
        )

    def test_end_to_end_synthetic_6col_log_convert_log_stitch_and_replay(self) -> None:
        # Synthetic 6-column log exercising:
        # - Leading empty part E0: [0, 400) dur=400, 4_000 B
        # - Gap 600 ms (> 20 ms) -> Part P1:
        #     row [1000, 2000): 125_000 B (sec 0 = 125_000)
        #     row [2010, 3000): 250_000 B (jitter 10 ms <= 20 ms, stretched to [2000, 3000) -> sec 1 = 250_000)
        #     row [3000, 3300): 30_000 B (tail_ms = 300, tail_bytes = 30_000)
        # - Gap 200 ms (> 20 ms) -> Empty part E2: [3500, 4100) dur=600, 6_000 B
        # - Gap 400 ms (> 20 ms) -> Part P3:
        #     row [4500, 5500): 37_500 B (sec 0 = 37_500)
        #   Wait between P1 and P3 = tail_ms(P1)=300 + (E2.gap=200 + E2.dur=600) + P3.gap=400 = 1500 ms -> 2 fills!
        # - Gap 1000 ms (> 20 ms) -> Part P4:
        #     row [6500, 7500): 62_500 B
        #   Wait between P3 and P4 = 0 + 1000 = 1000 ms -> 1 fill!
        # - Gap 2000 ms (> 20 ms) -> Trailing empty part E5: [9500, 9900) dur=400, 5_000 B (not filled!)
        rows = [
            (400, 4_000, 400),
            (2000, 125_000, 1000),
            (3000, 250_000, 990),
            (3300, 30_000, 300),
            (4100, 6_000, 600),
            (5500, 37_500, 1000),
            (7500, 62_500, 1000),
            (9900, 5_000, 400),
        ]
        was_reversed, parts = convert_log(_make_log(rows))
        self.assertIs(was_reversed, False)
        self.assertEqual(len(parts), 6)

        # Reversed log must produce identical stitched output.
        was_reversed_rev, parts_rev = convert_log(_make_log(list(reversed(rows))))
        self.assertIs(was_reversed_rev, True)
        self.assertEqual(parts_rev, parts)

        # Hand-calculated oracle:
        # measured_bytes = 125_000 + 250_000 + 37_500 + 62_500 = 475_000
        # dropped_tail_bytes = 4_000 (E0) + 30_000 (P1) + 6_000 (E2) + 0 (P3) + 0 (P4) + 5_000 (E5) = 45_000
        # total input_bytes = 520_000 == 475_000 + 45_000
        # leading_ms_dropped = E0.dur(400) + P1.gap(600) = 1000 ms
        # hold_last seconds: (125_000, 250_000, [250_000, 250_000], 37_500, [37_500], 62_500)
        # zero seconds:      (125_000, 250_000, [0, 0],             37_500, [0],      62_500)
        res_hold = stitch(parts, "hold_last")
        self.assertEqual(res_hold, stitch(parts_rev, "hold_last"))
        self.assertEqual(
            res_hold.seconds,
            (125_000, 250_000, 250_000, 250_000, 37_500, 37_500, 62_500),
        )
        self.assertEqual(res_hold.fills, ((2, 2), (5, 1)))
        self.assertEqual(res_hold.measured_bytes, 475_000)
        self.assertEqual(res_hold.fill_bytes, 537_500)
        self.assertEqual(res_hold.dropped_tail_bytes, 45_000)
        self.assertEqual(res_hold.leading_ms_dropped, 1000)
        self.assertConservationAndFillLayout(parts, res_hold, "hold_last")

        res_zero = stitch(parts, "zero")
        self.assertEqual(res_zero, stitch(parts_rev, "zero"))
        self.assertEqual(
            res_zero.seconds,
            (125_000, 250_000, 0, 0, 37_500, 0, 62_500),
        )
        self.assertEqual(res_zero.fills, ((2, 2), (5, 1)))
        self.assertEqual(res_zero.measured_bytes, 475_000)
        self.assertEqual(res_zero.fill_bytes, 0)
        self.assertEqual(res_zero.dropped_tail_bytes, 45_000)
        self.assertEqual(res_zero.leading_ms_dropped, 1000)
        self.assertConservationAndFillLayout(parts, res_zero, "zero")

        # Round-trip both stitched modes through CSV -> load_trace_csv -> S01 trace_clock.
        with tempfile.TemporaryDirectory() as tmp:
            hold_path = Path(tmp) / "e2e_hold.csv"
            hold_path.write_bytes(stitched_csv_bytes(res_hold))
            hold_rates = load_trace_csv(hold_path)
            self.assertEqual(hold_rates, (1, 2, 2, 2, 0.3, 0.3, 0.5))
            self.assertEqual(
                finish_time_exact_s(hold_rates, 0, sum(res_hold.seconds)),
                Fraction(7),
            )

            zero_path = Path(tmp) / "e2e_zero.csv"
            zero_path.write_bytes(stitched_csv_bytes(res_zero))
            zero_rates = load_trace_csv(zero_path)
            self.assertEqual(zero_rates, (1, 2, 0, 0, 0.3, 0, 0.5))
            # Downloading 375_001 bytes finishes 1/37_500 s into second 4 (skipping zero-filled secs 2-3).
            self.assertEqual(
                finish_time_exact_s(zero_rates, 0, 375_001),
                Fraction(4) + Fraction(1, 37_500),
            )
            self.assertEqual(
                finish_time_exact_s(zero_rates, 0, sum(res_zero.seconds)),
                Fraction(7),
            )


if __name__ == "__main__":
    unittest.main()
