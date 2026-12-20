"""Independent unittest suite for ml.environments.playback (S02).

Designed strictly from the S02 contract in docs/sessions/S02.md before
inspecting any product implementation or Codex fixtures. Uses only the
Python 3.11 standard library and exact Fraction comparisons throughout.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields, is_dataclass
from decimal import Decimal
from fractions import Fraction
import inspect
import unittest

from ml.environments.playback import PlaybackResult, PlaybackStep, simulate_playback
from ml.environments.trace_clock import TraceExhausted


def _to_exact_fraction(value: int | float | Fraction) -> Fraction:
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return Fraction(value)
    return Fraction(str(value))


class TestPlaybackContract(unittest.TestCase):
    """Contract-driven independent tests for simulate_playback (S02)."""

    def assertExactFraction(
        self,
        actual: object,
        expected: Fraction,
        msg: str | None = None,
    ) -> None:
        self.assertIsInstance(actual, Fraction, msg=msg)
        self.assertEqual(actual, expected, msg=msg)

    def assertPlaybackInvariants(
        self,
        result: PlaybackResult,
        segments: list[tuple[int, int | float | Fraction]]
        | tuple[tuple[int, int | float | Fraction], ...],
        *,
        start_s: int | float | Fraction = 0,
        capacity_s: int | float | Fraction = 30,
    ) -> None:
        """Verify all S02 dataclass types, step transitions, and time invariants."""
        start = _to_exact_fraction(start_s)
        cap = _to_exact_fraction(capacity_s)
        durations = [_to_exact_fraction(dur) for _, dur in segments]

        self.assertIsInstance(result, PlaybackResult)
        self.assertIsInstance(result.steps, tuple)
        self.assertEqual(len(result.steps), len(segments))

        self.assertIsInstance(result.startup_s, Fraction)
        self.assertIsInstance(result.rebuffer_s, Fraction)
        self.assertIsInstance(result.wait_s, Fraction)
        self.assertIsInstance(result.end_s, Fraction)
        self.assertIsInstance(result.stall_count, int)
        self.assertNotIsInstance(result.stall_count, bool)

        cumulative_duration = Fraction(0)
        cumulative_stall = Fraction(0)
        cumulative_wait = Fraction(0)
        stall_events = 0

        for idx, (step, dur) in enumerate(zip(result.steps, durations, strict=True)):
            self.assertIsInstance(step, PlaybackStep)
            for fname in ("wait_s", "request_s", "finish_s", "buffer_s", "stall_s"):
                self.assertIsInstance(
                    getattr(step, fname),
                    Fraction,
                    msg=f"step {idx}.{fname} must be Fraction",
                )

            self.assertGreaterEqual(step.wait_s, Fraction(0))
            self.assertGreaterEqual(step.stall_s, Fraction(0))
            self.assertLessEqual(step.request_s, step.finish_s)
            self.assertGreaterEqual(step.buffer_s, Fraction(0))
            self.assertLessEqual(step.buffer_s, cap)

            if idx == 0:
                self.assertEqual(step.wait_s, Fraction(0))
                self.assertEqual(step.request_s, start)
                self.assertEqual(step.stall_s, Fraction(0))
                self.assertEqual(result.startup_s, step.finish_s - step.request_s)
            else:
                self.assertEqual(
                    step.request_s,
                    result.steps[idx - 1].finish_s + step.wait_s,
                )

            cumulative_duration += dur
            cumulative_stall += step.stall_s
            cumulative_wait += step.wait_s
            if step.stall_s > 0:
                stall_events += 1

            # Step-level time conservation (no double-counting of wait_s).
            self.assertEqual(
                step.finish_s - start,
                result.startup_s + cumulative_duration + cumulative_stall - step.buffer_s,
                msg=f"step {idx} time conservation violated",
            )

        self.assertEqual(result.rebuffer_s, cumulative_stall)
        self.assertEqual(result.wait_s, cumulative_wait)
        self.assertEqual(result.stall_count, stall_events)
        self.assertEqual(
            result.end_s,
            result.steps[-1].finish_s + result.steps[-1].buffer_s,
        )
        # Global playback time conservation:
        # end_s - start_s == startup_s + sum(duration_s) + rebuffer_s
        self.assertEqual(
            result.end_s - start,
            result.startup_s + cumulative_duration + result.rebuffer_s,
        )

    # ------------------------------------------------------------------
    # 1. Dataclass schema, frozen immutability, defaults & keyword-only API
    # ------------------------------------------------------------------

    def test_dataclasses_frozen_field_order_and_signature(self) -> None:
        self.assertTrue(is_dataclass(PlaybackStep))
        self.assertTrue(is_dataclass(PlaybackResult))

        self.assertEqual(
            tuple(f.name for f in fields(PlaybackStep)),
            ("wait_s", "request_s", "finish_s", "buffer_s", "stall_s"),
        )
        self.assertEqual(
            tuple(f.name for f in fields(PlaybackResult)),
            ("steps", "startup_s", "rebuffer_s", "stall_count", "wait_s", "end_s"),
        )

        # Keyword-only signature and defaults: start_s=0, capacity_s=30.
        sig = inspect.signature(simulate_playback)
        params = list(sig.parameters.values())
        self.assertEqual(
            [p.name for p in params],
            ["rates_mbps", "segments", "start_s", "capacity_s"],
        )
        self.assertEqual(params[2].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertEqual(params[3].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertEqual(params[2].default, 0)
        self.assertEqual(params[3].default, 30)

        with self.assertRaises(TypeError):
            simulate_playback([1.0], [(125_000, 2)], 0, 30)  # type: ignore[misc]

        result = simulate_playback([1.0], [(125_000, 2)])
        self.assertPlaybackInvariants(result, [(125_000, 2)], start_s=0, capacity_s=30)

        with self.assertRaises(FrozenInstanceError):
            result.startup_s = Fraction(99)  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            result.steps[0].buffer_s = Fraction(99)  # type: ignore[misc]

    # ------------------------------------------------------------------
    # 2. Startup delay separated from rebuffer & stall count
    # ------------------------------------------------------------------

    def test_startup_delay_not_counted_as_rebuffer_or_stall(self) -> None:
        # First segment waits through a 3-second outage then takes 1 s to download -> startup=4 s.
        # Second segment downloads in 0.5 s while buffer is 3 s -> zero rebuffer, zero stalls.
        rates = [0, 0, 0, 1, 2, 2]
        segments = [(125_000, 3), (125_000, 3)]
        res = simulate_playback(rates, segments, start_s=0, capacity_s=10)
        self.assertPlaybackInvariants(res, segments, start_s=0, capacity_s=10)

        self.assertExactFraction(res.startup_s, Fraction(4))
        self.assertExactFraction(res.rebuffer_s, Fraction(0))
        self.assertEqual(res.stall_count, 0)
        self.assertExactFraction(res.wait_s, Fraction(0))
        self.assertExactFraction(res.end_s, Fraction(10))

        self.assertEqual(
            res.steps,
            (
                PlaybackStep(
                    wait_s=Fraction(0),
                    request_s=Fraction(0),
                    finish_s=Fraction(4),
                    buffer_s=Fraction(3),
                    stall_s=Fraction(0),
                ),
                PlaybackStep(
                    wait_s=Fraction(0),
                    request_s=Fraction(4),
                    finish_s=Fraction(9, 2),
                    buffer_s=Fraction(11, 2),
                    stall_s=Fraction(0),
                ),
            ),
        )

    def test_startup_delay_plus_real_rebuffer_and_multiple_stalls(self) -> None:
        # Step 1: [0, 2) outage + [2, 3) at 1 Mbps -> startup = 3 s, stall = 0, B = 2.
        # Step 2: [3, 6) outage + [6, 7) at 1 Mbps -> d = 4 s > b = 2 -> stall = 2 s, B = 2.
        # Step 3: [7, 8) at 1 Mbps -> d = 1 s <= b = 2 -> stall = 0, B = 3.
        # Step 4: [8, 12) outage + [12, 13) at 1 Mbps -> d = 5 s > b = 3 -> stall = 2 s, B = 2.
        rates = [0, 0, 1, 0, 0, 0, 1, 1, 0, 0, 0, 0, 1]
        segments = [(125_000, 2), (125_000, 2), (125_000, 2), (125_000, 2)]
        res = simulate_playback(rates, segments, start_s=0, capacity_s=10)
        self.assertPlaybackInvariants(res, segments, start_s=0, capacity_s=10)

        self.assertExactFraction(res.startup_s, Fraction(3))
        self.assertExactFraction(res.rebuffer_s, Fraction(4))
        self.assertEqual(res.stall_count, 2)
        self.assertExactFraction(res.wait_s, Fraction(0))
        self.assertExactFraction(res.end_s, Fraction(15))
        self.assertEqual(
            [s.stall_s for s in res.steps],
            [Fraction(0), Fraction(2), Fraction(0), Fraction(2)],
        )

    # ------------------------------------------------------------------
    # 3. Exact buffer depletion (d == b -> NOT a stall; +1 byte -> stall)
    # ------------------------------------------------------------------

    def test_exact_buffer_depletion_is_not_a_stall_but_one_extra_byte_is(self) -> None:
        # Step 1: 250_000 B at 2 Mbps -> fin = 1, B = 3.
        # Step 2: 375_000 B over [1, 4) at 1 Mbps -> d = 3 == b = 3 -> stall = 0, stall_count = 0.
        rates = [2, 1, 1, 1, 1]
        segs_exact = [(250_000, 3), (375_000, 2)]
        res_exact = simulate_playback(rates, segs_exact, start_s=0, capacity_s=10)
        self.assertPlaybackInvariants(res_exact, segs_exact, start_s=0, capacity_s=10)

        self.assertExactFraction(res_exact.startup_s, Fraction(1))
        self.assertExactFraction(res_exact.rebuffer_s, Fraction(0))
        self.assertEqual(res_exact.stall_count, 0)
        self.assertExactFraction(res_exact.steps[1].finish_s, Fraction(4))
        self.assertExactFraction(res_exact.steps[1].buffer_s, Fraction(2))
        self.assertExactFraction(res_exact.steps[1].stall_s, Fraction(0))
        self.assertExactFraction(res_exact.end_s, Fraction(6))

        # Adding 1 byte makes d = 3 + 1/125_000 > b = 3 -> exact 1/125_000 s stall.
        segs_plus1 = [(250_000, 3), (375_001, 2)]
        res_plus1 = simulate_playback(rates, segs_plus1, start_s=0, capacity_s=10)
        self.assertPlaybackInvariants(res_plus1, segs_plus1, start_s=0, capacity_s=10)

        self.assertExactFraction(res_plus1.rebuffer_s, Fraction(1, 125_000))
        self.assertEqual(res_plus1.stall_count, 1)
        self.assertExactFraction(res_plus1.steps[1].stall_s, Fraction(1, 125_000))
        self.assertExactFraction(res_plus1.steps[1].buffer_s, Fraction(2))
        self.assertExactFraction(res_plus1.end_s, Fraction(6) + Fraction(1, 125_000))

    def test_exact_buffer_depletion_after_intentional_wait(self) -> None:
        # Step 1: 250_000 B at 4 Mbps -> fin = 1/2, B = 4.
        # Step 2 (D=3, C=5): w = 4 + 3 - 5 = 2, b = 2, req = 5/2.
        # [5/2, 3) outage, [3, 9/2) at 2 Mbps (250_000 B/s) delivers 375_000 B -> fin = 9/2.
        # d = 9/2 - 5/2 = 2 == b -> exact depletion, NO stall!
        rates = [4, 0, 0, 2, 2]
        segments = [(250_000, 4), (375_000, 3)]
        res = simulate_playback(rates, segments, start_s=0, capacity_s=5)
        self.assertPlaybackInvariants(res, segments, start_s=0, capacity_s=5)

        self.assertExactFraction(res.wait_s, Fraction(2))
        self.assertExactFraction(res.rebuffer_s, Fraction(0))
        self.assertEqual(res.stall_count, 0)
        self.assertExactFraction(res.steps[1].request_s, Fraction(5, 2))
        self.assertExactFraction(res.steps[1].finish_s, Fraction(9, 2))
        self.assertExactFraction(res.steps[1].buffer_s, Fraction(3))
        self.assertExactFraction(res.end_s, Fraction(15, 2))

    # ------------------------------------------------------------------
    # 4. Intentional waiting, no double-counting, capacity & overflow protection
    # ------------------------------------------------------------------

    def test_intentional_waiting_not_double_counted_in_end_s(self) -> None:
        # Catches bugs that add wait_s to end_s (end_s - start_s must equal startup + sum(D) + rebuffer).
        rates = [2] * 8
        segments = [(125_000, 4), (125_000, 4), (125_000, 4)]
        res = simulate_playback(rates, segments, start_s=0, capacity_s=6)
        self.assertPlaybackInvariants(res, segments, start_s=0, capacity_s=6)

        self.assertExactFraction(res.startup_s, Fraction(1, 2))
        self.assertExactFraction(res.wait_s, Fraction(11, 2))
        self.assertExactFraction(res.rebuffer_s, Fraction(0))
        self.assertEqual(res.stall_count, 0)
        # 0.5 + 12 + 0 = 12.5 s (NOT 12.5 + 5.5 = 18 s!).
        self.assertExactFraction(res.end_s, Fraction(25, 2))
        self.assertEqual(
            res.steps,
            (
                PlaybackStep(Fraction(0), Fraction(0), Fraction(1, 2), Fraction(4), Fraction(0)),
                PlaybackStep(Fraction(2), Fraction(5, 2), Fraction(3), Fraction(11, 2), Fraction(0)),
                PlaybackStep(Fraction(7, 2), Fraction(13, 2), Fraction(7), Fraction(11, 2), Fraction(0)),
            ),
        )

    def test_buffer_capacity_exact_equality_prevents_video_loss(self) -> None:
        # D == C == 4: step 2 must wait full 4 s (draining B=4 to b=0 during outage [1, 5))
        # rather than overflowing or clamping buffer and losing video.
        rates = [4, 0, 0, 0, 0, 4]
        segments = [(500_000, 4), (500_000, 4)]
        res = simulate_playback(rates, segments, start_s=0, capacity_s=4)
        self.assertPlaybackInvariants(res, segments, start_s=0, capacity_s=4)

        self.assertExactFraction(res.startup_s, Fraction(1))
        self.assertExactFraction(res.wait_s, Fraction(4))
        self.assertExactFraction(res.rebuffer_s, Fraction(1))
        self.assertEqual(res.stall_count, 1)
        self.assertExactFraction(res.steps[1].request_s, Fraction(5))
        self.assertExactFraction(res.steps[1].finish_s, Fraction(6))
        self.assertExactFraction(res.steps[1].buffer_s, Fraction(4))
        self.assertExactFraction(res.end_s, Fraction(10))

    def test_contract_worked_example_and_outage_during_wait(self) -> None:
        # Worked example from S02.md: waiting skips outages while network clock advances.
        rates = [1, 0, 0, 0, 2, 0, 0, 2]
        segments = [(125_000, 4), (250_000, 4), (250_000, 3)]
        res = simulate_playback(rates, segments, start_s=0, capacity_s=5)
        self.assertPlaybackInvariants(res, segments, start_s=0, capacity_s=5)

        self.assertEqual(
            res.steps,
            (
                PlaybackStep(Fraction(0), Fraction(0), Fraction(1), Fraction(4), Fraction(0)),
                PlaybackStep(Fraction(3), Fraction(4), Fraction(5), Fraction(4), Fraction(0)),
                PlaybackStep(Fraction(2), Fraction(7), Fraction(8), Fraction(4), Fraction(0)),
            ),
        )
        self.assertExactFraction(res.startup_s, Fraction(1))
        self.assertExactFraction(res.wait_s, Fraction(5))
        self.assertExactFraction(res.rebuffer_s, Fraction(0))
        self.assertEqual(res.stall_count, 0)
        self.assertExactFraction(res.end_s, Fraction(12))

    def test_network_clock_advancement_pushes_request_into_outage(self) -> None:
        # Opposite direction of outage-during-wait: waiting 2 s advances clock from t=1
        # directly into the [3, 5) outage (a frozen-clock bug would see 4 Mbps at t=1).
        rates = [4, 4, 4, 0, 0, 4]
        segments = [(500_000, 3), (500_000, 3)]
        res = simulate_playback(rates, segments, start_s=0, capacity_s=4)
        self.assertPlaybackInvariants(res, segments, start_s=0, capacity_s=4)

        self.assertExactFraction(res.startup_s, Fraction(1))
        self.assertExactFraction(res.wait_s, Fraction(2))
        self.assertExactFraction(res.steps[1].request_s, Fraction(3))
        self.assertExactFraction(res.steps[1].finish_s, Fraction(6))
        self.assertExactFraction(res.steps[1].stall_s, Fraction(2))
        self.assertExactFraction(res.rebuffer_s, Fraction(2))
        self.assertEqual(res.stall_count, 1)
        self.assertExactFraction(res.steps[1].buffer_s, Fraction(3))
        self.assertExactFraction(res.end_s, Fraction(9))

    # ------------------------------------------------------------------
    # 5. Variable segment durations & non-zero start_s
    # ------------------------------------------------------------------

    def test_variable_segment_durations_int_float_and_fraction(self) -> None:
        # Mix int, decimal float (1.5, 0.3), and exact Fraction (7/3) durations with fractional start_s.
        # Trace: [2, 4, 0, 2, 2, 2, 2] -> [250k, 500k, 0, 250k, 250k, 250k, 250k] B/s.
        # start_s = 0.2 (1/5), capacity_s = 4.5 (9/2).
        # Step 1: (200_000, 1.5) -> [0.2, 1.0) holds 0.8*250k = 200k -> fin = 1, d = 4/5, B = 3/2.
        # Step 2: (250_000, Fraction(7, 3)) -> B+D = 3/2+7/3 = 23/6 <= 9/2 (27/6) -> w = 0, b = 3/2.
        #         [1, 3/2) at 500k gives 250k -> fin = 3/2, d = 1/2 <= 3/2 -> stall = 0, B = 1 + 7/3 = 10/3.
        # Step 3: (250_000, 2) -> B+D-C = 10/3 + 2 - 9/2 = 5/6 -> w = 5/6, b = 10/3 - 5/6 = 5/2.
        #         req = 3/2 + 5/6 = 7/3 (inside [2, 3) outage!).
        #         [7/3, 3) outage, [3, 4) at 250k gives 250k -> fin = 4, d = 4 - 7/3 = 5/3 <= 5/2.
        #         stall = 0, B = 5/2 - 5/3 + 2 = 17/6.
        # Step 4: (125_000, 0.3) -> B+D = 17/6 + 3/10 = 47/15 <= 9/2 -> w = 0, b = 17/6.
        #         [4, 9/2) at 250k gives 125k -> fin = 9/2, d = 1/2 <= 17/6, B = 7/3 + 3/10 = 79/30.
        rates = [2, 4, 0, 2, 2, 2, 2]
        segments = [
            (200_000, 1.5),
            (250_000, Fraction(7, 3)),
            (250_000, 2),
            (125_000, 0.3),
        ]
        res = simulate_playback(rates, segments, start_s=0.2, capacity_s=4.5)
        self.assertPlaybackInvariants(res, segments, start_s=0.2, capacity_s=4.5)

        self.assertExactFraction(res.startup_s, Fraction(4, 5))
        self.assertExactFraction(res.wait_s, Fraction(5, 6))
        self.assertExactFraction(res.rebuffer_s, Fraction(0))
        self.assertEqual(res.stall_count, 0)
        self.assertExactFraction(res.steps[0].finish_s, Fraction(1))
        self.assertExactFraction(res.steps[1].finish_s, Fraction(3, 2))
        self.assertExactFraction(res.steps[2].request_s, Fraction(7, 3))
        self.assertExactFraction(res.steps[2].finish_s, Fraction(4))
        self.assertExactFraction(res.steps[3].finish_s, Fraction(9, 2))
        self.assertExactFraction(res.steps[3].buffer_s, Fraction(79, 30))
        self.assertExactFraction(res.end_s, Fraction(9, 2) + Fraction(79, 30))

    # ------------------------------------------------------------------
    # 6. Zero-byte segments & final buffer draining beyond trace end
    # ------------------------------------------------------------------

    def test_zero_byte_segments_initial_middle_outage_and_trace_end(self) -> None:
        # Segment 0: 0 B inside outage [0, 1) -> startup_s = 0, fin = 0, B = 2.
        # Segment 1: 0 B inside outage -> w = 0, fin = 0, B = 4.
        # Segment 2: 250_000 B (D=3, C=5) -> w = 4 + 3 - 5 = 2, b = 2, req = 2 (at 2 Mbps).
        #            fin = 3 (exact trace end), d = 1 <= 2, stall = 0, B = 1 + 3 = 4.
        # Segment 3: 0 B (D=1, C=5) -> w = 0, req = 3 (exact trace end!), fin = 3, B = 5.
        # Drains 5 s past trace end -> end_s = 8!
        rates = [0, 0, 2]
        segments = [(0, 2), (0, 2), (250_000, 3), (0, 1)]
        res = simulate_playback(rates, segments, start_s=0, capacity_s=5)
        self.assertPlaybackInvariants(res, segments, start_s=0, capacity_s=5)

        self.assertExactFraction(res.startup_s, Fraction(0))
        self.assertExactFraction(res.wait_s, Fraction(2))
        self.assertExactFraction(res.rebuffer_s, Fraction(0))
        self.assertEqual(res.stall_count, 0)
        self.assertExactFraction(res.steps[3].request_s, Fraction(3))
        self.assertExactFraction(res.steps[3].finish_s, Fraction(3))
        self.assertExactFraction(res.steps[3].buffer_s, Fraction(5))
        self.assertExactFraction(res.end_s, Fraction(8))

    def test_zero_byte_download_at_exact_trace_end_with_full_capacity_wait(self) -> None:
        # Step 1 finishes at t=1 with B=4; Step 2 (0 B, D=4, C=4) waits 4 s -> req=5 == len(rates).
        # Zero-byte at exact trace end is valid and drains 4 s past trace end -> end_s = 9.
        rates = [4, 0, 0, 0, 0]
        segments = [(500_000, 4), (0, 4)]
        res = simulate_playback(rates, segments, start_s=0, capacity_s=4)
        self.assertPlaybackInvariants(res, segments, start_s=0, capacity_s=4)

        self.assertExactFraction(res.startup_s, Fraction(1))
        self.assertExactFraction(res.wait_s, Fraction(4))
        self.assertExactFraction(res.rebuffer_s, Fraction(0))
        self.assertEqual(res.stall_count, 0)
        self.assertExactFraction(res.steps[1].request_s, Fraction(5))
        self.assertExactFraction(res.steps[1].finish_s, Fraction(5))
        self.assertExactFraction(res.steps[1].buffer_s, Fraction(4))
        self.assertExactFraction(res.end_s, Fraction(9))

    def test_final_buffer_drains_long_past_trace_end(self) -> None:
        # 1-second trace downloads a 10-second segment -> finishes at t=1, drains to end_s=11.
        rates = [4]
        segments = [(500_000, 10)]
        res = simulate_playback(rates, segments, start_s=0, capacity_s=30)
        self.assertPlaybackInvariants(res, segments, start_s=0, capacity_s=30)

        self.assertExactFraction(res.startup_s, Fraction(1))
        self.assertExactFraction(res.rebuffer_s, Fraction(0))
        self.assertEqual(res.stall_count, 0)
        self.assertExactFraction(res.steps[0].finish_s, Fraction(1))
        self.assertExactFraction(res.steps[0].buffer_s, Fraction(10))
        self.assertExactFraction(res.end_s, Fraction(11))

    # ------------------------------------------------------------------
    # 7. Exact Fraction preservation & sub-ULP counterexamples (CX5 in S02)
    # ------------------------------------------------------------------

    def test_sub_ulp_trace_clock_fraction_flips_stall_count_and_rebuffer(self) -> None:
        # Direct S01-CX5 integration check:
        # On [0.8, 4, 0, 0, 4], seg 1 finishes at exact 1 s, seg 2 takes 1 s == b=1 -> 0 stalls.
        # On [0.1+0.7, 4, 0, 0, 4], seg 1 finishes at 1 + 1/4e16 s (float == 1.0!), forcing
        # seg 2 across the [2, 4) outage (d = 3 > b = 1) -> stall_s = 2 s, stall_count = 1!
        # Any implementation calling float finish_time_s instead of finish_time_exact_s fails here.
        segments = [(100_000, 1), (500_000, 2)]

        res_exact = simulate_playback([0.8, 4, 0, 0, 4], segments, start_s=0, capacity_s=20)
        self.assertPlaybackInvariants(res_exact, segments, start_s=0, capacity_s=20)
        self.assertExactFraction(res_exact.startup_s, Fraction(1))
        self.assertExactFraction(res_exact.rebuffer_s, Fraction(0))
        self.assertEqual(res_exact.stall_count, 0)
        self.assertExactFraction(res_exact.end_s, Fraction(4))

        res_cx5 = simulate_playback([0.1 + 0.7, 4, 0, 0, 4], segments, start_s=0, capacity_s=20)
        self.assertPlaybackInvariants(res_cx5, segments, start_s=0, capacity_s=20)
        eps = Fraction(1, 40_000_000_000_000_000)
        self.assertExactFraction(res_cx5.startup_s, Fraction(1) + eps)
        self.assertExactFraction(res_cx5.steps[0].finish_s, Fraction(1) + eps)
        self.assertExactFraction(res_cx5.steps[1].request_s, Fraction(1) + eps)
        self.assertExactFraction(res_cx5.steps[1].finish_s, Fraction(4) + eps)
        self.assertExactFraction(res_cx5.steps[1].stall_s, Fraction(2))
        self.assertExactFraction(res_cx5.rebuffer_s, Fraction(2))
        self.assertEqual(res_cx5.stall_count, 1)
        self.assertExactFraction(res_cx5.end_s, Fraction(6) + eps)

    def test_sub_ulp_duration_fraction_flips_stall_count(self) -> None:
        # duration_0 = 1 - 1e-30 (indistinguishable from 1.0 in float64) causes
        # d = 1 > b = 1 - 1e-30 -> exact stall_s = 1e-30 and stall_count = 1!
        rates = [1, 1, 1]
        tiny = Fraction(1, 10**30)

        segs_no_stall = [(125_000, Fraction(1)), (125_000, 2)]
        res_no_stall = simulate_playback(rates, segs_no_stall, start_s=0, capacity_s=10)
        self.assertPlaybackInvariants(res_no_stall, segs_no_stall, start_s=0, capacity_s=10)
        self.assertEqual(res_no_stall.stall_count, 0)
        self.assertExactFraction(res_no_stall.rebuffer_s, Fraction(0))

        segs_stall = [(125_000, Fraction(1) - tiny), (125_000, 2)]
        res_stall = simulate_playback(rates, segs_stall, start_s=0, capacity_s=10)
        self.assertPlaybackInvariants(res_stall, segs_stall, start_s=0, capacity_s=10)
        self.assertEqual(res_stall.stall_count, 1)
        self.assertExactFraction(res_stall.rebuffer_s, tiny)
        self.assertExactFraction(res_stall.steps[1].stall_s, tiny)
        self.assertExactFraction(res_stall.end_s, Fraction(4))

    def test_sub_ulp_capacity_fraction_triggers_wait_and_outage_stall(self) -> None:
        # capacity_s = 4 - 1e-30 forces wait_s = 1e-30 on step 2, shifting request_s
        # past t=1 by 1e-30 s so step 2 crosses the [2, 4) outage and stalls > 1 s!
        rates = [2, 2, 0, 0, 2]
        segments = [(250_000, 2), (250_000, 2)]
        tiny = Fraction(1, 10**30)

        res_fit = simulate_playback(rates, segments, start_s=0, capacity_s=Fraction(4))
        self.assertPlaybackInvariants(res_fit, segments, start_s=0, capacity_s=Fraction(4))
        self.assertExactFraction(res_fit.wait_s, Fraction(0))
        self.assertEqual(res_fit.stall_count, 0)
        self.assertExactFraction(res_fit.end_s, Fraction(5))

        cap_tight = Fraction(4) - tiny
        res_tight = simulate_playback(rates, segments, start_s=0, capacity_s=cap_tight)
        self.assertPlaybackInvariants(res_tight, segments, start_s=0, capacity_s=cap_tight)
        self.assertExactFraction(res_tight.wait_s, tiny)
        self.assertExactFraction(res_tight.steps[1].request_s, Fraction(1) + tiny)
        self.assertExactFraction(res_tight.steps[1].finish_s, Fraction(4) + tiny)
        self.assertExactFraction(res_tight.steps[1].stall_s, Fraction(1) + tiny)
        self.assertExactFraction(res_tight.rebuffer_s, Fraction(1) + tiny)
        self.assertEqual(res_tight.stall_count, 1)
        self.assertExactFraction(res_tight.end_s, Fraction(6) + tiny)

    # ------------------------------------------------------------------
    # 8. Trace exhaustion (including waiting past trace end)
    # ------------------------------------------------------------------

    def test_trace_exhaustion_first_later_and_waiting_past_trace_end(self) -> None:
        # Exhaustion on first segment.
        with self.assertRaises(TraceExhausted):
            simulate_playback([1.0], [(125_001, 2)], start_s=0, capacity_s=10)

        # Exhaustion on later segment (no partial result returned).
        with self.assertRaises(TraceExhausted):
            simulate_playback([1.0, 1.0], [(125_000, 2), (125_001, 2)], start_s=0, capacity_s=10)

        # Exhaustion on CX5 sub-ULP trace [0.1+0.7, 4] (must NOT succeed via float rounding!).
        with self.assertRaises(TraceExhausted):
            simulate_playback([0.1 + 0.7, 4], [(100_000, 1), (500_000, 2)], start_s=0, capacity_s=20)

        # Waiting pushes request_s strictly past len(rates): MUST raise TraceExhausted (NOT ValueError!).
        # Trace length 2: seg 1 finishes at t=1 (B=4), seg 2 (D=4, C=5) waits w=3 -> req=4 > 2.
        with self.assertRaises(TraceExhausted):
            simulate_playback([2, 2], [(250_000, 4), (250_000, 4)], start_s=0, capacity_s=5)

        # Even when next segment is 0 bytes, waiting past len(rates) MUST raise TraceExhausted!
        # Step 1: fin=1, B=4; Step 2: fin=2, B=7; Step 3 (0 B, D=3, C=9): w=1 -> req=3 > 2.
        with self.assertRaises(TraceExhausted):
            simulate_playback(
                [2, 2],
                [(250_000, 4), (250_000, 4), (0, 3)],
                start_s=0,
                capacity_s=9,
            )

        # Sub-ULP waiting past trace end: req = 2 + 1e-30 > len(rates) = 2 -> TraceExhausted!
        with self.assertRaises(TraceExhausted):
            simulate_playback(
                [2, 2],
                [(250_000, 4), (250_000, 4), (0, 3)],
                start_s=0,
                capacity_s=Fraction(10) - Fraction(1, 10**30),
            )

        # Positive size at exact trace end -> TraceExhausted.
        with self.assertRaises(TraceExhausted):
            simulate_playback([4, 0, 0, 0, 0], [(500_000, 4), (1, 4)], start_s=0, capacity_s=4)

        # Huge valid int size_bytes (exceeds Python int->str limit) -> TraceExhausted.
        with self.assertRaises(TraceExhausted):
            simulate_playback([1.0], [(10**5000, 2)], start_s=0, capacity_s=10)

    # ------------------------------------------------------------------
    # 9. Input validation (all invalid inputs raise ValueError upfront)
    # ------------------------------------------------------------------

    def test_invalid_rates_and_start_s_raise_value_error(self) -> None:
        valid_segs = [(125_000, 2)]

        bad_rates: list[object] = [
            [],
            (),
            None,
            "12",
            {1.0},
            (x for x in [1.0]),
            [-1.0],
            [float("nan")],
            [float("inf")],
            [True],
            [False],
            [Fraction(1, 2)],
            [Decimal("1.0")],
            [1.0, -0.5],
        ]
        for rates in bad_rates:
            with self.subTest(rates=repr(rates)):
                with self.assertRaises(ValueError):
                    simulate_playback(rates, valid_segs)  # type: ignore[arg-type]

        bad_starts: list[object] = [
            -1,
            -0.001,
            -Fraction(1, 10**400),
            Fraction(2) + Fraction(1, 10**400),
            2.0001,
            float("nan"),
            float("inf"),
            float("-inf"),
            True,
            False,
            None,
            "0",
            Decimal("0"),
        ]
        for start_s in bad_starts:
            with self.subTest(start_s=repr(start_s)):
                with self.assertRaises(ValueError):
                    simulate_playback(
                        [1.0, 1.0],
                        [(0, 2)],
                        start_s=start_s,  # type: ignore[arg-type]
                        capacity_s=10,
                    )

    def test_invalid_capacity_and_segments_raise_value_error(self) -> None:
        rates = [2.0, 2.0]

        bad_capacities: list[object] = [
            0,
            0.0,
            Fraction(0),
            -1,
            -Fraction(1, 10**400),
            float("nan"),
            float("inf"),
            float("-inf"),
            True,
            False,
            None,
            "30",
            Decimal("30"),
        ]
        for cap in bad_capacities:
            with self.subTest(capacity_s=repr(cap)):
                with self.assertRaises(ValueError):
                    simulate_playback(rates, [(0, 1)], capacity_s=cap)  # type: ignore[arg-type]

        bad_segments: list[object] = [
            [],
            (),
            None,
            "ab",
            {(0, 1)},
            ((0, 1) for _ in range(1)),
            [()],
            [(0,)],
            [(0, 1, 2)],
            [None],
            [{"size": 0, "duration": 1}],
            [(-1, 1)],
            [(0.0, 1)],
            [(1.0, 1)],
            [(Fraction(100), 1)],
            [(True, 1)],
            [(False, 1)],
            [("100", 1)],
            [(0, 0)],
            [(0, 0.0)],
            [(0, Fraction(0))],
            [(0, -1)],
            [(0, -Fraction(1, 10**400))],
            [(0, float("nan"))],
            [(0, float("inf"))],
            [(0, True)],
            [(0, False)],
            [(0, "1")],
            [(0, Decimal("1"))],
            [(0, 11)],
            [(0, Fraction(10) + Fraction(1, 10**30))],
        ]
        for segs in bad_segments:
            with self.subTest(segments=repr(segs)):
                with self.assertRaises(ValueError):
                    simulate_playback(rates, segs, capacity_s=10)  # type: ignore[arg-type]

    def test_full_validation_occurs_before_downloading_or_exhaustion(self) -> None:
        # Segment 0 alone would raise TraceExhausted, yet invalid final segment
        # or invalid later trace sample must raise ValueError first!
        cases = [
            ([1.0], [(10**9, 2), (-1, 2)], 10),
            ([1.0], [(10**9, 2), (100, 0)], 10),
            ([1.0], [(10**9, 2), (100, 11)], 10),
            ([1.0], [(10**9, 2), (100,)], 10),
            ([1.0, -1.0], [(0, 2)], 10),
            ([1.0, float("nan")], [(10**9, 2)], 10),
        ]
        for rates, segs, cap in cases:
            with self.subTest(rates=rates, segs=segs):
                with self.assertRaises(ValueError):
                    simulate_playback(rates, segs, capacity_s=cap)  # type: ignore[arg-type]

    # ------------------------------------------------------------------
    # 10. Input immutability & deterministic behavior
    # ------------------------------------------------------------------

    def test_input_immutability_and_tuple_equivalence(self) -> None:
        rates_list = [1.0, 0.0, 2.0, 2.0]
        segs_list = [[125_000, 3], [250_000, 3]]
        rates_snap = list(rates_list)
        segs_snap = [list(item) for item in segs_list]

        res_list = simulate_playback(rates_list, segs_list, start_s=0, capacity_s=5)
        self.assertEqual(rates_list, rates_snap)
        self.assertEqual(segs_list, segs_snap)

        rates_tuple = tuple(rates_list)
        segs_tuple = tuple(tuple(item) for item in segs_list)
        res_tuple = simulate_playback(rates_tuple, segs_tuple, start_s=0, capacity_s=5)
        self.assertEqual(res_list, res_tuple)
        self.assertPlaybackInvariants(res_list, segs_tuple, start_s=0, capacity_s=5)

        # Input remains untouched on TraceExhausted and ValueError.
        with self.assertRaises(TraceExhausted):
            simulate_playback(rates_list, [[10_000_000, 2]], capacity_s=5)
        self.assertEqual(rates_list, rates_snap)

        bad_segs = [[125_000, 2], [-1, 2]]
        bad_snap = [list(item) for item in bad_segs]
        with self.assertRaises(ValueError):
            simulate_playback(rates_list, bad_segs, capacity_s=5)
        self.assertEqual(rates_list, rates_snap)
        self.assertEqual(bad_segs, bad_snap)

    def test_deterministic_behavior(self) -> None:
        rates = (0.1 + 0.7, 4, 0, 0, 4, 1.5, 2.5)
        segments = ((100_000, 1), (500_000, Fraction(5, 2)), (187_500, 1.5))
        first = simulate_playback(rates, segments, start_s=0, capacity_s=4)
        self.assertPlaybackInvariants(first, segments, start_s=0, capacity_s=4)

        for _ in range(20):
            _ = simulate_playback([2, 2], [(125_000, 2)], capacity_s=4)
            with self.assertRaises(TraceExhausted):
                simulate_playback([1], [(200_000, 2)], capacity_s=4)
            with self.assertRaises(ValueError):
                simulate_playback([1], [(0, 5)], capacity_s=4)
            again = simulate_playback(rates, segments, start_s=0, capacity_s=4)
            self.assertEqual(again, first)


if __name__ == "__main__":
    unittest.main()
