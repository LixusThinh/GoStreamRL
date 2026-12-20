"""Independent specification tests for NominalBolaPolicy."""

from dataclasses import dataclass
from decimal import (
    Clamped,
    Decimal,
    Inexact,
    Overflow,
    ROUND_DOWN,
    ROUND_HALF_EVEN,
    Rounded,
    Underflow,
    getcontext,
    localcontext,
    setcontext,
)
from fractions import Fraction
import importlib
import inspect
import math
from types import SimpleNamespace
import unittest

import ml.agents.bola as bola_module
from ml.agents.baselines import LinearBufferPolicy
from ml.agents.bola import NominalBolaPolicy
from ml.environments.abr import ABREnvironment, BITRATES_KBPS, Observation
from ml.environments.playback import PlaybackStep, simulate_playback
from ml.environments.trace_clock import TraceExhausted
from ml.evaluation.qoe import evaluate_qoe
from ml.evaluation.rollout import run_policy


_GAMMA_P = Fraction(5)
_BASE_KBPS = BITRATES_KBPS[0]


def _oracle_utilities() -> tuple[Fraction, ...]:
    """Compute u_m = ln(R_m / 300) using 60-digit half-even Decimal, then Fraction."""
    with localcontext() as ctx:
        ctx.prec = 60
        ctx.rounding = ROUND_HALF_EVEN
        base = Decimal(_BASE_KBPS)
        return tuple(Fraction((Decimal(r) / base).ln()) for r in BITRATES_KBPS)


_ORACLE_U = _oracle_utilities()


def _to_target_fraction(target_s: int | float | Fraction) -> Fraction:
    if isinstance(target_s, float):
        return Fraction(str(target_s))
    return Fraction(target_s)


def _oracle_v(target_s: int | float | Fraction) -> Fraction:
    return _to_target_fraction(target_s) / (_GAMMA_P + _ORACLE_U[-1])


def _oracle_scores(
    buffer_s: Fraction, target_s: int | float | Fraction = 26
) -> tuple[Fraction, ...]:
    v = _oracle_v(target_s)
    return tuple(
        (v * (u + _GAMMA_P) - buffer_s) / bitrate
        for u, bitrate in zip(_ORACLE_U, BITRATES_KBPS)
    )


def _oracle_action(buffer_s: Fraction, target_s: int | float | Fraction = 26) -> int:
    scores = _oracle_scores(buffer_s, target_s)
    best_index = 0
    best_score = scores[0]
    for index in range(1, len(scores)):
        if scores[index] > best_score:
            best_score = scores[index]
            best_index = index
    return best_index


def _oracle_crossovers(target_s: int | float | Fraction = 26) -> tuple[Fraction, ...]:
    """Exact buffer thresholds B_{k, k+1} where score(k, B) == score(k+1, B)."""
    v = _oracle_v(target_s)
    thresholds = []
    for k in range(len(BITRATES_KBPS) - 1):
        r_lo = BITRATES_KBPS[k]
        r_hi = BITRATES_KBPS[k + 1]
        u_lo = _ORACLE_U[k]
        u_hi = _ORACLE_U[k + 1]
        threshold = v * (r_hi * (u_lo + _GAMMA_P) - r_lo * (u_hi + _GAMMA_P)) / (r_hi - r_lo)
        thresholds.append(threshold)
    return tuple(thresholds)


def _oracle_qoe_totals(
    bitrates_kbps: tuple[int, ...], stalls_s: tuple[Fraction, ...]
) -> tuple[float, float]:
    """Independent 70-digit Decimal QoE oracle matching the S03 formula."""
    with localcontext() as ctx:
        ctx.prec = 70
        ctx.rounding = ROUND_HALF_EVEN
        base = Decimal(_BASE_KBPS)
        pen_per_s = Decimal("2.66")
        raw_steps: list[float] = []
        prev_u: Decimal | None = None
        for bitrate, stall in zip(bitrates_kbps, stalls_s):
            u = (Decimal(bitrate) / base).ln()
            switch = Decimal(0) if prev_u is None else abs(u - prev_u)
            stall_dec = Decimal(stall.numerator) / Decimal(stall.denominator)
            raw_steps.append(float(u - switch - pen_per_s * stall_dec))
            prev_u = u
        total = math.fsum(raw_steps)
        return total, total / len(raw_steps)


