"""Independent unittest suite for ml.environments.trace_clock (S01).

Designed solely from the S01 contract in docs/sessions/S01.md before
inspecting any product implementation. Uses only the Python 3.11 standard
library and absolute time tolerance 1e-9 s.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
import math
import unittest

from ml.environments.trace_clock import (
    TraceExhausted,
    finish_time_exact_s,
    finish_time_s,
)

BYTES_PER_MBPS_PER_S = 125_000
ABS_TOL_S = 1e-9


def _to_exact_fraction(value: int | float) -> Fraction:
    """Convert int/float to exact Fraction using Codex S01 decimal convention.

    Ints are kept exact (never via float or str); floats use decimal str(x).
    """
    if isinstance(value, int) and not isinstance(value, bool):
        return Fraction(value)
    return Fraction(str(value))


def _exact_finish_time_s(
    rates_mbps: list[int | float] | tuple[int | float, ...],
    start_s: int | float,
    size_bytes: int,
) -> float:
    """Exact decimal-rational reference oracle aligned with Codex S01 decision."""
    if size_bytes == 0:
        return float(start_s)

    t = _to_exact_fraction(start_s)
    remaining = Fraction(size_bytes)
    idx = math.floor(t)
    n = len(rates_mbps)

    while idx < n:
        rate_bps = _to_exact_fraction(rates_mbps[idx]) * BYTES_PER_MBPS_PER_S
        dt_avail = Fraction(idx + 1) - t
        if rate_bps > 0:
            cap = rate_bps * dt_avail
            if remaining <= cap:
                return float(t + remaining / rate_bps)
            remaining -= cap
        idx += 1
        t = Fraction(idx)

    raise TraceExhausted("exact oracle exhausted")


class TestTraceClockContract(unittest.TestCase):
    """Contract-driven independent tests for finish_time_s and TraceExhausted."""

    def assertTimeEqual(
        self,
        actual: object,
        expected: float,
        msg: str | None = None,
    ) -> None:
        self.assertIsInstance(actual, (int, float), msg=msg)
        self.assertNotIsInstance(actual, bool, msg=msg)
        self.assertTrue(math.isfinite(actual), msg=msg)
        self.assertAlmostEqual(actual, expected, delta=ABS_TOL_S, msg=msg)

    # ------------------------------------------------------------------
    # 1. Exception hierarchy & tuple/list acceptance
    # ------------------------------------------------------------------

    def test_trace_exhausted_inherits_from_runtime_error(self) -> None:
        self.assertTrue(issubclass(TraceExhausted, RuntimeError))

    def test_accepts_both_list_and_tuple_with_int_and_float(self) -> None:
        list_result = finish_time_s([2, 4.0], 0, 375_000)
        tuple_result = finish_time_s((2, 4.0), 0.0, 375_000)
        # [0, 1): 250_000 B; [1, 2): 125_000 / 500_000 = 0.25 s -> 1.25 s
        self.assertTimeEqual(list_result, 1.25)
        self.assertTimeEqual(tuple_result, 1.25)

    # ------------------------------------------------------------------
    # 2. Fractional time consumption
    # ------------------------------------------------------------------

    def test_fractional_single_interval_mid_start_and_finish(self) -> None:
        # 4 Mbps = 500_000 B/s; 125_000 B takes 0.25 s -> 0.25 + 0.25 = 0.5 s
        actual = finish_time_s([4.0], 0.25, 125_000)
        self.assertTimeEqual(actual, 0.5)

    def test_fractional_non_dyadic_duration(self) -> None:
        # 3 Mbps = 375_000 B/s; 125_000 B takes 1/3 s from 0.1 s
        actual = finish_time_s([3.0], 0.1, 125_000)
        self.assertTimeEqual(actual, 0.1 + 1.0 / 3.0)

    def test_fractional_spanning_multiple_intervals(self) -> None:
        # Rates: [250_000, 625_000, 125_000] B/s; start_s = 0.6; size = 750_000 B
        # [0.6, 1.0): 100_000 B; [1, 2): 625_000 B; [2, 3): 25_000 / 125_000 = 0.2 s
        actual = finish_time_s([2.0, 5.0, 1.0], 0.6, 750_000)
        self.assertTimeEqual(actual, 2.2)

    def test_sub_byte_per_second_rate_preserves_fractional_bytes(self) -> None:
        # Catches implementations that truncate per-second capacity to int bytes.
        # 1e-6 Mbps = 0.125 B/s -> [0, 1) delivers 0.125 B, leaving 0.875 B.
        # [1, 2) at 1 Mbps (125_000 B/s) takes 0.875 / 125_000 = 7e-6 s.
        actual = finish_time_s([1e-6, 1.0], 0.0, 1)
        self.assertTimeEqual(actual, 1.0 + 0.875 / 125_000.0)

    def test_multi_second_sub_byte_accumulation(self) -> None:
        # 4e-6 Mbps = 0.5 B/s -> 3 bytes takes exactly 6.0 s.
        rates = [4e-6] * 10
        self.assertTimeEqual(finish_time_s(rates, 0.0, 3), 6.0)
        self.assertTimeEqual(finish_time_s(rates, 0.5, 3), 6.5)

    # ------------------------------------------------------------------
    # 3. Regression test: losing remaining fractional time between segments
    # ------------------------------------------------------------------

    def test_preserves_remaining_fraction_multiple_segments_in_one_second(self) -> None:
        # 4 Mbps = 500_000 B/s. Five 100_000-byte segments fit inside [0, 1).
        # Any clock that drops remaining fractional seconds between downloads
        # jumps to t=1.0 after segment 1 and either overshoots or raises TraceExhausted.
        rates = [4.0]
        t = 0.0
        expected_times = [0.2, 0.4, 0.6, 0.8, 1.0]
        for expected in expected_times:
            t = finish_time_s(rates, t, 100_000)
            self.assertTimeEqual(t, expected)

    def test_preserves_remaining_fraction_across_asymmetric_boundary(self) -> None:
        # Rates: [250_000, 1_000_000, 125_000] B/s.
        # Seg 1 (62_500 B from 0.0) -> 0.25 s (0.75 s / 187_500 B remain in [0, 1)).
        # Seg 2 (387_500 B from 0.25) -> 187_500 B in [0.25, 1.0) + 200_000 B in [1, 2) -> 1.2 s.
        #   - Dropping remaining [0.25, 1.0) gives 1.3875 s (wrong by +0.1875 s).
        #   - Truncating start_s=0.25 to floor=0.0 gives 1.1375 s (wrong by -0.0625 s).
        # Seg 3 (800_000 B from 1.2) -> uses remaining 0.8 s of [1, 2) -> exactly 2.0 s.
        rates = [2.0, 8.0, 1.0]
        t1 = finish_time_s(rates, 0.0, 62_500)
        self.assertTimeEqual(t1, 0.25)

        t2 = finish_time_s(rates, t1, 387_500)
        self.assertTimeEqual(t2, 1.2)

        t3 = finish_time_s(rates, t2, 800_000)
        self.assertTimeEqual(t3, 2.0)

        t_combined = finish_time_s(rates, 0.0, 62_500 + 387_500 + 800_000)
        self.assertTimeEqual(t_combined, 2.0)

    # ------------------------------------------------------------------
    # 4. Multiple sequential downloads (realistic DASH chain)
    # ------------------------------------------------------------------

    def test_multiple_sequential_downloads_realistic_dash_chain(self) -> None:
        rates = [3.0, 6.0, 1.5, 0.0, 4.0, 8.0, 2.0, 5.0, 10.0, 0.5, 2.5, 4.0]
        segments_and_expected = [
            (562_500, 1.25),
            (750_000, 3.0),
            (1_000_000, 5.5),
            (1_500_000, 8.1),
            (1_500_000, 11.0),
            (250_000, 11.5),
        ]
        t = 0.0
        for idx, (size_bytes, expected_s) in enumerate(segments_and_expected):
            t = finish_time_s(rates, t, size_bytes)
            self.assertTimeEqual(t, expected_s, msg=f"segment {idx} mismatch")

    # ------------------------------------------------------------------
    # 5. Exact interval boundaries
    # ------------------------------------------------------------------

    def test_exact_interval_boundaries(self) -> None:
        rates = [2.0, 4.0]
        self.assertTimeEqual(finish_time_s(rates, 0.0, 250_000), 1.0)
        self.assertTimeEqual(finish_time_s(rates, 1.0, 500_000), 2.0)
        self.assertTimeEqual(finish_time_s(rates, 0.0, 750_000), 2.0)

    def test_exact_boundary_before_outage_returns_earliest_time(self) -> None:
        # Must return earliest finish time 1.0, not skip across [1, 2) to 2.0.
        self.assertTimeEqual(finish_time_s([4.0, 0.0, 8.0], 0.5, 250_000), 1.0)

    def test_exact_boundary_before_trailing_zeros_returns_earliest_time(self) -> None:
        # Must return 1.0, not 3.0 and not TraceExhausted.
        self.assertTimeEqual(finish_time_s([2.0, 0.0, 0.0], 0.0, 250_000), 1.0)

    # ------------------------------------------------------------------
    # 6. One-byte boundary cases
    # ------------------------------------------------------------------

    def test_one_byte_boundary_across_outage(self) -> None:
        # [0.25, 1.0) at 4 Mbps (500_000 B/s) holds exactly 375_000 B.
        # [1, 2) is an outage; [2, 3) is 8 Mbps (1_000_000 B/s).
        rates = [4.0, 0.0, 8.0]
        t_minus = finish_time_s(rates, 0.25, 374_999)
        t_exact = finish_time_s(rates, 0.25, 375_000)
        t_plus = finish_time_s(rates, 0.25, 375_001)

        self.assertTimeEqual(t_minus, 1.0 - 1.0 / 500_000.0)
        self.assertTimeEqual(t_exact, 1.0)
        self.assertTimeEqual(t_plus, 2.0 + 1.0 / 1_000_000.0)

    def test_one_byte_boundary_at_trace_end(self) -> None:
        # [0.5, 1.0) at 2 Mbps -> 125_000 B; [1, 2) at 4 Mbps -> 500_000 B; total = 625_000 B.
        rates = [2.0, 4.0]
        self.assertTimeEqual(finish_time_s(rates, 0.5, 624_999), 2.0 - 1.0 / 500_000.0)
        self.assertTimeEqual(finish_time_s(rates, 0.5, 625_000), 2.0)
        with self.assertRaises(TraceExhausted):
            finish_time_s(rates, 0.5, 625_001)

    def test_one_byte_boundary_high_realistic_throughput_100_mbps(self) -> None:
        # 100 Mbps = 12_500_000 B/s (1 byte = 8e-8 s >> 1e-9 s tolerance).
        # 50 Mbps = 6_250_000 B/s (1 byte = 1.6e-7 s).
        rates = [100.0, 50.0]
        t_minus = finish_time_s(rates, 0.0, 12_499_999)
        t_exact = finish_time_s(rates, 0.0, 12_500_000)
        t_plus = finish_time_s(rates, 0.0, 12_500_001)

        self.assertTimeEqual(t_minus, 1.0 - 1.0 / 12_500_000.0)
        self.assertTimeEqual(t_exact, 1.0)
        self.assertTimeEqual(t_plus, 1.0 + 1.0 / 6_250_000.0)
        self.assertLess(t_minus, t_exact)
        self.assertLess(t_exact, t_plus)

    def test_one_byte_boundary_near_trace_end_dyadic_start(self) -> None:
        # start_s = 2 - 1/1024 (exact dyadic). Remaining capacity at 8 Mbps = 976.5625 B.
        rates = [8.0, 8.0]
        start_s = 2.0 - 1.0 / 1024.0
        self.assertTimeEqual(
            finish_time_s(rates, start_s, 976),
            start_s + 976.0 / 1_000_000.0,
        )
        with self.assertRaises(TraceExhausted):
            finish_time_s(rates, start_s, 977)

    def test_one_byte_boundary_on_long_1000s_trace(self) -> None:
        # Each 4-second block sums to 8.0 Mbps -> exactly 1_000_000 B.
        # 250 blocks = 1000 s -> total capacity = 250_000_000 B.
        # Last interval rate is 3.5 Mbps = 437_500 B/s.
        rates = [1.5, 2.25, 0.75, 3.5] * 250
        self.assertTimeEqual(
            finish_time_s(rates, 0.0, 249_999_999),
            1000.0 - 1.0 / 437_500.0,
        )
        self.assertTimeEqual(finish_time_s(rates, 0.0, 250_000_000), 1000.0)
        with self.assertRaises(TraceExhausted):
            finish_time_s(rates, 0.0, 250_000_001)

    # ------------------------------------------------------------------
    # 7. Zero bandwidth
    # ------------------------------------------------------------------

    def test_all_zero_bandwidth_trace(self) -> None:
        rates = [0.0, 0.0, 0.0]
        self.assertTimeEqual(finish_time_s(rates, 0.0, 0), 0.0)
        self.assertTimeEqual(finish_time_s(rates, 1.5, 0), 1.5)
        self.assertTimeEqual(finish_time_s(rates, 3.0, 0), 3.0)
        with self.assertRaises(TraceExhausted):
            finish_time_s(rates, 0.0, 1)
        with self.assertRaises(TraceExhausted):
            finish_time_s(rates, 2.5, 1)

    def test_leading_and_trailing_zero_bandwidth(self) -> None:
        # Leading zeros: [0, 2) has 0 B; [2, 3) at 4 Mbps (500_000 B/s).
        self.assertTimeEqual(finish_time_s([0.0, 0.0, 4.0], 0.0, 250_000), 2.5)
        self.assertTimeEqual(
            finish_time_s([0.0, 0.0, 4.0], 1.25, 1),
            2.0 + 1.0 / 500_000.0,
        )
        # Trailing zeros: [0.5, 1.0) at 4 Mbps holds 250_000 B; +1 B cannot finish.
        self.assertTimeEqual(finish_time_s([4.0, 0.0, 0.0], 0.5, 250_000), 1.0)
        with self.assertRaises(TraceExhausted):
            finish_time_s([4.0, 0.0, 0.0], 0.5, 250_001)

    # ------------------------------------------------------------------
    # 8. Temporary network outage
    # ------------------------------------------------------------------

    def test_temporary_multi_second_outage(self) -> None:
        # [0.5, 1.0) at 2 Mbps -> 125_000 B; [1, 4) outage; [4, 5) at 4 Mbps -> 250_000 B in 0.5 s.
        rates = [2.0, 0.0, 0.0, 0.0, 4.0]
        self.assertTimeEqual(finish_time_s(rates, 0.5, 375_000), 4.5)

    def test_starting_mid_outage(self) -> None:
        rates = [2.0, 0.0, 0.0, 4.0]
        # [1.75, 3.0) outage; [3, 4) at 500_000 B/s -> 125_000 B takes 0.25 s -> 3.25 s.
        self.assertTimeEqual(finish_time_s(rates, 1.75, 125_000), 3.25)

    def test_multiple_alternating_outages(self) -> None:
        # [0, 1): 125_000 B; [1, 2): 0; [2, 3): 250_000 B; [3, 5): 0; [5, 6): 100_000 / 500_000 = 0.2 s
        rates = [1.0, 0.0, 2.0, 0.0, 0.0, 4.0]
        self.assertTimeEqual(finish_time_s(rates, 0.0, 475_000), 5.2)

    # ------------------------------------------------------------------
    # 9. Trace exhaustion (finite trace, no wrap-around)
    # ------------------------------------------------------------------

    def test_trace_exhaustion_at_exact_end_nonzero_size(self) -> None:
        # Must raise TraceExhausted (not IndexError) when start_s == len(rates) and size_bytes > 0.
        with self.assertRaises(TraceExhausted):
            finish_time_s([5.0, 5.0], 2.0, 1)

    def test_trace_does_not_wrap_around(self) -> None:
        # Interval 0 has 10 Mbps (1_250_000 B), interval 1 has 1 Mbps (125_000 B).
        # Starting at t=1.0 cannot wrap back to interval 0.
        with self.assertRaises(TraceExhausted):
            finish_time_s([10.0, 1.0], 1.0, 125_001)

    def test_trace_exhaustion_mid_interval(self) -> None:
        # [0.25, 1.0) at 1 Mbps holds 93_750 B.
        self.assertTimeEqual(finish_time_s([1.0], 0.25, 93_750), 1.0)
        with self.assertRaises(TraceExhausted):
            finish_time_s([1.0], 0.25, 93_751)

    def test_trace_exhaustion_only_zeros_remaining(self) -> None:
        with self.assertRaises(TraceExhausted):
            finish_time_s([10.0, 0.0, 0.0], 1.0, 1)

    # ------------------------------------------------------------------
    # 10. Zero-byte download
    # ------------------------------------------------------------------

    def test_zero_byte_download_returns_start_time_without_advancing(self) -> None:
        cases = [
            ([2.0, 4.0], 0, 0.0),
            ([2.0, 4.0], 0.0, 0.0),
            ([2.0, 4.0], 0.375, 0.375),
            ([2.0, 4.0], 1.0, 1.0),
            ([2.0, 4.0], 2.0, 2.0),
            ((0.0, 5.0), 0.0, 0.0),
            ((0.0, 5.0), 0.5, 0.5),
            ([0.0], 1.0, 1.0),
        ]
        for rates, start_s, expected in cases:
            with self.subTest(rates=rates, start_s=start_s):
                self.assertTimeEqual(finish_time_s(rates, start_s, 0), expected)

    # ------------------------------------------------------------------
    # 11. Invalid input validation
    # ------------------------------------------------------------------

    def test_invalid_rates_container_raises_value_error(self) -> None:
        bad_containers: list[object] = [
            [],
            (),
            None,
            "12",
            b"12",
            {1.0, 2.0},
            {0: 1.0},
            range(1, 3),
            (x for x in [1.0, 2.0]),
            1.0,
        ]
        for bad in bad_containers:
            with self.subTest(rates=repr(bad)):
                with self.assertRaises(ValueError):
                    finish_time_s(bad, 0.0, 0)  # type: ignore[arg-type]

    def test_invalid_rate_elements_raise_value_error(self) -> None:
        bad_elements: list[object] = [
            -1,
            -1e-12,
            float("nan"),
            float("inf"),
            float("-inf"),
            True,
            False,
            None,
            "1.0",
            Decimal("1.0"),
            complex(1.0, 0.0),
        ]
        for elem in bad_elements:
            with self.subTest(elem=repr(elem)):
                with self.assertRaises(ValueError):
                    finish_time_s([elem], 0.0, 100)  # type: ignore[list-item]

    def test_full_trace_validated_before_processing(self) -> None:
        # Must validate every element even when size_bytes == 0, download ends
        # early in interval 0, start_s is past the bad element, or at trace end.
        cases = [
            ([5.0, -1.0], 0.0, 0),
            ([5.0, float("nan")], 0.0, 1),
            ([5.0, float("inf")], 0.0, 1),
            ([5.0, True], 0.0, 1),
            ([5.0, False], 0.0, 0),
            ([5.0, "bad"], 0.0, 1),
            ([-1.0, 5.0], 1.0, 100),
            ([float("nan"), 5.0], 2.0, 0),
            ([5.0, 5.0, -0.001], 2.5, 100),
        ]
        for rates, start_s, size_bytes in cases:
            with self.subTest(rates=rates, start_s=start_s, size_bytes=size_bytes):
                with self.assertRaises(ValueError):
                    finish_time_s(rates, start_s, size_bytes)  # type: ignore[arg-type]

    def test_invalid_start_s_raises_value_error(self) -> None:
        rates = [2.0, 4.0]
        bad_starts: list[object] = [
            -1,
            -1e-12,
            2.0 + 1e-9,
            3.0,
            float("nan"),
            float("inf"),
            float("-inf"),
            True,
            False,
            None,
            "0.0",
            Decimal("0.0"),
        ]
        for start_s in bad_starts:
            for size_bytes in (0, 100):
                with self.subTest(start_s=repr(start_s), size_bytes=size_bytes):
                    with self.assertRaises(ValueError):
                        finish_time_s(rates, start_s, size_bytes)  # type: ignore[arg-type]

    def test_invalid_size_bytes_raises_value_error(self) -> None:
        rates = [2.0, 4.0]
        bad_sizes: list[object] = [
            -1,
            -1000,
            0.0,
            1.0,
            1.5,
            float("nan"),
            float("inf"),
            True,
            False,
            None,
            "100",
            Decimal("100"),
        ]
        for size_bytes in bad_sizes:
            with self.subTest(size_bytes=repr(size_bytes)):
                with self.assertRaises(ValueError):
                    finish_time_s(rates, 0.0, size_bytes)  # type: ignore[arg-type]

    # ------------------------------------------------------------------
    # 12. Input immutability
    # ------------------------------------------------------------------

    def test_input_immutability_across_success_and_errors(self) -> None:
        rates = [2.0, 0.0, 4.0, 1.5]
        snapshot = list(rates)

        # Normal download
        finish_time_s(rates, 0.25, 300_000)
        self.assertEqual(rates, snapshot)

        # Zero-byte download
        finish_time_s(rates, 4.0, 0)
        self.assertEqual(rates, snapshot)

        # TraceExhausted
        with self.assertRaises(TraceExhausted):
            finish_time_s(rates, 0.0, 10_000_000)
        self.assertEqual(rates, snapshot)

        # ValueError on start_s / size_bytes
        with self.assertRaises(ValueError):
            finish_time_s(rates, -0.5, 100)
        self.assertEqual(rates, snapshot)

        with self.assertRaises(ValueError):
            finish_time_s(rates, 0.0, -1)
        self.assertEqual(rates, snapshot)

        # ValueError on bad element in list
        bad_rates = [1.0, -2.0, 3.0]
        bad_snapshot = list(bad_rates)
        with self.assertRaises(ValueError):
            finish_time_s(bad_rates, 0.0, 100)
        self.assertEqual(bad_rates, bad_snapshot)

    # ------------------------------------------------------------------
    # 13. Deterministic behavior
    # ------------------------------------------------------------------

    def test_deterministic_behavior(self) -> None:
        rates = (1.3, 0.0, 4.7, 2.2, 8.5, 0.6)
        first = finish_time_s(rates, 0.37, 1_111_111)
        for i in range(20):
            # Interleave other calls and error paths to ensure no shared state.
            _ = finish_time_s([3.0, 1.0], 0.1 * (i % 5), 50_000)
            with self.assertRaises(TraceExhausted):
                finish_time_s([0.5], 0.5, 100_000)
            again = finish_time_s(rates, 0.37, 1_111_111)
            self.assertEqual(again, first)

    # ------------------------------------------------------------------
    # 14. Split-download equivalence
    # ------------------------------------------------------------------

    def test_split_download_equivalence_two_parts(self) -> None:
        rates = [1.2, 0.0, 3.7, 0.8, 0.0, 0.0, 12.5, 2.4, 5.1]
        scenarios = [
            (0.0, 2_000_000, 0),
            (0.0, 2_000_000, 2_000_000),
            (0.0, 2_000_000, 150_000),   # exact boundary before outage at t=1.0
            (0.0, 2_000_000, 150_001),   # 1 byte past outage
            (0.375, 1_750_000, 623_456),
            (1.4, 2_100_000, 999_999),   # starts inside outage
            (2.0, 1_500_000, 562_500),   # splits exactly before two-second outage [4, 6)
        ]
        for start_s, total_bytes, part_a in scenarios:
            part_b = total_bytes - part_a
            with self.subTest(start_s=start_s, total_bytes=total_bytes, part_a=part_a):
                expected_single = _exact_finish_time_s(rates, start_s, total_bytes)
                expected_mid = _exact_finish_time_s(rates, start_s, part_a)
                t_single = finish_time_s(rates, start_s, total_bytes)
                t_mid = finish_time_s(rates, start_s, part_a)
                t_split = finish_time_s(rates, t_mid, part_b)
                self.assertTimeEqual(t_single, expected_single)
                self.assertTimeEqual(t_mid, expected_mid)
                self.assertTimeEqual(t_split, expected_single)
                self.assertTimeEqual(t_split, t_single)

        # Explicit absolute check on exact pre-outage split points (no silent shift).
        self.assertTimeEqual(finish_time_s(rates, 0.0, 150_000), 1.0)
        self.assertTimeEqual(finish_time_s(rates, 2.0, 562_500), 4.0)

    def test_split_download_equivalence_many_chunks_and_micro_splits(self) -> None:
        # Realistic 20-second trace with varying rates and outages.
        rates = [
            2.4, 5.1, 1.3, 0.0, 4.7,
            8.2, 0.6, 3.3, 0.0, 0.0,
            11.5, 6.4, 1.9, 2.8, 7.5,
            0.4, 9.2, 3.1, 4.5, 6.0,
        ]
        chunks = [
            125_000, 312_500, 1, 749_999, 500_000,
            0, 1_234_567, 88_888, 432_109, 250_000,
            17, 654_321, 999_999, 123_456, 333_333,
        ]
        start_s = 0.27
        expected_total = _exact_finish_time_s(rates, start_s, sum(chunks))
        t_single = finish_time_s(rates, start_s, sum(chunks))
        t_chain = start_s
        for chunk in chunks:
            t_chain = finish_time_s(rates, t_chain, chunk)
        self.assertTimeEqual(t_single, expected_total)
        self.assertTimeEqual(t_chain, expected_total)
        self.assertTimeEqual(t_chain, t_single)

        # Micro-split: 100 sequential 1-byte downloads crossing an interval + outage.
        outage_rates = [2.0, 0.0, 4.0]
        # Start 50 bytes before t=1.0 at 2 Mbps (250_000 B/s) -> start_s = 1.0 - 50/250_000 = 0.9998
        micro_start = 0.9998
        t_micro_single = finish_time_s(outage_rates, micro_start, 100)
        t_micro_chain = micro_start
        for _ in range(100):
            t_micro_chain = finish_time_s(outage_rates, t_micro_chain, 1)
        self.assertTimeEqual(t_micro_single, 2.0 + 50.0 / 500_000.0)
        self.assertTimeEqual(t_micro_chain, t_micro_single)

    def test_split_download_exhaustion_equivalence(self) -> None:
        rates = [2.0, 0.0, 2.0]  # total capacity 500_000 B
        with self.assertRaises(TraceExhausted):
            finish_time_s(rates, 0.0, 500_001)

        t_mid = finish_time_s(rates, 0.0, 300_000)
        with self.assertRaises(TraceExhausted):
            finish_time_s(rates, t_mid, 200_001)

    # ------------------------------------------------------------------
    # 15. Long non-dyadic trace accuracy against exact rational oracle
    # ------------------------------------------------------------------

    def test_long_non_dyadic_trace_matches_exact_rational_oracle(self) -> None:
        # 300-second trace with repeating non-dyadic rates and periodic outages.
        rates = [1.0 / 3.0, 0.7, 2.3, 0.0, 5.9, 1.1] * 50
        start_s = 0.3
        total_bytes = 25_000_000

        expected_single = _exact_finish_time_s(rates, start_s, total_bytes)
        actual_single = finish_time_s(rates, start_s, total_bytes)
        self.assertTimeEqual(actual_single, expected_single)

        # Chain 10 segments of 2.5 MB each and verify no cumulative drift > 1e-9 s.
        t_actual = start_s
        for _ in range(10):
            t_actual = finish_time_s(rates, t_actual, 2_500_000)
        self.assertTimeEqual(t_actual, expected_single)

    # ------------------------------------------------------------------
    # 16. Counterexample regression tests & Codex S01 decimal benchmarks
    # ------------------------------------------------------------------

    def test_int_and_float_start_s_produce_consistent_results(self) -> None:
        # Equal numeric start_s values (int vs float) must BOTH match the exact
        # absolute expected time (never pass when both runs are equally wrong).
        ok_cases = [
            ([0.3, 0.3], 1, 1.0, 37_500, 2.0),
            ([1.2, 0.0, 0.0, 0.0, 4.0], 0, 0.0, 150_000, 1.0),
            (
                [0.0] * 1000 + [100.0 - 1e-11, 0.0, 1.0],
                1000,
                1000.0,
                12_500_000,
                1002.0 + 1e-11,
            ),
            (
                [0.0] * 1000 + [1.0, 100.0 - 1e-11, 0.0, 1.0],
                1000,
                1000.0,
                12_625_000,
                1003.0 + 1e-11,
            ),
        ]
        for rates, int_start, float_start, size_bytes, expected_s in ok_cases:
            with self.subTest(start_s=int_start, size_bytes=size_bytes):
                int_val = finish_time_s(rates, int_start, size_bytes)
                float_val = finish_time_s(rates, float_start, size_bytes)
                self.assertTimeEqual(int_val, expected_s)
                self.assertTimeEqual(float_val, expected_s)

        # Exact +1 byte over capacity must raise TraceExhausted for both int and float.
        for start_s in (1, 1.0):
            with self.subTest(exhausted_start_s=repr(start_s)):
                with self.assertRaises(TraceExhausted):
                    finish_time_s([0.3, 0.3], start_s, 37_501)

    def test_split_download_equivalence_decimal_rate_before_outage(self) -> None:
        # Under Codex decimal convention, 0.3 Mbps = exactly 37_500 B/s.
        # Both single and split downloads must hit the absolute timestamp 1.0 s.
        outage_rates = [0.3, 0.0, 1.0]
        t_single = finish_time_s(outage_rates, 0.0, 37_500)
        t_mid = finish_time_s(outage_rates, 0.0, 18_750)
        t_split = finish_time_s(outage_rates, t_mid, 18_750)
        self.assertTimeEqual(t_single, 1.0)
        self.assertTimeEqual(t_mid, 0.5)
        self.assertTimeEqual(t_split, 1.0)

        # Exact trace end on [0.3]: 37_500 B succeeds at 1.0 s; 37_501 B exhausts.
        end_rates = [0.3]
        self.assertTimeEqual(finish_time_s(end_rates, 0.0, 37_500), 1.0)
        mid = finish_time_s(end_rates, 0.0, 18_750)
        self.assertTimeEqual(mid, 0.5)
        self.assertTimeEqual(finish_time_s(end_rates, mid, 18_750), 1.0)

        with self.assertRaises(TraceExhausted):
            finish_time_s(end_rates, 0.0, 37_501)
        with self.assertRaises(TraceExhausted):
            finish_time_s(end_rates, mid, 18_751)

    def test_strictly_later_start_time_does_not_fabricate_capacity_across_outage(
        self,
    ) -> None:
        # start_s is strictly > 1.0, so [start_s, 2.0) holds strictly < 125_000 B.
        # The remaining shortfall must cross the [2, 3) outage and finish at ~3.0 s.
        rates = [1.0, 1.0, 0.0, 1.0]
        start_s = math.nextafter(1.0, math.inf)
        self.assertGreater(start_s, 1.0)
        actual = finish_time_s(rates, start_s, 125_000)
        self.assertTimeEqual(actual, 3.0)

    def test_trace_exhaustion_with_large_int_size_bytes(self) -> None:
        # Very large non-negative Python int size_bytes (including > 4300 digits,
        # which exceeds Python 3.11 int->str limit) must raise TraceExhausted.
        for huge_size in (10**400, 10**5000):
            with self.subTest(digits=len(str(huge_size)) if huge_size == 10**400 else 5001):
                with self.assertRaises(TraceExhausted):
                    finish_time_s([1.0], 0.0, huge_size)

    def test_codex_50_decimal_boundary_cases(self) -> None:
        # Codex S01-CX turn 1 sweep: k = 1..50, rate = k/10 Mbps, size = 12_500*k B.
        # Checks absolute expected times (single, split, -1 B, +1 B, and exact trace end).
        for k in range(1, 51):
            rate = k / 10.0
            exact_bytes = 12_500 * k
            half = exact_bytes // 2
            rates_outage = [rate, 0.0, 0.0, 0.0, 4.0]
            with self.subTest(k=k, rate=rate, exact_bytes=exact_bytes):
                # Single and split at exact boundary before 3 s outage must finish at 1.0 s.
                self.assertTimeEqual(finish_time_s(rates_outage, 0.0, exact_bytes), 1.0)
                self.assertTimeEqual(finish_time_s(rates_outage, 0, exact_bytes), 1.0)
                t_mid = finish_time_s(rates_outage, 0.0, half)
                self.assertTimeEqual(t_mid, half / exact_bytes)
                self.assertTimeEqual(
                    finish_time_s(rates_outage, t_mid, exact_bytes - half),
                    1.0,
                )

                # Boundary -1 B finishes strictly before 1.0 s; +1 B jumps across [1, 4) to 4.000002 s.
                self.assertTimeEqual(
                    finish_time_s(rates_outage, 0.0, exact_bytes - 1),
                    1.0 - 1.0 / exact_bytes,
                )
                self.assertTimeEqual(
                    finish_time_s(rates_outage, 0.0, exact_bytes + 1),
                    4.0 + 1.0 / 500_000.0,
                )

                # Exact trace end on single-sample trace [rate].
                rates_end = [rate]
                self.assertTimeEqual(finish_time_s(rates_end, 0.0, exact_bytes), 1.0)
                t_end_mid = finish_time_s(rates_end, 0.0, half)
                self.assertTimeEqual(
                    finish_time_s(rates_end, t_end_mid, exact_bytes - half),
                    1.0,
                )
                with self.assertRaises(TraceExhausted):
                    finish_time_s(rates_end, 0.0, exact_bytes + 1)

    def test_decimal_1_2_mbps_before_three_second_outage(self) -> None:
        # Codex CX1 explicit case: [1.2, 0, 0, 0, 4], 150_000 B must finish at 1.0 s.
        rates = [1.2, 0, 0, 0, 4]
        self.assertTimeEqual(finish_time_s(rates, 0, 150_000), 1.0)
        self.assertTimeEqual(finish_time_s(rates, 0.0, 150_000), 1.0)

        t_half = finish_time_s(rates, 0.0, 75_000)
        self.assertTimeEqual(t_half, 0.5)
        self.assertTimeEqual(finish_time_s(rates, t_half, 75_000), 1.0)

        t_one = finish_time_s(rates, 0.0, 1)
        self.assertTimeEqual(t_one, 1.0 / 150_000.0)
        self.assertTimeEqual(finish_time_s(rates, t_one, 149_999), 1.0)

        # ±1 byte around boundary
        self.assertTimeEqual(finish_time_s(rates, 0.0, 149_999), 1.0 - 1.0 / 150_000.0)
        self.assertTimeEqual(finish_time_s(rates, 0.0, 150_001), 4.0 + 1.0 / 500_000.0)

        # Exact trace end on [1.2]
        self.assertTimeEqual(finish_time_s([1.2], 0, 150_000), 1.0)
        self.assertTimeEqual(finish_time_s([1.2], 0.0, 150_000), 1.0)
        with self.assertRaises(TraceExhausted):
            finish_time_s([1.2], 0.0, 150_001)

    def test_decimal_0_3_mbps_split_1_plus_37499_before_outage(self) -> None:
        # Codex rounding-convention trap: for 1 B at 0.3 Mbps, float(1/37500) = 2.6666666666666667e-05
        # is < 1/37500 in binary Fraction but > 1/37500 in decimal Fraction(str(x)).
        # Checking rounding direction with binary Fraction instead of decimal causes split
        # 1 + 37_499 to spill across the outage [1, 2) and return 2.0 s instead of 1.0 s.
        rates = [0.3, 0, 4]
        self.assertTimeEqual(finish_time_s(rates, 0.0, 37_500), 1.0)

        t1 = finish_time_s(rates, 0.0, 1)
        self.assertTimeEqual(t1, 1.0 / 37_500.0)
        self.assertTimeEqual(finish_time_s(rates, t1, 37_499), 1.0)
        self.assertTimeEqual(finish_time_s(rates, t1, 37_498), 1.0 - 1.0 / 37_500.0)
        self.assertTimeEqual(finish_time_s(rates, t1, 37_500), 2.0 + 1.0 / 500_000.0)

        t_rev = finish_time_s(rates, 0.0, 37_499)
        self.assertTimeEqual(t_rev, 37_499.0 / 37_500.0)
        self.assertTimeEqual(finish_time_s(rates, t_rev, 1), 1.0)

        # Exact trace end on [0.3]
        t_end_1 = finish_time_s([0.3], 0.0, 1)
        self.assertTimeEqual(finish_time_s([0.3], t_end_1, 37_499), 1.0)
        with self.assertRaises(TraceExhausted):
            finish_time_s([0.3], t_end_1, 37_500)

    def test_decimal_start_0_1_on_1_0_0_3_trace(self) -> None:
        # Codex explicit case: [1, 0, 0, 3], start_s=0.1, 112_500 B.
        # In decimal, remaining time in [0.1, 1.0) is exactly 0.9 s -> 112_500 B -> 1.0 s.
        # In binary float, 0.1 > 1/10 so capacity < 112_500 B and spills to 3.0 s.
        rates = [1, 0, 0, 3]
        self.assertTimeEqual(finish_time_s(rates, 0.1, 112_500), 1.0)
        self.assertTimeEqual(finish_time_s(rates, 0.1, 112_499), 1.0 - 1.0 / 125_000.0)
        self.assertTimeEqual(finish_time_s(rates, 0.1, 112_501), 3.0 + 1.0 / 375_000.0)

        # Split downloads starting from 0.1 s must also land at 1.0 s.
        for first_part in (1, 50_000, 112_499):
            with self.subTest(first_part=first_part):
                t_mid = finish_time_s(rates, 0.1, first_part)
                self.assertTimeEqual(t_mid, 0.1 + first_part / 125_000.0)
                self.assertTimeEqual(
                    finish_time_s(rates, t_mid, 112_500 - first_part),
                    1.0,
                )

        # Exact trace end on [1] from start_s=0.1
        self.assertTimeEqual(finish_time_s([1], 0.1, 112_500), 1.0)
        with self.assertRaises(TraceExhausted):
            finish_time_s([1], 0.1, 112_501)

    def test_rounding_direction_consistency_across_splits_and_scales(self) -> None:
        # Additional counterexamples probing decimal rounding-down across multiple
        # non-terminating split points, shifted intervals, and multi-way chains.
        split_cases = [
            ([0.7, 0.0, 4.0], 0.0, [1, 87_499], 1.0),
            ([0.7, 0.0, 4.0], 0.0, [3, 87_497], 1.0),
            ([0.7, 0.0, 4.0], 0.0, [29_167, 58_333], 1.0),
            ([1.4, 0.0, 0.0, 4.0], 0.0, [1, 174_999], 1.0),
            ([1.4, 0.0, 0.0, 4.0], 0.0, [13, 174_987], 1.0),
            ([0.0, 0.0, 3.0, 0.0, 1.0], 0.0, [125_000, 250_000], 3.0),
            ([0.0, 0.0, 0.3, 0.0, 4.0], 0.0, [1, 37_499], 3.0),
            ([0.0, 0.0, 0.3, 0.0, 4.0], 0.0, [12_500, 25_000], 3.0),
            ([0.0, 0.0, 0.3, 0.0, 4.0], 0.0, [12_501, 24_999], 3.0),
            ([3.0, 0.0, 0.0, 2.0], 0.0, [125_000, 125_000, 125_000], 1.0),
            (
                [3.0, 0.0, 0.0, 2.0],
                0.0,
                [53_571, 53_571, 53_571, 53_571, 53_572, 53_572, 53_572],
                1.0,
            ),
        ]
        for rates, start_s, chunks, expected_s in split_cases:
            with self.subTest(rates=rates, chunks=chunks):
                t = start_s
                for chunk in chunks:
                    t = finish_time_s(rates, t, chunk)
                self.assertTimeEqual(t, expected_s)

        # Adding 1 byte to the last chunk of the 7-way split must jump across [1, 3) outage.
        t_plus = 0.0
        for chunk in [53_571, 53_571, 53_571, 53_571, 53_572, 53_572, 53_573]:
            t_plus = finish_time_s([3.0, 0.0, 0.0, 2.0], t_plus, chunk)
        self.assertTimeEqual(t_plus, 3.0 + 1.0 / 250_000.0)

    def test_exact_large_int_rates_do_not_lose_precision_via_float_or_str(self) -> None:
        # Codex decision #1: ints must stay exact, never converted through float or str.
        # Case A: int > 2**53 loses 1 Mbps (125_000 B) if cast to float, spilling across
        # the [1, 2) outage and finishing at 3.0 s instead of 1.0 s (off by 2.0 s).
        big_int_rate = (1 << 54) + 1
        exact_bytes = big_int_rate * BYTES_PER_MBPS_PER_S
        self.assertTimeEqual(finish_time_s([big_int_rate, 0.0, 1.0], 0, exact_bytes), 1.0)
        self.assertTimeEqual(
            finish_time_s([big_int_rate, 0.0, 1.0], 0, exact_bytes + 1),
            2.0 + 1.0 / 125_000.0,
        )

        # Case B: 5001-digit int rate (exceeds Python 3.11 str(int) 4300-digit limit).
        huge_int_rate = 10**5000
        huge_exact_bytes = huge_int_rate * BYTES_PER_MBPS_PER_S
        self.assertTimeEqual(finish_time_s([huge_int_rate], 0, huge_exact_bytes), 1.0)
        self.assertTimeEqual(
            finish_time_s([huge_int_rate, 1.0], 0, huge_exact_bytes + 125_000),
            2.0,
        )
        with self.assertRaises(TraceExhausted):
            finish_time_s([huge_int_rate], 0, huge_exact_bytes + 1)

    def test_nextafter_and_subnormal_start_times(self) -> None:
        # Distinct floats near integer boundaries must remain distinguishable.
        above_one = math.nextafter(1.0, math.inf)
        below_one = math.nextafter(1.0, -math.inf)
        subnormal = math.nextafter(0.0, math.inf)  # 5e-324

        # start_s = nextafter(1.0, +inf) > len([1.0]) must raise ValueError even for 0 B.
        with self.assertRaises(ValueError):
            finish_time_s([1.0], above_one, 0)

        # start_s = nextafter(1.0, -inf) has ~1.25e-11 B left before t=1.0 -> 1 B crosses outage.
        self.assertTimeEqual(
            finish_time_s([1.0, 0.0, 1.0], below_one, 1),
            2.0 + 1.0 / 125_000.0,
        )
        with self.assertRaises(TraceExhausted):
            finish_time_s([1.0], below_one, 1)

        # start_s = 5e-324 > 0 leaves strictly < 125_000 B in [start_s, 1.0).
        self.assertTimeEqual(finish_time_s([1.0, 0.0, 1.0], subnormal, 125_000), 2.0)
        with self.assertRaises(TraceExhausted):
            finish_time_s([1.0], subnormal, 125_000)

    def test_scientific_notation_and_decimal_start_boundaries(self) -> None:
        # 1e-5 Mbps = 1.25 B/s; from start_s=0.2 (0.8 s remaining) holds exactly 1 B.
        self.assertTimeEqual(finish_time_s([1e-5, 0.0, 1.0], 0.2, 1), 1.0)
        self.assertTimeEqual(
            finish_time_s([1e-5, 0.0, 1.0], 0.2, 2),
            2.0 + 1.0 / 125_000.0,
        )

        # Decimal start_s 0.2 and 0.3 on integer rate before 2 s outage.
        self.assertTimeEqual(finish_time_s([1, 0, 0, 2], 0.2, 100_000), 1.0)
        self.assertTimeEqual(
            finish_time_s([1, 0, 0, 2], 0.2, 100_001),
            3.0 + 1.0 / 250_000.0,
        )
        self.assertTimeEqual(finish_time_s([1, 0, 0, 2], 0.3, 87_500), 1.0)
        self.assertTimeEqual(
            finish_time_s([1, 0, 0, 2], 0.3, 87_501),
            3.0 + 1.0 / 250_000.0,
        )


class TestTraceClockExactContract(unittest.TestCase):
    """Exact Fraction-based tests for finish_time_exact_s (S01 CX5)."""

    def assertExactFraction(
        self,
        actual: object,
        expected: Fraction,
        msg: str | None = None,
    ) -> None:
        self.assertIsInstance(actual, Fraction, msg=msg)
        self.assertEqual(actual, expected, msg=msg)

    # ------------------------------------------------------------------
    # 1. Six mandatory CX5 cases from CODEX.md (exact Fraction equality)
    # ------------------------------------------------------------------

    def test_codex_cx5_case1_0_1_plus_0_7_before_outage(self) -> None:
        rates = [0.1 + 0.7, 4, 0, 0, 4]
        expected_mid = Fraction(1) + Fraction(1, 40_000_000_000_000_000)
        expected_end = Fraction(4) + Fraction(1, 40_000_000_000_000_000)

        t_single = finish_time_exact_s(rates, 0, 600_000)
        t_mid = finish_time_exact_s(rates, 0, 100_000)
        t_split = finish_time_exact_s(rates, t_mid, 500_000)

        self.assertEqual(float(t_mid), 1.0)
        self.assertGreater(t_mid, Fraction(1))
        self.assertExactFraction(t_mid, expected_mid)
        self.assertExactFraction(t_single, expected_end)
        self.assertExactFraction(t_split, expected_end)

    def test_codex_cx5_case2_0_1_plus_0_7_exact_exhaustion(self) -> None:
        rates = [0.1 + 0.7, 4]
        expected_mid = Fraction(1) + Fraction(1, 40_000_000_000_000_000)

        with self.assertRaises(TraceExhausted):
            finish_time_exact_s(rates, 0, 600_000)

        t_mid = finish_time_exact_s(rates, 0, 100_000)
        self.assertExactFraction(t_mid, expected_mid)
        with self.assertRaises(TraceExhausted):
            finish_time_exact_s(rates, t_mid, 500_000)

    def test_codex_cx5_case3_0_1_plus_0_2_start_before_outage(self) -> None:
        rates = [1, 0, 0, 3]
        start_s = 0.1 + 0.2
        expected_mid = Fraction(7, 10) + Fraction(4, 10**17)
        expected_end = Fraction(3) + Fraction(1, 75_000_000_000_000_000)

        t_single = finish_time_exact_s(rates, start_s, 87_500)
        t_mid = finish_time_exact_s(rates, start_s, 50_000)
        t_split = finish_time_exact_s(rates, t_mid, 37_500)

        self.assertExactFraction(t_mid, expected_mid)
        self.assertExactFraction(t_single, expected_end)
        self.assertExactFraction(t_split, expected_end)

    def test_codex_cx5_case4_0_1_plus_0_2_start_exact_exhaustion(self) -> None:
        rates = [1]
        start_s = 0.1 + 0.2
        expected_mid = Fraction(7, 10) + Fraction(4, 10**17)

        with self.assertRaises(TraceExhausted):
            finish_time_exact_s(rates, start_s, 87_500)

        t_mid = finish_time_exact_s(rates, start_s, 50_000)
        self.assertExactFraction(t_mid, expected_mid)
        with self.assertRaises(TraceExhausted):
            finish_time_exact_s(rates, t_mid, 37_500)

    def test_codex_cx5_case5_thirds_rates_before_outage(self) -> None:
        rates = [1 / 3, 2, 2 / 3, 0, 0, 4]
        expected_mid = Fraction(1) + Fraction(4666666666666667, 20_000_000_000_000_000)
        expected_end = Fraction(5) + Fraction(1, 40_000_000_000_000_000)

        t_single = finish_time_exact_s(rates, 0, 375_000)
        t_mid = finish_time_exact_s(rates, 0, 100_000)
        t_split = finish_time_exact_s(rates, t_mid, 275_000)

        self.assertExactFraction(t_mid, expected_mid)
        self.assertExactFraction(t_single, expected_end)
        self.assertExactFraction(t_split, expected_end)

    def test_codex_cx5_case6_exact_0_8_contrasts_with_0_1_plus_0_7(self) -> None:
        exact_rates = [0.8, 4, 0, 0, 4]
        summed_rates = [0.1 + 0.7, 4, 0, 0, 4]

        t_single = finish_time_exact_s(exact_rates, 0, 600_000)
        t_mid = finish_time_exact_s(exact_rates, 0, 100_000)
        t_split = finish_time_exact_s(exact_rates, t_mid, 500_000)

        self.assertExactFraction(t_mid, Fraction(1))
        self.assertExactFraction(t_single, Fraction(2))
        self.assertExactFraction(t_split, Fraction(2))

        t_summed = finish_time_exact_s(summed_rates, 0, 600_000)
        self.assertExactFraction(
            t_summed,
            Fraction(4) + Fraction(1, 40_000_000_000_000_000),
        )
        self.assertGreater(t_summed - t_single, Fraction(2))

        # Exact trace end on [0.8, 4] succeeds at Fraction(2); +1 byte exhausts.
        self.assertExactFraction(finish_time_exact_s([0.8, 4], 0, 600_000), Fraction(2))
        with self.assertRaises(TraceExhausted):
            finish_time_exact_s([0.8, 4], 0, 600_001)

    # ------------------------------------------------------------------
    # 2. Zero-byte intermediate downloads & multi-segment exact chains
    # ------------------------------------------------------------------

    def test_exact_zero_byte_intermediate_preserves_fraction(self) -> None:
        tiny_past_one = Fraction(1) + Fraction(1, 40_000_000_000_000_000)
        zero_cases = [
            ([1.0, 2.0], 0, Fraction(0)),
            ([1.0, 2.0], 0.1, Fraction(1, 10)),
            ([1.0, 2.0], Fraction(1, 3), Fraction(1, 3)),
            ([1.0, 2.0], tiny_past_one, tiny_past_one),
            ([0.0, 2.0], Fraction(1, 7), Fraction(1, 7)),
            ([0.0, 2.0], Fraction(2), Fraction(2)),
        ]
        for rates, start_s, expected in zero_cases:
            with self.subTest(rates=rates, start_s=start_s):
                self.assertExactFraction(finish_time_exact_s(rates, start_s, 0), expected)

        # Interleaving 0-byte downloads between CX5 segments must not alter exact result.
        rates = [0.1 + 0.7, 4, 0, 0, 4]
        expected_mid = Fraction(1) + Fraction(1, 40_000_000_000_000_000)
        expected_end = Fraction(4) + Fraction(1, 40_000_000_000_000_000)

        t = finish_time_exact_s(rates, 0, 0)
        self.assertExactFraction(t, Fraction(0))
        t = finish_time_exact_s(rates, t, 100_000)
        self.assertExactFraction(t, expected_mid)
        t = finish_time_exact_s(rates, t, 0)
        self.assertExactFraction(t, expected_mid)
        t = finish_time_exact_s(rates, t, 500_000)
        self.assertExactFraction(t, expected_end)
        t = finish_time_exact_s(rates, t, 0)
        self.assertExactFraction(t, expected_end)

    def test_exact_multiple_sequential_and_multi_chunk_splits(self) -> None:
        # Multi-segment chain across two 0.1+0.7 intervals and a 2 s outage, with 0-byte steps.
        rates = [0.1 + 0.7, 0.1 + 0.7, 4, 0, 0, 4]
        expected_end = Fraction(5) + Fraction(1, 20_000_000_000_000_000)

        self.assertExactFraction(finish_time_exact_s(rates, 0, 700_000), expected_end)
        t: int | Fraction = 0
        for chunk in (50_000, 0, 150_000, 0, 250_000, 0, 250_000):
            t = finish_time_exact_s(rates, t, chunk)
            self.assertIsInstance(t, Fraction)
        self.assertExactFraction(t, expected_end)

        # Seven-step exact chain starting from Fraction(1, 3) landing on exact Fraction(2).
        rates_thirds = [3.0, 3.0, 0.0, 0.0, 3.0]
        t_chain: Fraction = Fraction(1, 3)
        for chunk in (1, 100_000, 0, 200_000, 124_999, 199_999, 1):
            t_chain = finish_time_exact_s(rates_thirds, t_chain, chunk)
        self.assertExactFraction(t_chain, Fraction(2))
        self.assertExactFraction(
            finish_time_exact_s(rates_thirds, Fraction(1, 3), 625_000),
            Fraction(2),
        )
        self.assertExactFraction(
            finish_time_exact_s(rates_thirds, Fraction(1, 3), 625_001),
            Fraction(4) + Fraction(1, 375_000),
        )

    # ------------------------------------------------------------------
    # 3. Independent new counterexample: sub-ULP Fraction start_s
    # ------------------------------------------------------------------

    def test_exact_sub_ulp_fraction_start_counterexample(self) -> None:
        # s_exact and s_shifted are indistinguishable as float64 (diff = 1e-30 s),
        # so any accidental float conversion inside finish_time_exact_s causes a
        # 2-second error across the [2, 4) outage or misses TraceExhausted.
        s_exact = Fraction(1, 3)
        s_shifted = Fraction(1, 3) + Fraction(1, 10**30)
        self.assertEqual(float(s_exact), float(s_shifted))

        outage_rates = [3.0, 3.0, 0.0, 0.0, 3.0]
        self.assertExactFraction(
            finish_time_exact_s(outage_rates, s_exact, 625_000),
            Fraction(2),
        )
        self.assertExactFraction(
            finish_time_exact_s(outage_rates, s_shifted, 625_000),
            Fraction(4) + Fraction(1, 10**30),
        )

        # On 2-second trace [3.0, 3.0], s_exact finishes at Fraction(2) while s_shifted exhausts.
        short_rates = [3.0, 3.0]
        self.assertExactFraction(
            finish_time_exact_s(short_rates, s_exact, 625_000),
            Fraction(2),
        )
        with self.assertRaises(TraceExhausted):
            finish_time_exact_s(short_rates, s_shifted, 625_000)

        # Sub-ULP below trace end: float(2 - 1e-400) == 2.0, still valid in [0, 2].
        just_below_end = Fraction(2) - Fraction(1, 10**400)
        self.assertEqual(float(just_below_end), 2.0)
        self.assertExactFraction(
            finish_time_exact_s([1.0, 1.0], just_below_end, 0),
            just_below_end,
        )
        with self.assertRaises(TraceExhausted):
            finish_time_exact_s([1.0, 1.0], just_below_end, 1)

    # ------------------------------------------------------------------
    # 4. Validation rules for finish_time_exact_s & float API compatibility
    # ------------------------------------------------------------------

    def test_exact_validation_and_float_api_still_rejects_fraction(self) -> None:
        rates = [1.0, 2.0]

        # Out-of-range Fraction start_s (including sub-ULP overflows/underflows
        # where float(x) would equal 2.0 or -0.0) must raise ValueError even for 0 B.
        bad_fraction_starts = [
            Fraction(-1, 1000),
            -Fraction(1, 10**400),
            Fraction(21, 10),
            Fraction(2) + Fraction(1, 10**30),
            Fraction(2) + Fraction(1, 10**400),
        ]
        for start_s in bad_fraction_starts:
            for size_bytes in (0, 100):
                with self.subTest(start_s=start_s, size_bytes=size_bytes):
                    with self.assertRaises(ValueError):
                        finish_time_exact_s(rates, start_s, size_bytes)

        # Fraction is accepted ONLY for start_s, NOT in rates_mbps or size_bytes.
        with self.assertRaises(ValueError):
            finish_time_exact_s([Fraction(1, 2)], 0, 100)  # type: ignore[list-item]
        with self.assertRaises(ValueError):
            finish_time_exact_s(rates, 0, Fraction(100, 1))  # type: ignore[arg-type]

        # Full trace is validated before processing even with Fraction start_s and 0 B.
        with self.assertRaises(ValueError):
            finish_time_exact_s([1.0, -1.0], Fraction(1, 2), 0)
        with self.assertRaises(ValueError):
            finish_time_exact_s([1.0, float("nan")], Fraction(1, 2), 1)

        # Other invalid types still raise ValueError.
        for bad_start in (True, False, None, "0.5", Decimal("0.5"), float("nan"), float("inf")):
            with self.subTest(bad_start=repr(bad_start)):
                with self.assertRaises(ValueError):
                    finish_time_exact_s(rates, bad_start, 0)  # type: ignore[arg-type]
        for bad_size in (-1, 0.0, 1.0, True, False, None):
            with self.subTest(bad_size=repr(bad_size)):
                with self.assertRaises(ValueError):
                    finish_time_exact_s(rates, Fraction(0), bad_size)  # type: ignore[arg-type]

        # Original float API finish_time_s must continue rejecting Fraction start_s.
        for size_bytes in (0, 100):
            with self.subTest(float_api_size=size_bytes):
                with self.assertRaises(ValueError):
                    finish_time_s(rates, Fraction(1, 2), size_bytes)  # type: ignore[arg-type]

        # Input immutability and huge int exhaustion on finish_time_exact_s.
        mutable_rates = [0.8, 4.0]
        snapshot = list(mutable_rates)
        self.assertExactFraction(
            finish_time_exact_s(mutable_rates, Fraction(0), 600_000),
            Fraction(2),
        )
        self.assertEqual(mutable_rates, snapshot)
        with self.assertRaises(TraceExhausted):
            finish_time_exact_s([1.0], Fraction(0), 10**5000)


if __name__ == "__main__":
    unittest.main()
