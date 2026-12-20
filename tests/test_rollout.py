"""Independent specification tests for S05 rollout execution."""

from decimal import Decimal, localcontext
from fractions import Fraction
import math
import unittest

from ml.agents.baselines import FixedPolicy, LinearBufferPolicy, ThroughputPolicy
from ml.environments.abr import ABREnvironment, BITRATES_KBPS, EpisodeResult, Observation
from ml.environments.playback import PlaybackStep
from ml.environments.trace_clock import TraceExhausted
from ml.evaluation.rollout import run_policy


def decimal_qoe_oracle(
    bitrates_kbps: tuple[int, ...],
    stalls_s: tuple[Fraction, ...],
) -> tuple[float, float, int]:
    """Compute (total_qoe, mean_qoe, switch_count) independently using 70-digit Decimal."""
    with localcontext() as ctx:
        ctx.prec = 70
        raw_rewards = []
        switch_count = 0
        prev_kbps = None
        for kbps, stall in zip(bitrates_kbps, stalls_s):
            quality = (Decimal(kbps) / Decimal(300)).ln()
            if prev_kbps is None:
                switch_pen = Decimal(0)
            else:
                prev_quality = (Decimal(prev_kbps) / Decimal(300)).ln()
                switch_pen = abs(quality - prev_quality)
                if kbps != prev_kbps:
                    switch_count += 1
            stall_exact = Fraction(133, 50) * stall
            stall_pen = Decimal(stall_exact.numerator) / Decimal(stall_exact.denominator)
            raw_rewards.append(float((quality - switch_pen) - stall_pen))
            prev_kbps = kbps
        total_qoe = math.fsum(raw_rewards)
        mean_qoe = total_qoe / len(bitrates_kbps)
        return total_qoe, mean_qoe, switch_count


class RecordingEnvironment(ABREnvironment):
    """Subclass of ABREnvironment that records reset, step, and result calls."""

    def __init__(self, *args, **kwargs):
        self.events: list[tuple] = []
        self.last_result: EpisodeResult | None = None
        super().__init__(*args, **kwargs)
        # Clear the initial __init__ reset so tests only see rollout events.
        self.events.clear()

    def reset(self) -> Observation:
        obs = super().reset()
        self.events.append(("env_reset", obs))
        return obs

    def step(self, action: int):
        self.events.append(("env_step", action))
        step_result = super().step(action)
        self.events.append(("env_step_ok", action, step_result.reward, step_result.done))
        return step_result

    def result(self) -> EpisodeResult:
        res = super().result()
        self.events.append(("env_result",))
        self.last_result = res
        return res


class ScriptedPolicy:
    """Plain duck-typed policy (no base class) that records calls and returns scripted actions."""

    def __init__(self, actions, *, reset_error=None, select_error_at=None, select_error=None):
        self._actions = list(actions)
        self._reset_error = reset_error
        self._select_error_at = select_error_at
        self._select_error = select_error
        self.calls: list[tuple] = []
        self._cursor = 0

    def reset(self) -> None:
        self.calls.append(("reset",))
        if self._reset_error is not None:
            raise self._reset_error
        self._cursor = 0

    def select_action(self, *args, **kwargs):
        self.calls.append(("select_action", args, kwargs))
        if self._select_error_at is not None and self._cursor == self._select_error_at:
            raise self._select_error
        action = self._actions[self._cursor]
        self._cursor += 1
        return action


class ObservingWrapperPolicy:
    """Duck-typed wrapper that records Observations and actions around another policy."""

    def __init__(self, inner):
        self._inner = inner
        self.observations: list[Observation] = []
        self.actions: list[int] = []
        self.reset_count = 0

    def reset(self) -> None:
        self.reset_count += 1
        self.observations.clear()
        self.actions.clear()
        self._inner.reset()

    def select_action(self, observation: Observation) -> int:
        self.observations.append(observation)
        action = self._inner.select_action(observation)
        self.actions.append(action)
        return action