def _make_observation(
    buffer_s,
    *,
    segment_index: int = 0,
    remaining_segments: int = 10,
    duration_s: Fraction = Fraction(4),
    previous_kbps: int | None = None,
    last_size_bytes: int | None = None,
    last_download_s: Fraction | None = None,
    last_throughput_mbps: Fraction | None = None,
    last_stall_s: Fraction | None = None,
) -> Observation:
    return Observation(
        segment_index=segment_index,
        remaining_segments=remaining_segments,
        duration_s=duration_s,
        buffer_s=buffer_s,
        previous_kbps=previous_kbps,
        last_size_bytes=last_size_bytes,
        last_download_s=last_download_s,
        last_throughput_mbps=last_throughput_mbps,
        last_stall_s=last_stall_s,
    )


def _hand_worked_scenario():
    """7-segment action-dependent episode visiting all 6 bitrate levels with wait and stall."""
    rates = [4, 4, 4, 4, 4, 0, 0, 1, 0, 0, 0, 0, 0, 0, 2, 4, 4, 4, 4]
    segments = [
        ((250_000, 500_000, 750_000, 1_000_000, 1_500_000, 2_000_000), 6),
        ((100_000, 250_000, 400_000, 600_000, 900_000, 1_300_000), 2),
        ((80_000, 160_000, 200_000, 250_000, 500_000, 900_000), 2),
        ((50_000, 100_000, 150_000, 200_000, 300_000, 375_000), 4),
        ((125_000, 250_000, 400_000, 600_000, 900_000, 1_200_000), 3),
        ((100_000, 200_000, 375_000, 500_000, 750_000, 1_100_000), 2),
        ((100_000, 200_000, 300_000, 400_000, 500_000, 800_000), 2),
    ]
    return rates, segments, Fraction(1, 2), 10


