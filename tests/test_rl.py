"""Synthetic unit tests for S15 RLABREnvironment and State v1 encoding."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields, is_dataclass
from fractions import Fraction
import inspect
import unittest

from ml.environments.abr import ABREnvironment, BITRATES_KBPS, EpisodeResult, Observation
from ml.environments.rl import (
    ACTIONS_KBPS,
    RLABREnvironment,
    RLStep,
    STATE_DIM,
    encode_state,
)

FLOAT_TOL = 1e-12


class TestRLABREnvironment(unittest.TestCase):
    """Contract-driven synthetic tests for S15 RL adapter."""

    def _assert_valid_state(self, state: object) -> tuple[float, ...]:
        self.assertIsInstance(state, tuple)
        assert isinstance(state, tuple)
        self.assertEqual(len(state), 11)
        for index, value in enumerate(state):
            self.assertIs(type(value), float, f"state[{index}] must be float")
        return state

    def _assert_state_close(
        self, actual: tuple[float, ...] | None, expected: tuple[float, ...]
    ) -> None:
        checked = self._assert_valid_state(actual)
        for index, (got, want) in enumerate(zip(checked, expected, strict=True)):
            self.assertAlmostEqual(
                got, want, delta=FLOAT_TOL, msg=f"mismatch at state[{index}]"
            )

    # ------------------------------------------------------------------
    # 1. Exports, frozen dataclass, signature & read-only state
    # ------------------------------------------------------------------

    def test_exports_frozen_dataclass_signature_and_readonly_state(self) -> None:
        self.assertEqual(ACTIONS_KBPS, BITRATES_KBPS)
        self.assertIs(ACTIONS_KBPS, BITRATES_KBPS)
        self.assertEqual(STATE_DIM, 11)

        self.assertTrue(is_dataclass(RLStep))
        self.assertEqual(
            tuple(f.name for f in fields(RLStep)),
            (
                "state",
                "reward",
                "raw_qoe",
                "terminated",
                "truncated",
                "segment_index",
            ),
        )

        sig = inspect.signature(RLABREnvironment.__init__)
        params = list(sig.parameters.values())[1:]
        self.assertEqual(
            [p.name for p in params],
            ["rates_mbps", "segments", "start_s", "capacity_s", "clip_abs"],
        )
        for param, default in zip(params[2:], (0, 30, None), strict=True):
            self.assertEqual(param.kind, inspect.Parameter.KEYWORD_ONLY)
            self.assertEqual(param.default, default)

        with self.assertRaises(TypeError):
            RLABREnvironment([2.0], [([125_000] * 6, 2)], 0)  # type: ignore[misc]

        env = RLABREnvironment([2.0], [([125_000] * 6, 2)])
        # Ready immediately without calling reset(); state is read-only.
        init_state = self._assert_valid_state(env.state)
        self.assertEqual(init_state[0], 1.0)
        with self.assertRaises(AttributeError):
            env.state = None  # type: ignore[misc]

        step = env.step(0)
        self.assertIsInstance(step, RLStep)
        with self.assertRaises(FrozenInstanceError):
            step.reward = 0.0  # type: ignore[misc]

    # ------------------------------------------------------------------
    # 2. Full parity with S04, exact State v1 values, masks & 0-byte case
    # ------------------------------------------------------------------

    def test_s04_parity_state_values_masks_and_zero_byte_segment(self) -> None:
        rates = [2, 0, 0, 4, 0, 0, 0, 2, 2]
        segments = [
            ([999_999, 888_888, 777_777, 666_666, 555_555, 125_000], 3),
            ([100, 200, 250_000, 250_000, 50, 0], 3),
            ([0, 999, 999, 999, 999, 999], Fraction(1, 2)),
            ([1, 2, 3, 4, 250_000, 6], 2),
            ([10, 250_000, 10, 10, 10, 10], 1),
            ([500, 500, 500, 0, 500, 500], 2),
        ]
        actions = [5, 2, 0, 4, 1, 3]

        rl_env = RLABREnvironment(
            rates, segments, start_s=Fraction(1, 2), capacity_s=4, clip_abs=None
        )
        abr_env = ABREnvironment(
            rates, segments, start_s=Fraction(1, 2), capacity_s=4, clip_abs=None
        )

        # Initial state: all optional measurements are None -> values 0.0, all 3 flags 0.0.
        self._assert_state_close(
            rl_env.state,
            (
                1.0,       # 6 / 6
                0.0,       # 0 / 4
                3 / 4,     # 3 / 4
                0.0,       # previous_kbps None
                0.0,       # last_size_bytes None
                0.0,       # last_download_s None
                0.0,       # last_throughput_mbps None
                0.0,       # last_stall_s None
                0.0,       # has_previous_kbps
                0.0,       # has_throughput
                0.0,       # has_download
            ),
        )

        expected_next_states: list[tuple[float, ...] | None] = [
            # After step 0: act 5 (4300 kbps), size 125_000, download 0.5 s, throughput 2 Mbps, stall 0.
            (
                5 / 6,
                3 / 4,
                3 / 4,
                4300 / 4300,
                125_000 / 2_150_000,
                0.5 / 4,
                2.0 / 4.3,
                0.0,
                1.0,
                1.0,
                1.0,
            ),
            # After step 1: act 2 (1200 kbps), size 250_000, download 0.5 s, throughput 4 Mbps, stall 0.
            (
                4 / 6,
                3.5 / 4,
                0.5 / 4,
                1200 / 4300,
                250_000 / 2_150_000,
                0.5 / 4,
                4.0 / 4.3,
                0.0,
                1.0,
                1.0,
                1.0,
            ),
            # After step 2 (0-byte segment!): act 0 (300 kbps), size 0, download 0 s,
            # throughput None, stall 0 -> has_previous=1.0, has_throughput=0.0, has_download=1.0!
            (
                3 / 6,
                4 / 4,
                2 / 4,
                300 / 4300,
                0.0,
                0.0,
                0.0,
                0.0,
                1.0,
                0.0,
                1.0,
            ),
            # After step 3: act 4 (2850 kbps), size 250_000, download 2.5 s, throughput 0.8 Mbps, stall 0.5 s.
            (
                2 / 6,
                2 / 4,
                1 / 4,
                2850 / 4300,
                250_000 / 2_150_000,
                2.5 / 4,
                0.8 / 4.3,
                0.5 / 4,
                1.0,
                1.0,
                1.0,
            ),
            # After step 4: act 1 (750 kbps), size 250_000, download 1 s, throughput 2 Mbps, stall 0.
            (
                1 / 6,
                2 / 4,
                2 / 4,
                750 / 4300,
                250_000 / 2_150_000,
                1.0 / 4,
                2.0 / 4.3,
                0.0,
                1.0,
                1.0,
                1.0,
            ),
            # After final step 5: episode terminates, state is None.
            None,
        ]

        for idx, action in enumerate(actions):
            rl_step = rl_env.step(action)
            abr_step = abr_env.step(action)

            self.assertEqual(rl_step.segment_index, idx)
            self.assertEqual(rl_step.reward, abr_step.reward)
            self.assertEqual(rl_step.raw_qoe, abr_step.qoe.raw_reward)
            self.assertEqual(rl_step.terminated, abr_step.done)
            self.assertFalse(rl_step.truncated)
            self.assertEqual(rl_env.state, rl_step.state)

            expected = expected_next_states[idx]
            if expected is None:
                self.assertIsNone(rl_step.state)
                self.assertIsNone(rl_env.state)
            else:
                self._assert_state_close(rl_step.state, expected)

        rl_res = rl_env.result()
        abr_res = abr_env.result()
        self.assertIsInstance(rl_res, EpisodeResult)
        self.assertEqual(rl_res, abr_res)

    # ------------------------------------------------------------------
    # 3. Unclipped state values (> 1.0) & encode_state pure contract
    # ------------------------------------------------------------------

    def test_state_is_not_clipped_for_large_values(self) -> None:
        # Step 0: size 4_300_000 B (2x scale) at 17.2 Mbps (4x scale) -> download 2 s, throughput 17.2 Mbps.
        # Step 1: size 1_250_000 B at 1 Mbps -> download 10 s (2.5x scale),
        # buffer was 2 s -> stall 8 s (2x scale).
        rates = [17.2, 17.2] + [1.0] * 12
        segments = [
            ([4_300_000] * 6, 2),
            ([1_250_000] * 6, 2),
            ([125_000] * 6, 2),
        ]
        env = RLABREnvironment(rates, segments, capacity_s=10)

        s0 = env.step(5)
        self._assert_state_close(
            s0.state,
            (
                2 / 3,
                2 / 10,
                2 / 10,
                1.0,
                2.0,       # 4_300_000 / 2_150_000 (unclipped!)
                0.5,       # 2 / 4
                4.0,       # 17.2 / 4.3 (unclipped!)
                0.0,
                1.0,
                1.0,
                1.0,
            ),
        )

        s1 = env.step(0)
        self._assert_state_close(
            s1.state,
            (
                1 / 3,
                2 / 10,
                2 / 10,
                300 / 4300,
                1_250_000 / 2_150_000,
                2.5,       # 10 / 4 (unclipped!)
                1.0 / 4.3,
                2.0,       # 8 / 4 (unclipped!)
                1.0,
                1.0,
                1.0,
            ),
        )

        # Direct check of zero vs None presence masks via encode_state.
        obs_zero_all = Observation(
            segment_index=1,
            remaining_segments=3,
            duration_s=Fraction(4),
            buffer_s=Fraction(0),
            previous_kbps=300,
            last_size_bytes=0,
            last_download_s=Fraction(0),
            last_throughput_mbps=Fraction(0),
            last_stall_s=Fraction(0),
        )
        encoded = encode_state(obs_zero_all, 30)
        self.assertEqual(encoded[8:], (1.0, 1.0, 1.0))
        self.assertEqual(encoded[4:8], (0.0, 0.0, 0.0, 0.0))

    # ------------------------------------------------------------------
    # 4. Clipping only affects RLStep.reward, never raw_qoe/state/result
    # ------------------------------------------------------------------

    def test_clip_abs_changes_only_reward_not_raw_qoe_state_or_result(self) -> None:
        rates = [1, 0, 0, 0, 0, 0, 1]
        segments = [([125_000] * 6, 1), ([125_000] * 6, 2)]

        env_raw = RLABREnvironment(rates, segments, clip_abs=None)
        env_clip = RLABREnvironment(rates, segments, clip_abs=10)

        self.assertEqual(env_raw.state, env_clip.state)
        s0_raw, s0_clip = env_raw.step(0), env_clip.step(0)
        self.assertEqual(s0_raw, s0_clip)

        s1_raw, s1_clip = env_raw.step(0), env_clip.step(0)
        self.assertIsNone(s1_clip.state)
        self.assertTrue(s1_clip.terminated)
        self.assertFalse(s1_clip.truncated)
        self.assertEqual(s1_clip.segment_index, 1)
        self.assertEqual(s1_clip.raw_qoe, s1_raw.raw_qoe)
        self.assertAlmostEqual(s1_clip.raw_qoe, -13.3, delta=FLOAT_TOL)
        self.assertAlmostEqual(s1_raw.reward, -13.3, delta=FLOAT_TOL)
        self.assertEqual(s1_clip.reward, -10.0)
        self.assertEqual(env_clip.result(), env_raw.result())
        self.assertAlmostEqual(env_clip.result().qoe.total_qoe, -13.3, delta=FLOAT_TOL)

        # Positive clipping: first segment at 4300 kbps has raw_qoe = ln(4300/300) > 2.6.
        env_pos = RLABREnvironment([4.0], [([125_000] * 6, 2)], clip_abs=1.5)
        sp = env_pos.step(5)
        self.assertEqual(sp.reward, 1.5)
        assert sp.raw_qoe is not None
        self.assertGreater(sp.raw_qoe, 2.6)
        self.assertAlmostEqual(
            env_pos.result().qoe.total_qoe, sp.raw_qoe, delta=FLOAT_TOL
        )

    # ------------------------------------------------------------------
    # 5. Causality / no future lookahead
    # ------------------------------------------------------------------

    def test_no_future_lookahead_from_trace_suffix_or_future_manifest(self) -> None:
        segments = [
            ([125_000] * 6, 2),
            ([250_000] * 6, 2),
            ([500_000] * 6, 2),
        ]
        env_a = RLABREnvironment([2, 4, 2, 0, 0, 0, 0], segments)
        env_b = RLABREnvironment([2, 4, 2, 100, 100, 100, 100, 100, 100], segments)

        self.assertEqual(env_a.state, env_b.state)
        for action in (1, 3):
            self.assertEqual(env_a.step(action), env_b.step(action))
            self.assertEqual(env_a.state, env_b.state)

        # Unselected representation sizes and durations of segments strictly after the next.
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
            ([9_999_999] * 6, 1),  # different duration at index 3
        ]
        m_a = RLABREnvironment(rates, segs_a)
        m_b = RLABREnvironment(rates, segs_b)
        self.assertEqual(m_a.state, m_b.state)
        self.assertEqual(m_a.step(0), m_b.step(0))
        self.assertEqual(m_a.step(1), m_b.step(1))

    # ------------------------------------------------------------------
    # 6. TraceExhausted: start, middle, and during active buffer wait
    # ------------------------------------------------------------------

    def test_trace_exhausted_at_start_middle_and_during_wait(self) -> None:
        # Case A: Exhaustion on the very first segment (index 0).
        env_start = RLABREnvironment(
            [1.0],
            [([0, 200_000, 200_000, 200_000, 200_000, 200_000], 2)],
        )
        t0 = env_start.step(1)
        self.assertEqual(
            t0,
            RLStep(
                state=None,
                reward=None,
                raw_qoe=None,
                terminated=False,
                truncated=True,
                segment_index=0,
            ),
        )
        self.assertIsNone(env_start.state)
        # Locked until reset — no retry even with 0-byte action 0, and no result().
        with self.assertRaises(RuntimeError):
            env_start.step(0)
        with self.assertRaises(RuntimeError):
            env_start.step(-1)
        with self.assertRaises(RuntimeError):
            env_start.result()

        # Case B: Exhaustion mid-episode (index 1 of 3).
        env_mid = RLABREnvironment(
            [1.0, 1.0],
            [
                ([125_000] * 6, 2),
                ([125_000, 0, 0, 0, 0, 500_000], 2),
                ([125_000] * 6, 2),
            ],
        )
        s0 = env_mid.step(0)
        self.assertFalse(s0.terminated)
        self.assertFalse(s0.truncated)
        self.assertEqual(s0.segment_index, 0)

        t1 = env_mid.step(5)
        self.assertEqual(
            t1,
            RLStep(
                state=None,
                reward=None,
                raw_qoe=None,
                terminated=False,
                truncated=True,
                segment_index=1,
            ),
        )
        self.assertIsNone(env_mid.state)
        with self.assertRaises(RuntimeError):
            env_mid.step(0)
        with self.assertRaises(RuntimeError):
            env_mid.result()

        # Case C: Exhaustion during buffer wait (even when next segment is 0 bytes!).
        # Step 0 finishes at t=1 with buffer=4; step 1 needs wait = 4+4-5 = 3 s -> request=4 > 2.
        env_wait = RLABREnvironment(
            [2, 2],
            [([250_000] * 6, 4), ([0] * 6, 4)],
            capacity_s=5,
        )
        w0 = env_wait.step(0)
        self.assertFalse(w0.terminated)
        self.assertFalse(w0.truncated)
        w1 = env_wait.step(0)
        self.assertEqual(
            w1,
            RLStep(
                state=None,
                reward=None,
                raw_qoe=None,
                terminated=False,
                truncated=True,
                segment_index=1,
            ),
        )
        self.assertIsNone(env_wait.state)
        with self.assertRaises(RuntimeError):
            env_wait.step(0)
        with self.assertRaises(RuntimeError):
            env_wait.result()

    # ------------------------------------------------------------------
    # 7. Reset lifecycle & input immutability
    # ------------------------------------------------------------------

    def test_reset_from_mid_terminated_and_truncated_and_input_immutability(
        self,
    ) -> None:
        rates = [2.0, 2.0, 2.0]
        row0 = [125_000, 125_000, 125_000, 125_000, 125_000, 9_000_000]
        row1 = [125_000, 125_000, 125_000, 125_000, 125_000, 9_000_000]
        segments = [[row0, 2], [row1, 3]]

        env = RLABREnvironment(rates, segments, start_s=Fraction(1, 2), capacity_s=10)
        init_state = env.state

        # Mutate caller lists after construction.
        rates[0] = 0.0
        rates.append(99.0)
        row0[0] = 99_999_999
        segments.append([[0] * 6, 1])

        # Mid-episode reset restores initial state.
        env.step(2)
        self.assertNotEqual(env.state, init_state)
        self.assertEqual(env.reset(), init_state)
        self.assertEqual(env.state, init_state)

        # Truncation followed by reset unlocks stepping cleanly.
        trunc = env.step(5)
        self.assertTrue(trunc.truncated)
        self.assertEqual(trunc.segment_index, 0)
        self.assertIsNone(env.state)
        self.assertEqual(env.reset(), init_state)
        self.assertEqual(env.state, init_state)

        # Complete episode, inspect result, verify terminal lock, then reset and replay.
        st0 = env.step(4)
        st1 = env.step(3)
        self.assertTrue(st1.terminated)
        self.assertFalse(st1.truncated)
        self.assertIsNone(env.state)
        ep1 = env.result()
        self.assertEqual(env.result(), ep1)
        self.assertEqual(ep1.playback.steps[0].request_s, Fraction(1, 2))
        self.assertEqual(ep1.bitrates_kbps, (2850, 1850))

        with self.assertRaises(RuntimeError):
            env.step(0)
        with self.assertRaises(RuntimeError):
            env.step(-1)
        self.assertIsNone(env.state)

        # Reset after completion clears result() and preserves previous EpisodeResult.
        self.assertEqual(env.reset(), init_state)
        with self.assertRaises(RuntimeError):
            env.result()
        self.assertEqual(env.step(4), st0)
        self.assertEqual(env.step(3), st1)
        self.assertEqual(env.result(), ep1)

    # ------------------------------------------------------------------
    # 8. Error handling: constructor, bad actions, S03 underflow, early result
    # ------------------------------------------------------------------

    def test_invalid_actions_and_non_exhaustion_errors_preserve_state(self) -> None:
        env = RLABREnvironment([2.0, 2.0], [([125_000] * 6, 2), ([125_000] * 6, 2)])
        with self.assertRaises(RuntimeError):
            env.result()

        s0 = env.step(1)
        state_before = env.state
        self.assertEqual(state_before, s0.state)

        for bad_action in (-1, 6, True, False, 0.0, 300, "0", None):
            with self.subTest(bad_action=repr(bad_action)):
                with self.assertRaises(ValueError):
                    env.step(bad_action)  # type: ignore[arg-type]
                self.assertEqual(env.state, state_before)

        # Episode stays active and finishes cleanly after bad actions.
        s1 = env.step(2)
        self.assertTrue(s1.terminated)
        self.assertFalse(s1.truncated)
        self.assertEqual(s1.segment_index, 1)
        self.assertEqual(env.result().bitrates_kbps, (750, 1200))

        # S03 underflow ValueError (stall = 10^-325 s) must propagate, NOT truncate.
        tiny = Fraction(1, 10**325)
        env_u = RLABREnvironment(
            [1, 1],
            [
                ([125_000] * 6, Fraction(1) - tiny),
                ([125_000, 0, 0, 0, 0, 0], 1),
            ],
        )
        env_u.step(0)
        state_u = env_u.state
        with self.assertRaises(ValueError):
            env_u.step(0)
        self.assertEqual(env_u.state, state_u)
        with self.assertRaises(RuntimeError):
            env_u.result()
        done_u = env_u.step(1)
        self.assertTrue(done_u.terminated)
        self.assertEqual(env_u.result().bitrates_kbps, (300, 750))

    def test_constructor_and_encode_state_validation(self) -> None:
        valid_rates = [2.0, 2.0]
        valid_segs = [([125_000] * 6, 2)]

        with self.assertRaises(ValueError):
            RLABREnvironment([], valid_segs)
        with self.assertRaises(ValueError):
            RLABREnvironment(valid_rates, [])
        with self.assertRaises(ValueError):
            RLABREnvironment(valid_rates, valid_segs, start_s=-1)
        with self.assertRaises(ValueError):
            RLABREnvironment(valid_rates, valid_segs, capacity_s=0)
        with self.assertRaises(ValueError):
            RLABREnvironment(valid_rates, valid_segs, clip_abs=0)
        with self.assertRaises(ValueError):
            RLABREnvironment(valid_rates, [([125_000] * 5, 2)])
        with self.assertRaises(ValueError):
            encode_state("not an observation", 30)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