class TestRolloutContract(unittest.TestCase):
    """Independent specification tests for ml.evaluation.rollout.run_policy."""

    def test_recording_policy_protocol_and_dirty_state_reset(self) -> None:
        segments = [
            ([125_000, 250_000, 375_000, 500_000, 625_000, 750_000], 4),
            ([125_000, 250_000, 375_000, 500_000, 625_000, 750_000], 4),
            ([125_000, 250_000, 375_000, 500_000, 625_000, 750_000], 4),
        ]
        env = RecordingEnvironment([4, 4, 4, 4], segments)
        policy = ScriptedPolicy([2, 0, 5])

        # Dirty both env (partial step) and policy (advanced cursor) before run_policy.
        env.step(4)
        policy._cursor = 2
        env.events.clear()
        policy.calls.clear()

        episode = run_policy(env, policy)

        # Returns the exact EpisodeResult object produced by env.result().
        self.assertIsInstance(episode, EpisodeResult)
        self.assertIs(episode, env.last_result)
        self.assertIsNone(env.observation)
        self.assertEqual(episode.bitrates_kbps, (1200, 300, 4300))

        # Policy received exactly one reset() and one select_action(obs) per segment.
        self.assertEqual(len(policy.calls), 4)
        self.assertEqual(policy.calls[0], ("reset",))
        for idx in range(3):
            kind, args, kwargs = policy.calls[idx + 1]
            self.assertEqual(kind, "select_action")
            self.assertEqual(len(args), 1)
            self.assertEqual(kwargs, {})
            self.assertIsInstance(args[0], Observation)
            self.assertEqual(args[0].segment_index, idx)
            self.assertEqual(args[0].remaining_segments, 3 - idx)

        # Environment received exactly one reset(), three steps with exact actions, one result().
        env_reset_events = [e for e in env.events if e[0] == "env_reset"]
        env_step_events = [e for e in env.events if e[0] == "env_step"]
        env_result_events = [e for e in env.events if e[0] == "env_result"]
        self.assertEqual(len(env_reset_events), 1)
        self.assertEqual(env_step_events, [("env_step", 2), ("env_step", 0), ("env_step", 5)])
        self.assertEqual(len(env_result_events), 1)
        # First observation passed to policy equals the observation returned by env.reset().
        self.assertEqual(policy.calls[1][1][0], env_reset_events[0][1])

        # Running again after env is already completed (done=True) resets cleanly.
        env.events.clear()
        policy.calls.clear()
        episode_again = run_policy(env, policy)
        self.assertEqual(episode_again, episode)
        self.assertEqual([e[0] for e in env.events if e[0] == "env_reset"], ["env_reset"])
        self.assertEqual([c[0] for c in policy.calls], ["reset", "select_action", "select_action", "select_action"])

    def test_hand_calculated_action_dependent_episode_all_three_baselines(self) -> None:
        # Shared trace, video (action-dependent sizes), non-zero offset, proactive waits,
        # outage, stall, throughput eviction, and buffer-before-wait semantics.
        rates = [2, 4, 0, 2, 1] + [12] * 8
        segments = [
            ([125_000, 250_000, 375_000, 500_000, 750_000, 1_000_000], 4),
            ([125_000, 250_000, 500_000, 750_000, 1_000_000, 1_500_000], 3),
            ([0, 125_000, 500_000, 625_000, 750_000, 1_000_000], 4),
            ([125_000, 250_000, 375_000, 500_000, 625_000, 1_000_000], 3),
        ]
        env = ABREnvironment(rates, segments, start_s=Fraction(1, 2), capacity_s=6)

        # 1) ThroughputPolicy(window=2, safety=4/5):
        #    Seg 0: no samples -> action 0 (300), 125k B in [1/2, 1) -> tp=2, buf=4
        #    Seg 1: [2] -> 1600 kbps -> action 2 (1200), 500k B, wait=1, req=2, finish=61/12,
        #           stall=1/12, buf=3, tp=48/37
        #    Seg 2: [2, 48/37] -> H=96/61 -> 1259.016 kbps -> action 2 (1200), 500k B,
        #           wait=1, req=73/12, finish=77/12, stall=0, buf=17/3, tp=12
        #    Seg 3: [48/37, 12] (2 evicted!) -> H=96/41 -> 1873.17 kbps -> action 3 (1850),
        #           500k B, wait=8/3, req=109/12, finish=113/12, stall=0, buf=17/3
        tp_episode = run_policy(env, ThroughputPolicy(window=2, safety=Fraction(4, 5)))
        self.assertEqual(tp_episode.bitrates_kbps, (300, 1200, 1200, 1850))
        self.assertEqual(
            tp_episode.playback.steps,
            (
                PlaybackStep(Fraction(0), Fraction(1, 2), Fraction(1), Fraction(4), Fraction(0)),
                PlaybackStep(Fraction(1), Fraction(2), Fraction(61, 12), Fraction(3), Fraction(1, 12)),
                PlaybackStep(Fraction(1), Fraction(73, 12), Fraction(77, 12), Fraction(17, 3), Fraction(0)),
                PlaybackStep(Fraction(8, 3), Fraction(109, 12), Fraction(113, 12), Fraction(17, 3), Fraction(0)),
            ),
        )
        self.assertEqual(tp_episode.playback.startup_s, Fraction(1, 2))
        self.assertEqual(tp_episode.playback.rebuffer_s, Fraction(1, 12))
        self.assertEqual(tp_episode.playback.stall_count, 1)
        self.assertEqual(tp_episode.playback.wait_s, Fraction(14, 3))
        self.assertEqual(tp_episode.playback.end_s, Fraction(181, 12))
        self.assertEqual(tp_episode.qoe.rebuffer_ratio, Fraction(1, 169))
        exp_total, exp_mean, exp_switches = decimal_qoe_oracle(
            (300, 1200, 1200, 1850),
            (Fraction(0), Fraction(1, 12), Fraction(0), Fraction(0)),
        )
        self.assertEqual(tp_episode.qoe.switch_count, exp_switches)
        self.assertAlmostEqual(tp_episode.qoe.total_qoe, exp_total, delta=1e-12)
        self.assertAlmostEqual(tp_episode.qoe.mean_qoe, exp_mean, delta=1e-12)

        # 2) LinearBufferPolicy(low_s=2, high_s=5):
        #    Seg 0: B=0 -> action 0 (300), finish=1, buf=4
        #    Seg 1: B=4 (before wait=1!) -> budget=8900/3 -> action 4 (2850), 1_000_000 B,
        #           wait=1, req=2, finish=65/12, stall=5/12, buf=3
        #    Seg 2: B=3 -> budget=4900/3 -> action 2 (1200), 500_000 B,
        #           wait=1, req=77/12, finish=27/4, stall=0, buf=17/3
        #    Seg 3: B=17/3 >= 5 -> action 5 (4300), 1_000_000 B,
        #           wait=8/3, req=113/12, finish=121/12, stall=0, buf=16/3
        buf_episode = run_policy(env, LinearBufferPolicy(low_s=2, high_s=5))
        self.assertEqual(buf_episode.bitrates_kbps, (300, 2850, 1200, 4300))
        self.assertEqual(
            buf_episode.playback.steps,
            (
                PlaybackStep(Fraction(0), Fraction(1, 2), Fraction(1), Fraction(4), Fraction(0)),
                PlaybackStep(Fraction(1), Fraction(2), Fraction(65, 12), Fraction(3), Fraction(5, 12)),
                PlaybackStep(Fraction(1), Fraction(77, 12), Fraction(27, 4), Fraction(17, 3), Fraction(0)),
                PlaybackStep(Fraction(8, 3), Fraction(113, 12), Fraction(121, 12), Fraction(16, 3), Fraction(0)),
            ),
        )
        self.assertEqual(buf_episode.playback.startup_s, Fraction(1, 2))
        self.assertEqual(buf_episode.playback.rebuffer_s, Fraction(5, 12))
        self.assertEqual(buf_episode.playback.stall_count, 1)
        self.assertEqual(buf_episode.playback.wait_s, Fraction(14, 3))
        self.assertEqual(buf_episode.playback.end_s, Fraction(185, 12))
        self.assertEqual(buf_episode.qoe.rebuffer_ratio, Fraction(5, 173))
        exp_total, exp_mean, exp_switches = decimal_qoe_oracle(
            (300, 2850, 1200, 4300),
            (Fraction(0), Fraction(5, 12), Fraction(0), Fraction(0)),
        )
        self.assertEqual(buf_episode.qoe.switch_count, exp_switches)
        self.assertAlmostEqual(buf_episode.qoe.total_qoe, exp_total, delta=1e-12)
        self.assertAlmostEqual(buf_episode.qoe.mean_qoe, exp_mean, delta=1e-12)

        # 3) FixedPolicy(action=1):
        #    Always selects 750 kbps -> sizes 250k, 250k, 125k, 250k.
        fixed_episode = run_policy(env, FixedPolicy(action=1))
        self.assertEqual(fixed_episode.bitrates_kbps, (750, 750, 750, 750))
        self.assertEqual(
            fixed_episode.playback.steps,
            (
                PlaybackStep(Fraction(0), Fraction(1, 2), Fraction(5, 4), Fraction(4), Fraction(0)),
                PlaybackStep(Fraction(1), Fraction(9, 4), Fraction(4), Fraction(17, 4), Fraction(0)),
                PlaybackStep(Fraction(9, 4), Fraction(25, 4), Fraction(19, 3), Fraction(71, 12), Fraction(0)),
                PlaybackStep(Fraction(35, 12), Fraction(37, 4), Fraction(113, 12), Fraction(35, 6), Fraction(0)),
            ),
        )
        self.assertEqual(fixed_episode.playback.startup_s, Fraction(3, 4))
        self.assertEqual(fixed_episode.playback.rebuffer_s, Fraction(0))
        self.assertEqual(fixed_episode.playback.stall_count, 0)
        self.assertEqual(fixed_episode.playback.wait_s, Fraction(37, 6))
        self.assertEqual(fixed_episode.playback.end_s, Fraction(61, 4))
        self.assertEqual(fixed_episode.qoe.rebuffer_ratio, Fraction(0))

        # 4) Default LinearBufferPolicy(low_s=5, high_s=20) is NOT scaled by capacity_s=6:
        #    Buffer never exceeds 6 s, so budget stays <= 300 + 4000/15 = 566.67 kbps -> always 0.
        default_buf_episode = run_policy(env, LinearBufferPolicy())
        self.assertEqual(default_buf_episode.bitrates_kbps, (300, 300, 300, 300))

    def test_zero_byte_segments_preserve_throughput_history_in_rollout(self) -> None:
        # Case A: segment 0 is 0 bytes -> obs1.last_throughput_mbps is None -> seg 1 still picks 0.
        # Then seg 1 downloads 125k B at 4 Mbps -> tp = 4 -> budget = 3200 -> seg 2 picks 4 (2850).
        env_zero_first = ABREnvironment(
            [4, 4, 4, 4],
            [
                ([0] * 6, 4),
                ([125_000] * 6, 4),
                ([125_000] * 6, 4),
            ],
        )
        ep_a = run_policy(env_zero_first, ThroughputPolicy(window=2, safety=Fraction(4, 5)))
        self.assertEqual(ep_a.bitrates_kbps, (300, 300, 2850))

        # Case B: segment 0 downloads at 4 Mbps (tp=4), segment 1 is 0 bytes (tp=None).
        # With window=1, 0-byte segment 1 MUST NOT evict the 4 Mbps sample from segment 0!
        env_zero_middle = ABREnvironment(
            [4, 4, 4, 4],
            [
                ([125_000] * 6, 4),
                ([0] * 6, 4),
                ([125_000] * 6, 4),
            ],
        )
        ep_b = run_policy(env_zero_middle, ThroughputPolicy(window=1, safety=Fraction(4, 5)))
        self.assertEqual(ep_b.bitrates_kbps, (300, 2850, 2850))

    def test_causality_same_prefix_different_future_trace_and_sizes(self) -> None:
        # Full-episode causality: downloads complete within [0, 3), suffixes [0, 0] vs [100]*5 differ.
        video = [
            ([125_000, 250_000, 250_000, 250_000, 250_000, 250_000], 4),
            ([125_000, 250_000, 375_000, 375_000, 375_000, 375_000], 4),
            ([125_000, 125_000, 250_000, 250_000, 250_000, 250_000], 4),
        ]
        env_a = ABREnvironment([2, 4, 4, 0, 0], video)
        env_b = ABREnvironment([2, 4, 4, 100, 100, 100, 100, 100], video)

        for policy_factory in (
            lambda: FixedPolicy(action=2),
            lambda: ThroughputPolicy(window=2, safety=Fraction(4, 5)),
            lambda: LinearBufferPolicy(low_s=2, high_s=10),
        ):
            with self.subTest(policy=policy_factory()):
                res_a = run_policy(env_a, policy_factory())
                res_b = run_policy(env_b, policy_factory())
                self.assertEqual(res_a, res_b)

        # Mid-episode prefix causality: seg 0 and seg 1 finish in [0, 2), seg 2 hits divergent suffix.
        video_1 = [
            ([125_000] * 6, 4),
            ([125_000] * 6, 4),
            ([125_000] * 6, 4),
        ]
        video_2 = [
            ([125_000, 999_999, 999_999, 999_999, 999_999, 999_999], 4),
            ([125_000, 125_000, 125_000, 999_999, 999_999, 999_999], 4),
            ([500_000] * 6, 4),
        ]
        env_prefix_1 = ABREnvironment([2, 2, 0, 0, 4, 4], video_1)
        env_prefix_2 = ABREnvironment([2, 2, 100, 100], video_2)

        for make_inner in (
            lambda: ThroughputPolicy(window=3, safety=Fraction(4, 5)),
            lambda: LinearBufferPolicy(low_s=2, high_s=8),
        ):
            p1 = ObservingWrapperPolicy(make_inner())
            p2 = ObservingWrapperPolicy(make_inner())
            run_policy(env_prefix_1, p1)
            run_policy(env_prefix_2, p2)
            # First two observations and first two actions are identical before hitting the suffix.
            self.assertEqual(p1.observations[:2], p2.observations[:2])
            self.assertEqual(p1.actions[:2], p2.actions[:2])

    def test_clipping_does_not_change_decisions_or_reported_qoe(self) -> None:
        rates = [1, 0, 0, 0, 0, 0, 1, 4, 4, 4]
        segments = [
            ([125_000, 125_000, 125_000, 125_000, 125_000, 125_000], 1),
            ([125_000, 125_000, 250_000, 250_000, 250_000, 250_000], 2),
            ([125_000, 250_000, 250_000, 250_000, 250_000, 250_000], 4),
        ]
        env_unclipped = RecordingEnvironment(rates, segments, clip_abs=None)
        env_clip_10 = RecordingEnvironment(rates, segments, clip_abs=10)
        env_clip_half = RecordingEnvironment(rates, segments, clip_abs=0.5)

        for policy_factory in (
            lambda: FixedPolicy(action=0),
            lambda: ThroughputPolicy(),
            lambda: LinearBufferPolicy(low_s=1, high_s=5),
        ):
            with self.subTest(policy=policy_factory()):
                res_raw = run_policy(env_unclipped, policy_factory())
                res_c10 = run_policy(env_clip_10, policy_factory())
                res_c05 = run_policy(env_clip_half, policy_factory())
                self.assertEqual(res_c10, res_raw)
                self.assertEqual(res_c05, res_raw)
                # Confirm clipping actually triggered on the 0.5-clipped environment.
                step_rewards = [e[2] for e in env_clip_half.events if e[0] == "env_step_ok"]
                self.assertIn(-0.5, step_rewards)
                self.assertLess(res_raw.qoe.total_qoe, -10.0)

    def test_repeated_runs_do_not_leak_history_between_episodes(self) -> None:
        fast_env = ABREnvironment(
            [20, 20, 20],
            [([125_000] * 6, 4), ([125_000] * 6, 4)],
        )
        zero_start_env = ABREnvironment(
            [2, 2, 2],
            [([0] * 6, 4), ([125_000] * 6, 4)],
        )
        policy = ThroughputPolicy(window=5, safety=Fraction(4, 5))

        ep_fast_1 = run_policy(fast_env, policy)
        self.assertEqual(ep_fast_1.bitrates_kbps, (300, 4300))

        # Reusing the same policy on zero_start_env MUST clear the 20 Mbps sample.
        ep_zero = run_policy(zero_start_env, policy)
        self.assertEqual(ep_zero.bitrates_kbps, (300, 300))

        # Re-running fast_env produces an identical result without mutating ep_fast_1.
        ep_fast_2 = run_policy(fast_env, policy)
        self.assertEqual(ep_fast_2, ep_fast_1)
        self.assertEqual(ep_fast_1.bitrates_kbps, (300, 4300))

    def test_trace_exhausted_propagates_without_retry_or_fallback(self) -> None:
        # Case A: TraceExhausted mid-episode during download (1 byte past capacity of [2, 0]).
        # Seg 0 downloads 125_000 B in [0, 1/2), leaving 125_000 B in [1/2, 1) and 0 B in [1, 2).
        # Seg 1 requests 125_001 B -> TraceExhausted on segment 1.
        env_mid = RecordingEnvironment(
            [2, 0],
            [([125_000] * 6, 4), ([125_001] * 6, 4)],
        )
        for policy in (
            FixedPolicy(action=4),
            ThroughputPolicy(),
            LinearBufferPolicy(low_s=1, high_s=5),
        ):
            wrapper = ObservingWrapperPolicy(policy)
            env_mid.events.clear()
            with self.subTest(case="mid_download", policy=policy):
                with self.assertRaises(TraceExhausted):
                    run_policy(env_mid, wrapper)
                self.assertEqual(wrapper.reset_count, 1)
                # Seg 0 succeeded, seg 1 attempted once and failed -> NO retry/downgrade.
                self.assertEqual(len(wrapper.observations), 2)
                self.assertEqual(len(wrapper.actions), 2)
                self.assertEqual(len([e for e in env_mid.events if e[0] == "env_step"]), 2)
                self.assertEqual([e for e in env_mid.events if e[0] == "env_result"], [])
                self.assertIsNotNone(env_mid.observation)
                self.assertEqual(env_mid.observation.segment_index, 1)

        # Case B: TraceExhausted during proactive wait (wait pushes request past trace end).
        # Seg 0: 125k B in [0, 1/2), buf=4, capacity=5.
        # Seg 1: dur=4 -> wait = 4 + 4 - 5 = 3 s -> req = 1/2 + 3 = 7/2 > len(rates) = 2!
        env_wait = RecordingEnvironment(
            [2, 2],
            [([125_000] * 6, 4), ([0] * 6, 4)],
            capacity_s=5,
        )
        wait_policy = ObservingWrapperPolicy(ThroughputPolicy())
        with self.assertRaises(TraceExhausted):
            run_policy(env_wait, wait_policy)
        self.assertEqual(len(wait_policy.actions), 2)
        self.assertEqual([e for e in env_wait.events if e[0] == "env_result"], [])
        self.assertEqual(env_wait.observation.segment_index, 1)

        # Case C: TraceExhausted on segment 0 (first step).
        env_first = RecordingEnvironment([0], [([125_000] * 6, 4)])
        first_policy = ObservingWrapperPolicy(ThroughputPolicy())
        with self.assertRaises(TraceExhausted):
            run_policy(env_first, first_policy)
        self.assertEqual(len(first_policy.actions), 1)
        self.assertEqual([e for e in env_first.events if e[0] == "env_result"], [])
        self.assertEqual(env_first.observation.segment_index, 0)

        # Recovery: after TraceExhausted, the same policy runs cleanly on a valid env.
        good_env = ABREnvironment([4, 4], [([125_000] * 6, 4), ([125_000] * 6, 4)])
        recovered = run_policy(good_env, wait_policy._inner)
        self.assertEqual(recovered.bitrates_kbps, (300, 2850))

    def test_policy_and_environment_errors_propagate_without_retry(self) -> None:
        base_segments = [([125_000] * 6, 4), ([125_000] * 6, 4)]

        # 1) Policy raises error in reset().
        env = RecordingEnvironment([4, 4], base_segments)
        bad_reset = ScriptedPolicy([0, 0], reset_error=RuntimeError("reset boom"))
        with self.assertRaisesRegex(RuntimeError, "reset boom"):
            run_policy(env, bad_reset)
        self.assertEqual(bad_reset.calls, [("reset",)])
        self.assertEqual([e for e in env.events if e[0] == "env_step"], [])
        self.assertEqual([e for e in env.events if e[0] == "env_result"], [])

        # 2) Policy raises error in select_action() on segment 1.
        env = RecordingEnvironment([4, 4], base_segments)
        bad_select = ScriptedPolicy(
            [0, 0],
            select_error_at=1,
            select_error=RuntimeError("select boom"),
        )
        with self.assertRaisesRegex(RuntimeError, "select boom"):
            run_policy(env, bad_select)
        self.assertEqual(len([c for c in bad_select.calls if c[0] == "select_action"]), 2)
        self.assertEqual([e for e in env.events if e[0] == "env_step"], [("env_step", 0)])
        self.assertEqual([e for e in env.events if e[0] == "env_result"], [])

        # 3) Policy returns invalid actions -> ABREnvironment.step raises ValueError, no retry.
        for bad_action in (-1, 6, True, False, 300, 1.0, None):
            with self.subTest(bad_action=bad_action):
                env = RecordingEnvironment([4, 4], base_segments)
                bad_action_policy = ScriptedPolicy([0, bad_action])
                with self.assertRaises(ValueError):
                    run_policy(env, bad_action_policy)
                self.assertEqual(len([e for e in env.events if e[0] == "env_step"]), 2)
                self.assertEqual([e for e in env.events if e[0] == "env_result"], [])
                self.assertEqual(env.observation.segment_index, 1)

        # 4) S03 scoring ValueError during step (stall penalty underflow at 10^-325 s).
        tiny = Fraction(1, 10**325)
        env_underflow = RecordingEnvironment(
            [1, 1],
            [([125_000] * 6, Fraction(1) - tiny), ([125_000] * 6, Fraction(1))],
        )
        policy_underflow = ObservingWrapperPolicy(FixedPolicy(action=0))
        with self.assertRaises(ValueError):
            run_policy(env_underflow, policy_underflow)
        self.assertEqual(len(policy_underflow.actions), 2)
        self.assertEqual([e for e in env_underflow.events if e[0] == "env_result"], [])
        self.assertEqual(env_underflow.observation.segment_index, 1)


if __name__ == "__main__":
    unittest.main()