class TestNominalBolaPolicy(unittest.TestCase):
    def test_signature_defaults_and_return_types(self) -> None:
        sig = inspect.signature(NominalBolaPolicy.__init__)
        params = list(sig.parameters.values())
        self.assertEqual([p.name for p in params], ["self", "target_s"])
        self.assertEqual(params[1].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertEqual(params[1].default, 26)

        with self.assertRaises(TypeError):
            NominalBolaPolicy(26)  # type: ignore[misc]

        policy = NominalBolaPolicy()
        self.assertIsNone(policy.reset())
        action = policy.select_action(_make_observation(Fraction(0)))
        self.assertIs(type(action), int)
        self.assertEqual(action, 0)
        self.assertIsNone(policy.reset())

    def test_default_examples_and_all_six_levels_at_exact_crossovers(self) -> None:
        policy = NominalBolaPolicy()

        # Explicit sanity points for default target_s = 26.
        for buf, expected in (
            (Fraction(0), 0),
            (Fraction(15), 1),
            (Fraction(19), 3),
            (Fraction(22), 5),
            (Fraction(26), 5),
        ):
            with self.subTest(example_buffer=buf):
                actual = policy.select_action(_make_observation(buf))
                self.assertIs(type(actual), int)
                self.assertEqual(actual, expected)
                self.assertEqual(actual, _oracle_action(buf, 26))

        crossovers = _oracle_crossovers(26)
        self.assertEqual(len(crossovers), 5)
        for k in range(4):
            self.assertLess(crossovers[k], crossovers[k + 1])
        self.assertGreater(crossovers[0], Fraction(0))
        self.assertLess(crossovers[-1], Fraction(26))

        seen_levels: set[int] = set()
        # Deltas span float ULP (~1e-18), 28-digit Decimal (~1e-30), and sub-60-digit (~1e-65).
        epsilons = (Fraction(1, 10**18), Fraction(1, 10**30), Fraction(1, 10**65))

        for k, threshold in enumerate(crossovers):
            scores_at_tie = _oracle_scores(threshold, 26)
            self.assertEqual(scores_at_tie[k], scores_at_tie[k + 1])
            for other in range(len(BITRATES_KBPS)):
                if other not in (k, k + 1):
                    self.assertLess(scores_at_tie[other], scores_at_tie[k])

            # Exact tie must choose the smaller index k.
            at_tie = policy.select_action(_make_observation(threshold))
            self.assertIs(type(at_tie), int)
            self.assertEqual(at_tie, k)
            seen_levels.add(at_tie)

            for eps in epsilons:
                with self.subTest(crossover=k, eps=eps):
                    below = policy.select_action(_make_observation(threshold - eps))
                    above = policy.select_action(_make_observation(threshold + eps))
                    self.assertEqual(below, k)
                    self.assertEqual(above, k + 1)
                    seen_levels.add(below)
                    seen_levels.add(above)

        self.assertEqual(seen_levels, {0, 1, 2, 3, 4, 5})

    def test_objective_properties_and_large_buffers(self) -> None:
        # At B = T, level 5 has exact score 0 and all lower levels have strictly negative score.
        for target_s in (Fraction(1), Fraction(10), Fraction(26), Fraction(13, 3)):
            scores_at_t = _oracle_scores(target_s, target_s)
            self.assertEqual(scores_at_t[5], Fraction(0))
            for m in range(5):
                self.assertLess(scores_at_t[m], Fraction(0))

            policy = NominalBolaPolicy(target_s=target_s)
            crossovers = _oracle_crossovers(target_s)
            eps = Fraction(1, 10**65)
            # Level 5 already wins strictly before B = T (from B_{4,5} onward).
            self.assertEqual(policy.select_action(_make_observation(crossovers[4] + eps)), 5)
            for large_b in (
                target_s,
                target_s + eps,
                target_s * 2,
                target_s + Fraction(10_000),
                Fraction(10**500),
            ):
                with self.subTest(target_s=target_s, large_b=large_b):
                    self.assertEqual(policy.select_action(_make_observation(large_b)), 5)

        default_policy = NominalBolaPolicy()
        self.assertEqual(default_policy.select_action(_make_observation(Fraction(1, 10**500))), 0)

    def test_custom_targets_int_fraction_and_decimal_float(self) -> None:
        base_crossovers = _oracle_crossovers(26)
        eps = Fraction(1, 10**65)

        targets = [
            1,
            10,
            100,
            Fraction(13, 3),
            Fraction(1, 10**20),
            Fraction(1, 10**500),
            10**500,
            5e-324,
            0.3,
            1.2,
            26.3,
        ]
        for target_s in targets:
            with self.subTest(target_s=target_s):
                policy = NominalBolaPolicy(target_s=target_s)
                t_exact = _to_target_fraction(target_s)
                crossovers = _oracle_crossovers(target_s)

                # Linear scaling of thresholds with T.
                for k in range(5):
                    self.assertEqual(crossovers[k], base_crossovers[k] * t_exact / 26)

                step_eps = min(eps, t_exact / Fraction(10**65))
                self.assertEqual(policy.select_action(_make_observation(Fraction(0))), 0)
                for k, threshold in enumerate(crossovers):
                    self.assertEqual(policy.select_action(_make_observation(threshold - step_eps)), k)
                    self.assertEqual(policy.select_action(_make_observation(threshold)), k)
                    self.assertEqual(policy.select_action(_make_observation(threshold + step_eps)), k + 1)
                self.assertEqual(policy.select_action(_make_observation(t_exact)), 5)

        # Explicitly verify decimal float parsing vs binary IEEE-754 float for 0.3 and 26.3.
        for float_target in (0.3, 26.3):
            policy = NominalBolaPolicy(target_s=float_target)
            dec_t = Fraction(str(float_target))
            bin_t = Fraction(float_target)
            self.assertNotEqual(dec_t, bin_t)
            c_dec = _oracle_crossovers(dec_t)[0]
            c_bin = _oracle_crossovers(bin_t)[0]
            midpoint = (c_dec + c_bin) / 2
            expected_at_mid = 0 if midpoint <= c_dec else 1
            self.assertEqual(policy.select_action(_make_observation(midpoint)), expected_at_mid)
            self.assertEqual(policy.select_action(_make_observation(c_dec)), 0)
            self.assertEqual(policy.select_action(_make_observation(c_dec + eps)), 1)

    def test_validation_rejects_invalid_target_and_observations(self) -> None:
        invalid_targets = [
            0,
            -1,
            -26,
            0.0,
            -0.0,
            -0.5,
            Fraction(0),
            Fraction(-1, 10**30),
            True,
            False,
            float("nan"),
            float("inf"),
            float("-inf"),
            Decimal("26"),
            "26",
            None,
            complex(26, 0),
            [26],
            (26,),
        ]
        for bad in invalid_targets:
            with self.subTest(bad_target=bad):
                with self.assertRaises(ValueError):
                    NominalBolaPolicy(target_s=bad)  # type: ignore[arg-type]

        policy = NominalBolaPolicy()

        @dataclass(frozen=True)
        class FakeObservation:
            buffer_s: Fraction

        non_observations = [
            None,
            0,
            Fraction(15),
            {"buffer_s": Fraction(15)},
            SimpleNamespace(buffer_s=Fraction(15)),
            FakeObservation(buffer_s=Fraction(15)),
            (0, 1, Fraction(4), Fraction(15), None, None, None, None, None),
        ]
        for bad_obs in non_observations:
            with self.subTest(bad_obs=bad_obs):
                with self.assertRaises(ValueError):
                    policy.select_action(bad_obs)  # type: ignore[arg-type]

        invalid_buffers = [
            Fraction(-1),
            -Fraction(1, 10**50),
            0,
            15,
            0.0,
            15.0,
            float("nan"),
            float("inf"),
            True,
            False,
            None,
            Decimal("15"),
            "15",
        ]
        for bad_buf in invalid_buffers:
            with self.subTest(bad_buf=bad_buf):
                obs = _make_observation(bad_buf)
                with self.assertRaises(ValueError):
                    policy.select_action(obs)

    def test_global_decimal_context_changes_do_not_affect_policy(self) -> None:
        saved = getcontext().copy()
        crossovers = _oracle_crossovers(26)
        eps = Fraction(1, 10**65)
        try:
            hostile = saved.copy()
            hostile.prec = 3
            hostile.rounding = ROUND_DOWN
            hostile.Emax = 9
            hostile.Emin = -9
            for trap in (Inexact, Rounded, Clamped, Underflow, Overflow):
                hostile.traps[trap] = True
            setcontext(hostile)

            reloaded = importlib.reload(bola_module)
            policy = reloaded.NominalBolaPolicy(target_s=26)
            custom = reloaded.NominalBolaPolicy(target_s=0.3)

            # Module reload and construction must not mutate the caller's Decimal context.
            self.assertEqual(getcontext().prec, 3)
            self.assertEqual(getcontext().rounding, ROUND_DOWN)
            self.assertTrue(getcontext().traps[Inexact])

            for k, threshold in enumerate(crossovers):
                self.assertEqual(policy.select_action(_make_observation(threshold - eps)), k)
                self.assertEqual(policy.select_action(_make_observation(threshold)), k)
                self.assertEqual(policy.select_action(_make_observation(threshold + eps)), k + 1)

            c_custom = _oracle_crossovers(Fraction(3, 10))
            for k, threshold in enumerate(c_custom):
                self.assertEqual(custom.select_action(_make_observation(threshold)), k)
                self.assertEqual(custom.select_action(_make_observation(threshold + eps)), k + 1)

            # Policy evaluation must also leave the caller's Decimal context untouched.
            self.assertEqual(getcontext().prec, 3)
            self.assertEqual(getcontext().rounding, ROUND_DOWN)
            self.assertTrue(getcontext().traps[Inexact])
        finally:
            setcontext(saved)

    def test_stateless_memoryless_uses_only_buffer_s_and_reset_is_noop(self) -> None:
        policy_a = NominalBolaPolicy(target_s=26)
        policy_b = NominalBolaPolicy(target_s=10)

        # Same buffer_s=19 with wildly differing metadata, out-of-order segment indices,
        # extreme throughput/sizes/durations/stalls, and interleaved calls on another instance.
        variants = [
            _make_observation(Fraction(19), segment_index=0, remaining_segments=100, duration_s=Fraction(1, 10)),
            _make_observation(
                Fraction(19),
                segment_index=42,
                remaining_segments=1,
                duration_s=Fraction(30),
                previous_kbps=4300,
                last_size_bytes=9_999_999,
                last_download_s=Fraction(50),
                last_throughput_mbps=Fraction(1, 1000),
                last_stall_s=Fraction(25),
            ),
            _make_observation(
                Fraction(19),
                segment_index=2,
                remaining_segments=5,
                duration_s=Fraction(4),
                previous_kbps=300,
                last_size_bytes=0,
                last_download_s=Fraction(0),
                last_throughput_mbps=None,
                last_stall_s=Fraction(0),
            ),
            _make_observation(
                Fraction(19),
                segment_index=0,
                remaining_segments=1,
                duration_s=Fraction(7, 3),
                previous_kbps=1850,
                last_size_bytes=1,
                last_download_s=Fraction(1, 10**6),
                last_throughput_mbps=Fraction(10**6),
                last_stall_s=Fraction(0),
            ),
        ]

        # Interleave high/low buffers, resets, and another policy instance.
        self.assertEqual(policy_a.select_action(_make_observation(Fraction(25))), 5)
        self.assertEqual(policy_b.select_action(_make_observation(Fraction(6))), 1)
        for obs in variants:
            self.assertEqual(policy_a.select_action(obs), 3)
            self.assertEqual(policy_b.select_action(obs), 5)
        self.assertIsNone(policy_a.reset())
        self.assertEqual(policy_a.select_action(variants[0]), 3)
        self.assertEqual(policy_a.select_action(_make_observation(Fraction(0))), 0)
        self.assertEqual(policy_b.select_action(_make_observation(Fraction(6))), 1)

    def test_distinction_from_linear_buffer_policy(self) -> None:
        bola = NominalBolaPolicy()
        linear_default = LinearBufferPolicy()

        # Default parameters diverge across intermediate and high buffers.
        for buf, expected_bola, expected_linear in (
            (Fraction(10), 0, 2),
            (Fraction(15), 1, 4),
            (Fraction(19), 3, 4),
            (Fraction(20), 3, 5),
        ):
            obs = _make_observation(buf)
            self.assertEqual(bola.select_action(obs), expected_bola)
            self.assertEqual(linear_default.select_action(obs), expected_linear)
            self.assertNotEqual(bola.select_action(obs), linear_default.select_action(obs))

        # Even if LinearBufferPolicy is fitted to match BOLA's exact 0->1 and 4->5 thresholds,
        # its linear bitrate spacing still disagrees with BOLA's logarithmic utility thresholds.
        c = _oracle_crossovers(26)
        b01, b45 = c[0], c[4]
        high_fit = b45
        low_fit = (b01 - Fraction(750 - 300, 4300 - 300) * b45) / Fraction(4300 - 750, 4300 - 300)
        linear_fitted = LinearBufferPolicy(low_s=low_fit, high_s=high_fit)

        eps = Fraction(1, 10**65)
        # Endpoints match by construction:
        self.assertEqual(bola.select_action(_make_observation(b01 - eps)), 0)
        self.assertEqual(linear_fitted.select_action(_make_observation(b01 - eps)), 0)
        self.assertEqual(bola.select_action(_make_observation(b45 + eps)), 5)
        self.assertEqual(linear_fitted.select_action(_make_observation(b45 + eps)), 5)
        # Interior points disagree:
        for buf, expected_bola, expected_lin in (
            (Fraction(16), 1, 2),
            (Fraction(18), 2, 3),
            (Fraction(20), 3, 4),
        ):
            obs = _make_observation(buf)
            self.assertEqual(bola.select_action(obs), expected_bola)
            self.assertEqual(linear_fitted.select_action(obs), expected_lin)

    def test_hand_worked_run_policy_episode_wait_stall_and_all_levels(self) -> None:
        rates, segments, start_s, capacity_s = _hand_worked_scenario()
        env = ABREnvironment(rates, segments, start_s=start_s, capacity_s=capacity_s)
        policy = NominalBolaPolicy(target_s=10)

        episode = run_policy(env, policy)

        expected_actions = (0, 1, 3, 5, 0, 2, 4)
        expected_bitrates = tuple(BITRATES_KBPS[a] for a in expected_actions)
        self.assertEqual(episode.bitrates_kbps, expected_bitrates)

        # Step 3 has B=9 before wait (selects 5) and wait=3 (buffer after wait is 6, which would
        # select 1), proving BOLA observes buffer_s before proactive wait and S04 handles waiting.
        expected_steps = (
            PlaybackStep(Fraction(0), Fraction(1, 2), Fraction(1), Fraction(6), Fraction(0)),
            PlaybackStep(Fraction(0), Fraction(1), Fraction(3, 2), Fraction(15, 2), Fraction(0)),
            PlaybackStep(Fraction(0), Fraction(3, 2), Fraction(2), Fraction(9), Fraction(0)),
            PlaybackStep(Fraction(3), Fraction(5), Fraction(15), Fraction(4), Fraction(4)),
            PlaybackStep(Fraction(0), Fraction(15), Fraction(61, 4), Fraction(27, 4), Fraction(0)),
            PlaybackStep(Fraction(0), Fraction(61, 4), Fraction(16), Fraction(8), Fraction(0)),
            PlaybackStep(Fraction(0), Fraction(16), Fraction(17), Fraction(9), Fraction(0)),
        )
        self.assertEqual(episode.playback.steps, expected_steps)
        self.assertEqual(episode.playback.startup_s, Fraction(1, 2))
        self.assertEqual(episode.playback.rebuffer_s, Fraction(4))
        self.assertEqual(episode.playback.stall_count, 1)
        self.assertEqual(episode.playback.wait_s, Fraction(3))
        self.assertEqual(episode.playback.end_s, Fraction(26))

        # Cross-check against S02 simulate_playback and S03 evaluate_qoe.
        chosen_segments = [
            (row[0][action], row[1]) for row, action in zip(segments, expected_actions)
        ]
        ref_playback = simulate_playback(
            rates, chosen_segments, start_s=start_s, capacity_s=capacity_s
        )
        ref_qoe = evaluate_qoe(ref_playback, expected_bitrates)
        self.assertEqual(episode.playback, ref_playback)
        self.assertEqual(episode.qoe, ref_qoe)
        self.assertEqual(episode.qoe.rebuffer_ratio, Fraction(4, 25))
        self.assertEqual(episode.qoe.switch_count, 6)

        oracle_total, oracle_mean = _oracle_qoe_totals(
            expected_bitrates, tuple(step.stall_s for step in expected_steps)
        )
        self.assertEqual(episode.qoe.total_qoe, oracle_total)
        self.assertEqual(episode.qoe.mean_qoe, oracle_mean)

        # Contrast with LinearBufferPolicy(low_s=2, high_s=8) on the exact same environment.
        linear_episode = run_policy(env, LinearBufferPolicy(low_s=2, high_s=8))
        self.assertNotEqual(linear_episode.bitrates_kbps, episode.bitrates_kbps)

    def test_target_does_not_autoscale_with_capacity_and_default_handles_full_30s_buffer(self) -> None:
        rates, segments, start_s, capacity_s = _hand_worked_scenario()
        # With capacity_s=10 and default target_s=26, buffer never reaches B_{0,1} (~14.89s),
        # so default NominalBolaPolicy must stay at action 0 rather than rescaling to capacity.
        env_small = ABREnvironment(rates, segments, start_s=start_s, capacity_s=capacity_s)
        small_episode = run_policy(env_small, NominalBolaPolicy())
        self.assertEqual(small_episode.bitrates_kbps, (300,) * len(segments))

        # With standard capacity_s=30 and 4s segments, default target_s=26 climbs through B >= 26
        # and exercises proactive waiting at full capacity while selecting action 5.
        fast_rates = [100] * 30
        fast_segments = [
            ((125_000, 250_000, 375_000, 500_000, 750_000, 1_250_000), 4)
            for _ in range(10)
        ]
        env_30 = ABREnvironment(fast_rates, fast_segments, capacity_s=30)
        ep_30 = run_policy(env_30, NominalBolaPolicy())
        self.assertEqual(ep_30.bitrates_kbps[0], 300)
        self.assertEqual(ep_30.bitrates_kbps[-1], 4300)
        self.assertGreater(ep_30.playback.wait_s, Fraction(0))
        self.assertTrue(any(step.buffer_s >= Fraction(26) for step in ep_30.playback.steps))

    def test_causality_no_future_leakage_across_trace_and_unselected_sizes(self) -> None:
        rates_a, segments_a, start_s, capacity_s = _hand_worked_scenario()
        # Prefix of steps 0..2 finishes at t=2 (within rates[0:2]).
        rates_b = rates_a[:2] + [0, 0, 100, 0, 50]
        segments_b = [
            # Step 0 selects col 0 (250_000): mutate cols 1..5 drastically.
            ((250_000, 1, 9_999_999, 0, 123, 456), 6),
            # Step 1 selects col 1 (250_000): mutate cols 0, 2..5 drastically.
            ((9_999_999, 250_000, 0, 1, 2, 3), 2),
            # Step 2 selects col 3 (250_000): mutate cols 0..2, 4..5 drastically.
            ((0, 0, 0, 250_000, 0, 0), 2),
            # Future rows beyond step 2: different sizes and different durations!
            ((10, 20, 30, 40, 50, 60), 1),
            ((999, 888, 777, 666, 555, 444), 5),
        ]

        env_a = ABREnvironment(rates_a, segments_a, start_s=start_s, capacity_s=capacity_s)
        env_b = ABREnvironment(rates_b, segments_b, start_s=start_s, capacity_s=capacity_s)
        pol_a = NominalBolaPolicy(target_s=10)
        pol_b = NominalBolaPolicy(target_s=10)

        obs_a = env_a.reset()
        obs_b = env_b.reset()
        pol_a.reset()
        pol_b.reset()

        for _ in range(3):
            self.assertNotEqual(obs_a.remaining_segments, obs_b.remaining_segments)
            act_a = pol_a.select_action(obs_a)
            act_b = pol_b.select_action(obs_b)
            self.assertEqual(act_a, act_b)
            step_a = env_a.step(act_a)
            step_b = env_b.step(act_b)
            self.assertEqual(step_a.playback, step_b.playback)
            self.assertEqual(step_a.qoe, step_b.qoe)
            self.assertEqual(step_a.reward, step_b.reward)
            obs_a = step_a.observation
            obs_b = step_b.observation
            self.assertIsNotNone(obs_a)
            self.assertIsNotNone(obs_b)
            self.assertEqual(obs_a.buffer_s, obs_b.buffer_s)
            self.assertEqual(obs_a.last_throughput_mbps, obs_b.last_throughput_mbps)

    def test_reward_clipping_and_rerun_determinism_do_not_change_policy_or_qoe(self) -> None:
        rates, segments, start_s, capacity_s = _hand_worked_scenario()
        policy = NominalBolaPolicy(target_s=10)

        env_unclipped = ABREnvironment(rates, segments, start_s=start_s, capacity_s=capacity_s)
        env_clip_10 = ABREnvironment(
            rates, segments, start_s=start_s, capacity_s=capacity_s, clip_abs=10
        )
        env_clip_half = ABREnvironment(
            rates, segments, start_s=start_s, capacity_s=capacity_s, clip_abs=0.5
        )

        # Confirm step 3 reward is actually clipped under clip_abs=0.5.
        obs = env_clip_half.reset()
        policy.reset()
        clipped_rewards = []
        while obs is not None:
            res = env_clip_half.step(policy.select_action(obs))
            clipped_rewards.append(res.reward)
            obs = res.observation
        self.assertEqual(clipped_rewards[3], -0.5)

        ep_none = run_policy(env_unclipped, policy)
        ep_10 = run_policy(env_clip_10, policy)
        ep_half = run_policy(env_clip_half, policy)
        ep_repeat = run_policy(env_unclipped, policy)

        self.assertEqual(ep_none, ep_10)
        self.assertEqual(ep_none, ep_half)
        self.assertEqual(ep_none, ep_repeat)

    def test_trace_exhaustion_propagates_without_retry(self) -> None:
        class CountingBola:
            def __init__(self, inner: NominalBolaPolicy) -> None:
                self._inner = inner
                self.reset_calls = 0
                self.select_calls = 0
                self.actions: list[int] = []

            def reset(self) -> None:
                self.reset_calls += 1
                self._inner.reset()

            def select_action(self, observation: Observation) -> int:
                self.select_calls += 1
                action = self._inner.select_action(observation)
                self.actions.append(action)
                return action

        # Case A: Exhaust trace by 1 byte on step 1 when BOLA chooses action 1 (250_001 B > 250_000 B).
        rates_dl = [4, 2]
        segments_dl = [
            ((500_000, 900_000, 900_000, 900_000, 900_000, 900_000), 6),
            ((100_000, 250_001, 500_000, 700_000, 900_000, 1_200_000), 2),
        ]
        env_dl = ABREnvironment(rates_dl, segments_dl, capacity_s=10)
        spy_dl = CountingBola(NominalBolaPolicy(target_s=10))
        with self.assertRaises(TraceExhausted):
            run_policy(env_dl, spy_dl)
        self.assertEqual(spy_dl.reset_calls, 1)
        self.assertEqual(spy_dl.select_calls, 2)
        self.assertEqual(spy_dl.actions, [0, 1])
        # Environment remains incomplete and does not silently retry or downgrade to action 0.
        with self.assertRaises(RuntimeError):
            env_dl.result()

        # Case B: Exhaust trace during proactive buffer wait (request_s = 1 + 2 = 3 > len(rates)=2).
        rates_wait = [4, 4]
        segments_wait = [
            ((500_000, 500_000, 500_000, 500_000, 500_000, 500_000), 8),
            ((0, 0, 0, 0, 0, 0), 4),
        ]
        env_wait = ABREnvironment(rates_wait, segments_wait, capacity_s=10)
        spy_wait = CountingBola(NominalBolaPolicy(target_s=10))
        with self.assertRaises(TraceExhausted):
            run_policy(env_wait, spy_wait)
        self.assertEqual(spy_wait.reset_calls, 1)
        self.assertEqual(spy_wait.select_calls, 2)
        self.assertEqual(spy_wait.actions, [0, 4])
        with self.assertRaises(RuntimeError):
            env_wait.result()


if __name__ == "__main__":
    unittest.main()
