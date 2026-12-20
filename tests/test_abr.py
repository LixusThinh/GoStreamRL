"""Independent unittest suite for ml.environments.abr (S04).

Designed strictly from docs/sessions/S04.md before inspecting any S04
implementation, Codex/OpenCode S04 report, fixture, or checker. Uses only
the Python 3.11 standard library with hand-derived exact Fraction timelines
and 70-digit Decimal QoE references.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields, is_dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
import inspect
import math
import unittest

from ml.environments.abr import (
    ABREnvironment,
    BITRATES_KBPS,
    EpisodeResult,
    Observation,
    StepResult,
)
from ml.environments.playback import PlaybackResult, PlaybackStep, simulate_playback
from ml.environments.trace_clock import TraceExhausted
from ml.evaluation.qoe import QoEResult, QoEStep, evaluate_qoe
from ml.training.reward import training_reward

FLOAT_ABS_TOL = 1e-12


def _dec_qoe_step(
    bitrate_kbps: int,
    stall_s: Fraction,
    previous_kbps: int | None,
) -> tuple[float, float, float, float]:
    with localcontext() as ctx:
        ctx.prec = 70
        q = (Decimal(bitrate_kbps) / Decimal(300)).ln()
        if previous_kbps is None:
            sw = Decimal(0)
        else:
            p = (Decimal(previous_kbps) / Decimal(300)).ln()
            sw = abs(q - p)
        st = (Decimal(133) / Decimal(50)) * (
            Decimal(stall_s.numerator) / Decimal(stall_s.denominator)
        )
        raw = (q - sw) - st
        return float(q), float(sw), float(st), float(raw)


class TestABREnvironmentContract(unittest.TestCase):
    """Contract-driven independent tests for ABREnvironment (S04)."""

    # ------------------------------------------------------------------
    # 1. Constants, frozen dataclasses, field order, signatures & read-only prop
    # ------------------------------------------------------------------

    def test_exports_frozen_dataclasses_field_order_and_signatures(self) -> None:
        self.assertEqual(BITRATES_KBPS, (300, 750, 1200, 1850, 2850, 4300))
        self.assertIsInstance(BITRATES_KBPS, tuple)

        self.assertTrue(is_dataclass(Observation))
        self.assertTrue(is_dataclass(StepResult))
        self.assertTrue(is_dataclass(EpisodeResult))

        self.assertEqual(
            tuple(f.name for f in fields(Observation)),
            (
                "segment_index",
                "remaining_segments",
                "duration_s",
                "buffer_s",
                "previous_kbps",
                "last_size_bytes",
                "last_download_s",
                "last_throughput_mbps",
                "last_stall_s",
            ),
        )
        self.assertEqual(
            tuple(f.name for f in fields(StepResult)),
            ("observation", "playback", "qoe", "reward", "done"),
        )
        self.assertEqual(
            tuple(f.name for f in fields(EpisodeResult)),
            ("bitrates_kbps", "playback", "qoe"),
        )

        sig = inspect.signature(ABREnvironment.__init__)
        params = list(sig.parameters.values())[1:]  # skip self
        self.assertEqual(
            [p.name for p in params],
            ["rates_mbps", "segments", "start_s", "capacity_s", "clip_abs"],
        )
        for p, default in zip(params[2:], (0, 30, None), strict=True):
            self.assertEqual(p.kind, inspect.Parameter.KEYWORD_ONLY)
            self.assertEqual(p.default, default)

        # Positional passing of keyword-only args must raise TypeError.
        with self.assertRaises(TypeError):
            ABREnvironment([2.0], [([1000] * 6, 2)], 0)  # type: ignore[misc]

        env = ABREnvironment([2.0], [([125_000] * 6, 2)])
        # Ready immediately without calling reset(); observation is read-only.
        init_obs = env.observation
        self.assertIsInstance(init_obs, Observation)
        with self.assertRaises(AttributeError):
            env.observation = None  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            init_obs.buffer_s = Fraction(99)  # type: ignore[misc]

        step = env.step(0)
        with self.assertRaises(FrozenInstanceError):
            step.reward = 0.0  # type: ignore[misc]
        ep = env.result()
        with self.assertRaises(FrozenInstanceError):
            ep.bitrates_kbps = (300,)  # type: ignore[misc]

    # ------------------------------------------------------------------
    # 2. Hand-computed 6-column scenario: offset, wait, outage, stall, 0-byte
    # ------------------------------------------------------------------

    def test_hand_computed_six_column_scenario_types_throughput_and_s02_s03_parity(
        self,
    ) -> None:
        # Trace [2, 0, 0, 4, 0, 0, 0, 2, 2] (len 9), start_s=1/2, capacity_s=4.
        # Non-monotonic & equal sizes allowed within a row; actions visit all 6 columns.
        rates = [2, 0, 0, 4, 0, 0, 0, 2, 2]
        segments = [
            ([999_999, 888_888, 777_777, 666_666, 555_555, 125_000], 3),        # act 5 -> 4300
            ([100, 200, 250_000, 250_000, 50, 0], 3),                           # act 2 -> 1200
            ([0, 999, 999, 999, 999, 999], Fraction(1, 2)),                     # act 0 -> 300 (0 B)
            ([1, 2, 3, 4, 250_000, 6], 2),                                      # act 4 -> 2850 (stall)
            ([10, 250_000, 10, 10, 10, 10], 1),                                 # act 1 -> 750
            ([500, 500, 500, 0, 500, 500], 2),                                  # act 3 -> 1850 (0 B at end)
        ]
        actions = [5, 2, 0, 4, 1, 3]
        expected_bitrates = (4300, 1200, 300, 2850, 750, 1850)

        env = ABREnvironment(
            rates, segments, start_s=Fraction(1, 2), capacity_s=4, clip_abs=None
        )
        # Initial observation before step 0.
        self.assertEqual(
            env.observation,
            Observation(
                segment_index=0,
                remaining_segments=6,
                duration_s=Fraction(3),
                buffer_s=Fraction(0),
                previous_kbps=None,
                last_size_bytes=None,
                last_download_s=None,
                last_throughput_mbps=None,
                last_stall_s=None,
            ),
        )

        # Hand-calculated expected observations after steps 0..4 (step 5 -> None).
        expected_next_obs = [
            Observation(
                segment_index=1,
                remaining_segments=5,
                duration_s=Fraction(3),
                buffer_s=Fraction(3),
                previous_kbps=4300,
                last_size_bytes=125_000,
                last_download_s=Fraction(1, 2),
                last_throughput_mbps=Fraction(2),
                last_stall_s=Fraction(0),
            ),
            # Step 1 waited 2 s across [1, 3) outage -> throughput excludes wait_s (4 Mbps).
            Observation(
                segment_index=2,
                remaining_segments=4,
                duration_s=Fraction(1, 2),
                buffer_s=Fraction(7, 2),
                previous_kbps=1200,
                last_size_bytes=250_000,
                last_download_s=Fraction(1, 2),
                last_throughput_mbps=Fraction(4),
                last_stall_s=Fraction(0),
            ),
            # Step 2 downloaded 0 bytes -> last_download_s == 0, last_throughput_mbps is None.
            Observation(
                segment_index=3,
                remaining_segments=3,
                duration_s=Fraction(2),
                buffer_s=Fraction(4),
                previous_kbps=300,
                last_size_bytes=0,
                last_download_s=Fraction(0),
                last_throughput_mbps=None,
                last_stall_s=Fraction(0),
            ),
            # Step 3 waited 2 s to req=11/2, crossed [11/2, 7) outage + [7, 8) -> d=5/2,
            # stall=1/2, throughput = 250k / (125k * 5/2) = 4/5 Mbps (includes outage, excludes wait).
            Observation(
                segment_index=4,
                remaining_segments=2,
                duration_s=Fraction(1),
                buffer_s=Fraction(2),
                previous_kbps=2850,
                last_size_bytes=250_000,
                last_download_s=Fraction(5, 2),
                last_throughput_mbps=Fraction(4, 5),
                last_stall_s=Fraction(1, 2),
            ),
            Observation(
                segment_index=5,
                remaining_segments=1,
                duration_s=Fraction(2),
                buffer_s=Fraction(2),
                previous_kbps=750,
                last_size_bytes=250_000,
                last_download_s=Fraction(1),
                last_throughput_mbps=Fraction(2),
                last_stall_s=Fraction(0),
            ),
            None,
        ]
        expected_stalls = [
            Fraction(0),
            Fraction(0),
            Fraction(0),
            Fraction(1, 2),
            Fraction(0),
            Fraction(0),
        ]

        steps: list[StepResult] = []
        prev_kbps: int | None = None
        for idx, action in enumerate(actions):
            res = env.step(action)
            steps.append(res)
            self.assertIsInstance(res, StepResult)
            self.assertIsInstance(res.playback, PlaybackStep)
            self.assertIsInstance(res.qoe, QoEStep)
            self.assertIsInstance(res.reward, float)
            self.assertNotIsInstance(res.reward, bool)
            self.assertIsInstance(res.done, bool)

            is_last = idx == len(actions) - 1
            self.assertEqual(res.done, is_last)
            self.assertEqual(res.observation, expected_next_obs[idx])
            self.assertEqual(env.observation, expected_next_obs[idx])

            if res.observation is not None:
                self.assertIsInstance(res.observation.duration_s, Fraction)
                self.assertIsInstance(res.observation.buffer_s, Fraction)
                self.assertIsInstance(res.observation.last_download_s, Fraction)
                self.assertIsInstance(res.observation.last_stall_s, Fraction)
                if res.observation.last_throughput_mbps is not None:
                    self.assertIsInstance(res.observation.last_throughput_mbps, Fraction)

            exp_q, exp_sw, exp_st, exp_raw = _dec_qoe_step(
                expected_bitrates[idx], expected_stalls[idx], prev_kbps
            )
            self.assertAlmostEqual(res.qoe.quality, exp_q, delta=FLOAT_ABS_TOL)
            self.assertAlmostEqual(res.qoe.switch_penalty, exp_sw, delta=FLOAT_ABS_TOL)
            self.assertAlmostEqual(res.qoe.stall_penalty, exp_st, delta=FLOAT_ABS_TOL)
            self.assertAlmostEqual(res.qoe.raw_reward, exp_raw, delta=FLOAT_ABS_TOL)
            self.assertAlmostEqual(res.reward, exp_raw, delta=FLOAT_ABS_TOL)
            prev_kbps = expected_bitrates[idx]

        # EpisodeResult exact parity with S02 simulate_playback & S03 evaluate_qoe.
        episode = env.result()
        self.assertIsInstance(episode, EpisodeResult)
        self.assertEqual(episode.bitrates_kbps, expected_bitrates)

        selected_pairs = [
            (segments[i][0][actions[i]], segments[i][1]) for i in range(len(actions))
        ]
        ref_pb = simulate_playback(
            rates, selected_pairs, start_s=Fraction(1, 2), capacity_s=4
        )
        ref_qoe = evaluate_qoe(ref_pb, expected_bitrates)
        self.assertEqual(episode.playback, ref_pb)
        self.assertEqual(episode.qoe, ref_qoe)
        self.assertEqual(episode.playback.end_s, Fraction(13))
        self.assertEqual(episode.qoe.rebuffer_ratio, Fraction(1, 24))
        self.assertEqual(episode.qoe.switch_count, 5)
        self.assertEqual(
            math.fsum(s.reward for s in steps),
            episode.qoe.total_qoe,
        )

    # ------------------------------------------------------------------
    # 3. Brief worked example & clipping independence
    # ------------------------------------------------------------------

    def test_clipping_changes_only_step_reward_not_qoe_or_observations(self) -> None:
        # S04 brief example: [1,0,0,0,0,0,1], two 125_000 B segments (1 s and 2 s) at 300 kbps.
        # Step 1 stalls 5 s -> raw_reward = -13.3, clipped reward = -10.0, rebuffer_ratio = 5/8.
        rates = [1, 0, 0, 0, 0, 0, 1]
        segments = [([125_000] * 6, 1), ([125_000] * 6, 2)]

        env_raw = ABREnvironment(rates, segments, clip_abs=None)
        env_clip = ABREnvironment(rates, segments, clip_abs=10)

        self.assertEqual(env_raw.observation, env_clip.observation)
        s0_raw, s0_clip = env_raw.step(0), env_clip.step(0)
        s1_raw, s1_clip = env_raw.step(0), env_clip.step(0)

        self.assertEqual(s0_raw.observation, s0_clip.observation)
        self.assertEqual(s0_raw.playback, s0_clip.playback)
        self.assertEqual(s0_raw.qoe, s0_clip.qoe)
        self.assertEqual(s0_clip.reward, 0.0)

        self.assertIsNone(s1_clip.observation)
        self.assertEqual(s1_raw.playback, s1_clip.playback)
        self.assertEqual(s1_raw.qoe, s1_clip.qoe)
        self.assertAlmostEqual(s1_raw.reward, -13.3, delta=FLOAT_ABS_TOL)
        self.assertEqual(s1_clip.reward, -10.0)

        ep_raw = env_raw.result()
        ep_clip = env_clip.result()
        self.assertEqual(ep_raw, ep_clip)
        self.assertAlmostEqual(ep_clip.qoe.total_qoe, -13.3, delta=FLOAT_ABS_TOL)
        self.assertEqual(ep_clip.qoe.rebuffer_ratio, Fraction(5, 8))

        # Positive clipping: 4300 kbps first segment has raw_reward = ln(4300/300) ~= 2.6626.
        env_pos = ABREnvironment([4.0], [([125_000] * 6, 2)], clip_abs=1.5)
        sp = env_pos.step(5)
        self.assertEqual(sp.reward, 1.5)
        self.assertGreater(sp.qoe.raw_reward, 2.6)
        self.assertAlmostEqual(
            env_pos.result().qoe.total_qoe, sp.qoe.raw_reward, delta=FLOAT_ABS_TOL
        )

    # ------------------------------------------------------------------
    # 4. Causality / anti-leakage: trace suffix & unselected/future cells
    # ------------------------------------------------------------------

    def test_future_trace_suffix_does_not_affect_observed_prefix(self) -> None:
        segments = [
            ([125_000] * 6, 2),
            ([250_000] * 6, 2),
            ([500_000] * 6, 2),
        ]
        # Identical prefix [2, 4, 2] over [0, 3); totally different suffixes and lengths.
        env_a = ABREnvironment([2, 4, 2, 0, 0, 0, 0], segments)
        env_b = ABREnvironment([2, 4, 2, 100, 100, 100, 100, 100, 100, 100], segments)

        self.assertEqual(env_a.observation, env_b.observation)
        # Step 0 finishes at t = 0.5, step 1 finishes at t = 1.0 (both strictly in [0, 3)).
        for action in (1, 3):
            step_a = env_a.step(action)
            step_b = env_b.step(action)
            self.assertEqual(step_a, step_b)

    def test_unselected_cells_and_future_rows_do_not_affect_observations(self) -> None:
        rates = [2, 2, 2, 2]
        segs_a = [
            ([125_000, 1, 2, 3, 4, 5], 2),
            ([10, 250_000, 20, 30, 40, 50], 3),
            ([100, 200, 300, 400, 500, 600], 2),
            ([100, 200, 300, 400, 500, 600], 4),
        ]
        segs_b = [
            ([125_000, 9_000_000, 8_000_000, 7_000_000, 6_000_000, 5_000_000], 2),
            ([9_000_000, 250_000, 0, 0, 0, 0], 3),
            ([0, 0, 0, 0, 0, 0], 2),
            ([9_999_999] * 6, 1),  # different future duration on row 3
        ]
        env_a = ABREnvironment(rates, segs_a)
        env_b = ABREnvironment(rates, segs_b)

        self.assertEqual(env_a.observation, env_b.observation)
        self.assertEqual(env_a.step(0), env_b.step(0))
        self.assertEqual(env_a.step(1), env_b.step(1))

    # ------------------------------------------------------------------
    # 5. Sub-ULP Fraction precision (CX5 & S03 CX-01 underflow atomicity)
    # ------------------------------------------------------------------

    def test_sub_ulp_cx5_precision_preserved_across_steps(self) -> None:
        # [0.1+0.7, 4, 0, 0, 4] vs [0.8, 4, 0, 0, 4] must NOT collapse to float between steps.
        segs = [([100_000] * 6, 1), ([500_000] * 6, 2)]
        env_cx5 = ABREnvironment([0.1 + 0.7, 4, 0, 0, 4], segs)
        env_exact = ABREnvironment([0.8, 4, 0, 0, 4], segs)

        eps = Fraction(1, 40_000_000_000_000_000)
        s0_cx5 = env_cx5.step(0)
        s1_cx5 = env_cx5.step(0)
        s0_ex = env_exact.step(0)
        s1_ex = env_exact.step(0)

        self.assertEqual(s0_cx5.playback.finish_s, Fraction(1) + eps)
        self.assertEqual(s1_cx5.playback.finish_s, Fraction(4) + eps)
        self.assertEqual(s1_cx5.playback.stall_s, Fraction(2))
        self.assertEqual(s1_ex.playback.finish_s, Fraction(2))
        self.assertEqual(s1_ex.playback.stall_s, Fraction(0))

        ep_cx5 = env_cx5.result()
        self.assertEqual(
            ep_cx5.playback,
            simulate_playback([0.1 + 0.7, 4, 0, 0, 4], [(100_000, 1), (500_000, 2)]),
        )
        self.assertEqual(ep_cx5.qoe, evaluate_qoe(ep_cx5.playback, (300, 300)))

    def test_atomicity_on_s01_trace_exhausted_s03_underflow_and_bad_action(self) -> None:
        # Case A: S01 TraceExhausted during step leaves observation/history untouched;
        # retrying with a smaller column succeeds cleanly (no leaked failed attempt).
        rates = [1.0, 1.0]
        segments = [
            ([125_000] * 6, 2),
            ([125_000, 0, 0, 0, 0, 999_999], 2),
        ]
        env = ABREnvironment(rates, segments)
        s0 = env.step(0)
        obs_before_err = env.observation

        # Invalid action ValueError -> atomic.
        for bad_act in (-1, 6, True, False, 0.0, 300, "0", None):
            with self.subTest(bad_action=repr(bad_act)):
                with self.assertRaises(ValueError):
                    env.step(bad_act)  # type: ignore[arg-type]
                self.assertEqual(env.observation, obs_before_err)

        # TraceExhausted on column 5 -> atomic, not done, result() still RuntimeError.
        with self.assertRaises(TraceExhausted):
            env.step(5)
        self.assertEqual(env.observation, obs_before_err)
        with self.assertRaises(RuntimeError):
            env.result()

        # Retry with column 0 succeeds and matches clean S02/S03 episode.
        s1 = env.step(0)
        self.assertTrue(s1.done)
        self.assertIsNone(env.observation)
        ep = env.result()
        self.assertEqual(ep.bitrates_kbps, (300, 300))
        self.assertEqual(ep.playback.steps, (s0.playback, s1.playback))

        # Case B: S01 TraceExhausted during intentional waiting -> atomic, reset works.
        env_wait = ABREnvironment(
            [2, 2],
            [([250_000] * 6, 4), ([250_000] * 6, 4)],
            capacity_s=5,
        )
        env_wait.step(0)
        obs_pre_wait = env_wait.observation
        with self.assertRaises(TraceExhausted):
            env_wait.step(0)
        self.assertEqual(env_wait.observation, obs_pre_wait)
        with self.assertRaises(RuntimeError):
            env_wait.result()
        self.assertEqual(env_wait.reset().segment_index, 0)

        # Case C: S03 CX-01 underflow ValueError (stall = 10^-325 s) -> atomic;
        # retrying with column 1 (0 bytes -> 0 stall) succeeds cleanly!
        tiny = Fraction(1, 10**325)
        env_s03 = ABREnvironment(
            [1, 1],
            [
                ([125_000] * 6, Fraction(1) - tiny),
                ([125_000, 0, 0, 0, 0, 0], 1),
            ],
        )
        env_s03.step(0)
        obs_pre_s03 = env_s03.observation
        with self.assertRaises(ValueError):
            env_s03.step(0)
        self.assertEqual(env_s03.observation, obs_pre_s03)
        with self.assertRaises(RuntimeError):
            env_s03.result()

        recovered = env_s03.step(1)
        self.assertTrue(recovered.done)
        self.assertEqual(env_s03.result().bitrates_kbps, (300, 750))
        self.assertEqual(env_s03.result().playback.rebuffer_s, Fraction(0))

    # ------------------------------------------------------------------
    # 6. Terminal behavior, early result(), reset() & snapshot immutability
    # ------------------------------------------------------------------

    def test_terminal_errors_reset_at_nonzero_offset_and_snapshot_preservation(
        self,
    ) -> None:
        rates = [2.0, 2.0, 2.0]
        segments = [([125_000] * 6, 2), ([125_000] * 6, 3)]
        env = ABREnvironment(rates, segments, start_s=Fraction(1, 2), capacity_s=10)

        # Early result() raises RuntimeError.
        with self.assertRaises(RuntimeError):
            env.result()

        obs0 = env.observation
        s0 = env.step(2)
        with self.assertRaises(RuntimeError):
            env.result()

        # Reset mid-episode restores initial observation and offset.
        obs_mid_reset = env.reset()
        self.assertEqual(obs_mid_reset, obs0)
        self.assertEqual(env.observation, obs0)

        # Complete full episode with different actions.
        s0_b = env.step(4)
        s1_b = env.step(5)
        self.assertTrue(s1_b.done)
        self.assertIsNone(env.observation)
        self.assertEqual(s0_b.playback.request_s, Fraction(1, 2))

        ep_first = env.result()
        ep_second = env.result()
        self.assertEqual(ep_first, ep_second)

        # Stepping after completion raises RuntimeError.
        with self.assertRaises(RuntimeError):
            env.step(0)
        self.assertIsNone(env.observation)

        # Reset after completion preserves earlier snapshots and clears result().
        obs_after_reset = env.reset()
        self.assertEqual(obs_after_reset, obs0)
        with self.assertRaises(RuntimeError):
            env.result()

        # Previous snapshots are completely intact.
        self.assertEqual(s0.observation.previous_kbps, 1200)
        self.assertEqual(ep_first.bitrates_kbps, (2850, 4300))
        self.assertEqual(ep_first.playback.steps[0].request_s, Fraction(1, 2))

        # Re-running the same actions produces an identical episode.
        self.assertEqual(env.step(4), s0_b)
        self.assertEqual(env.step(5), s1_b)
        self.assertEqual(env.result(), ep_first)

    # ------------------------------------------------------------------
    # 7. Input immutability & upfront validation of all constructor arguments
    # ------------------------------------------------------------------

    def test_input_immutability_against_caller_mutation(self) -> None:
        rates = [2.0, 4.0]
        row0_sizes = [125_000, 125_000, 125_000, 125_000, 125_000, 125_000]
        row1_sizes = [250_000, 250_000, 250_000, 250_000, 250_000, 250_000]
        segments = [[row0_sizes, 2], [row1_sizes, 2]]

        env = ABREnvironment(rates, segments, start_s=0, capacity_s=10)

        # Mutate caller's lists aggressively after environment construction.
        rates[0] = 0.0
        rates.append(99.0)
        row0_sizes[0] = 99_999_999
        row1_sizes[1] = 0
        segments[0][1] = 9
        segments.append([[0] * 6, 1])

        # Environment must still run strictly on the copied immutable inputs.
        # [0, 1/2) at 2 Mbps (250k B/s) -> 125k B;
        # [1/2, 1) at 2 Mbps -> 125k B + [1, 5/4) at 4 Mbps (500k B/s) -> 125k B = 250k B.
        s0 = env.step(0)
        s1 = env.step(1)
        self.assertTrue(s1.done)
        self.assertEqual(s0.playback.finish_s, Fraction(1, 2))
        self.assertEqual(s1.playback.finish_s, Fraction(5, 4))
        self.assertEqual(
            env.result().playback,
            simulate_playback([2.0, 4.0], [(125_000, 2), (250_000, 2)], capacity_s=10),
        )

    def test_zero_byte_segment_starting_at_exact_trace_end(self) -> None:
        # start_s == len(rates) allows 0-byte download and drains buffer past trace end.
        env = ABREnvironment([1.0], [([0, 1, 0, 0, 0, 0], 3)], start_s=1, capacity_s=5)
        with self.assertRaises(TraceExhausted):
            env.step(1)
        self.assertEqual(env.observation.segment_index, 0)

        step = env.step(0)
        self.assertTrue(step.done)
        self.assertIsNone(step.observation)
        self.assertEqual(step.playback.request_s, Fraction(1))
        self.assertEqual(step.playback.finish_s, Fraction(1))
        self.assertEqual(step.playback.buffer_s, Fraction(3))
        ep = env.result()
        self.assertEqual(ep.playback.startup_s, Fraction(0))
        self.assertEqual(ep.playback.end_s, Fraction(4))
        self.assertEqual(ep.qoe.rebuffer_ratio, Fraction(0))

    def test_constructor_validation_checks_all_rows_and_unselected_cells(self) -> None:
        valid_rates = [2.0, 2.0]
        valid_segs = [([125_000] * 6, 2)]

        # Invalid rates / start_s / capacity_s / clip_abs.
        for bad_rates in ([], (), None, [-1.0], [True], [float("nan")], [Fraction(1)]):
            with self.subTest(rates=repr(bad_rates)):
                with self.assertRaises(ValueError):
                    ABREnvironment(bad_rates, valid_segs)  # type: ignore[arg-type]

        for bad_start in (-1, 2.1, Fraction(2) + Fraction(1, 10**400), True, float("nan")):
            with self.subTest(start_s=repr(bad_start)):
                with self.assertRaises(ValueError):
                    ABREnvironment(valid_rates, valid_segs, start_s=bad_start)  # type: ignore[arg-type]

        for bad_cap in (0, -1, Fraction(0), True, float("inf"), Decimal("10")):
            with self.subTest(capacity_s=repr(bad_cap)):
                with self.assertRaises(ValueError):
                    ABREnvironment(valid_rates, valid_segs, capacity_s=bad_cap)  # type: ignore[arg-type]

        for bad_clip in (0, 0.0, -5, True, False, float("nan"), float("inf"), Fraction(10), 10**400):
            with self.subTest(clip_abs=repr(bad_clip)):
                with self.assertRaises(ValueError):
                    ABREnvironment(valid_rates, valid_segs, clip_abs=bad_clip)  # type: ignore[arg-type]

        # Invalid segments structure, unselected cells, and final row errors.
        bad_segments: list[object] = [
            [],
            (),
            None,
            ((([0] * 6), 2) for _ in range(1)),
            [([0] * 6,)],
            [([0] * 6, 2, 3)],
            [([0] * 5, 2)],
            [([0] * 7, 2)],
            [("012345", 2)],
            [({0, 1, 2, 3, 4, 5}, 2)],
            [([0, 0, 0, 0, 0, -1], 2)],      # invalid unselected cell 5
            [([0, 0, 0, 0, True, 0], 2)],    # bool in unselected cell
            [([0, 0, 0, 0, 0, 1.0], 2)],     # float size in unselected cell
            [([0, 0, 0, 0, 0, Fraction(1)], 2)],
            [([0] * 6, 0)],
            [([0] * 6, -1)],
            [([0] * 6, True)],
            [([0] * 6, float("nan"))],
            [([0] * 6, Decimal("2"))],
            [([0] * 6, 31)],                 # exceeds default capacity_s=30
            [([0] * 6, Fraction(30) + Fraction(1, 10**30))],
            # Valid first row, invalid last row -> must fail immediately in __init__!
            [([125_000] * 6, 2), ([125_000, 125_000, 125_000, 125_000, 125_000, -1], 2)],
            [([125_000] * 6, 2), ([125_000] * 6, 31)],
        ]
        for bad_segs in bad_segments:
            with self.subTest(segments=repr(bad_segs)):
                with self.assertRaises(ValueError):
                    ABREnvironment(valid_rates, bad_segs)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
