"""Independent specification tests for paired baseline evaluation."""

import copy
from dataclasses import FrozenInstanceError, fields, is_dataclass
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from fractions import Fraction
import math
from types import SimpleNamespace
import unittest

from ml.agents.baselines import FixedPolicy, LinearBufferPolicy, ThroughputPolicy
from ml.agents.bola import NominalBolaPolicy
from ml.environments.abr import ABREnvironment, BITRATES_KBPS, EpisodeResult
from ml.environments.trace_clock import TraceExhausted
from ml.evaluation.paired import (
    Comparison,
    Replay,
    Scenario,
    Summary,
    compare_baselines,
)
from ml.evaluation.rollout import run_policy


_POLICY_CLASSES = (
    FixedPolicy,
    ThroughputPolicy,
    LinearBufferPolicy,
    NominalBolaPolicy,
)
_POLICY_NAMES = (
    "FixedPolicy",
    "ThroughputPolicy",
    "LinearBufferPolicy",
    "NominalBolaPolicy",
)


def _oracle_episode_mean_qoe(
    bitrates_kbps: tuple[int, ...], stalls_s: tuple[Fraction, ...]
) -> float:
    """Independent 70-digit Decimal raw QoE oracle matching S03 per-segment mean."""
    with localcontext() as ctx:
        ctx.prec = 70
        ctx.rounding = ROUND_HALF_EVEN
        base = Decimal(BITRATES_KBPS[0])
        pen = Decimal("2.66")
        raw_steps: list[float] = []
        prev_u: Decimal | None = None
        for bitrate, stall in zip(bitrates_kbps, stalls_s):
            u = (Decimal(bitrate) / base).ln()
            switch = Decimal(0) if prev_u is None else abs(u - prev_u)
            stall_dec = Decimal(stall.numerator) / Decimal(stall.denominator)
            raw_steps.append(float(u - switch - pen * stall_dec))
            prev_u = u
        return math.fsum(raw_steps) / len(raw_steps)


def _short_diverge_scenario() -> Scenario:
    """2-segment scenario (start_s=1/2) where all 4 policies pick distinct step-1 bitrates."""
    rates = [2, 2, 2] + [0] * 17 + [4] * 10
    segments = [
        ([500_000, 900_000, 1_200_000, 1_500_000, 2_000_000, 2_500_000], 16),
        ([125_000, 250_000, 500_000, 750_000, 1_000_000, 1_500_000], 4),
    ]
    return Scenario("short_diverge", rates, segments, start_s=Fraction(1, 2), capacity_s=30)


def _long_mixed_scenario() -> Scenario:
    """5-segment scenario (start_s=1/4) with action-dependent sizes, wait, stall and distinct paths."""
    rates = [4, 4, 4, 0, 0] + [1] * 10 + [0] * 25 + [2] * 30
    segments = [
        ([250_000, 400_000, 600_000, 800_000, 1_000_000, 1_200_000], 16),
        ([125_000, 250_000, 500_000, 750_000, 1_250_000, 2_000_000], 6),
        ([125_000, 250_000, 375_000, 500_000, 750_000, 1_000_000], 6),
        ([125_000, 250_000, 375_000, 500_000, 625_000, 875_000], 4),
        ([125_000, 250_000, 375_000, 500_000, 625_000, 750_000], 4),
    ]
    return Scenario("long_mixed", rates, segments, start_s=Fraction(1, 4), capacity_s=30)


def _only_tp_exhausts_download_scenario() -> Scenario:
    """Only ThroughputPolicy exhausts trace at segment 1 by +1 byte; the other 3 complete."""
    rates = [0, 0, 0, 4, 1]
    segments = [
        ([500_000, 600_000, 700_000, 800_000, 900_000, 1_000_000], 4),
        ([125_000, 125_001, 200_000, 300_000, 400_000, 500_000], 4),
    ]
    return Scenario("only_tp_exhausts_dl", rates, segments, start_s=0, capacity_s=30)


def _only_linear_exhausts_wait_scenario() -> Scenario:
    """Only LinearBufferPolicy exhausts trace during proactive wait at segment 2 (0-byte seg)."""
    rates = [4, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]
    segments = [
        ([500_000, 600_000, 700_000, 800_000, 900_000, 1_000_000], 8),
        ([125_000, 500_000, 250_000, 250_000, 125_000, 250_000], 8),
        ([0, 0, 0, 0, 0, 0], 5),
    ]
    return Scenario("only_linear_exhausts_wait", rates, segments, start_s=0, capacity_s=10)


class TestPairedBaselineEvaluation(unittest.TestCase):
    def test_dataclasses_frozen_schema_defaults_and_types(self) -> None:
        self.assertTrue(is_dataclass(Scenario))
        self.assertTrue(is_dataclass(Replay))
        self.assertTrue(is_dataclass(Summary))
        self.assertTrue(is_dataclass(Comparison))

        self.assertEqual(
            tuple(f.name for f in fields(Scenario)),
            ("name", "rates_mbps", "segments", "start_s", "capacity_s"),
        )
        self.assertEqual(
            tuple(f.name for f in fields(Replay)),
            ("scenario", "policy", "episode", "exhausted_at"),
        )
        self.assertEqual(
            tuple(f.name for f in fields(Summary)),
            (
                "policy",
                "completed",
                "exhausted",
                "matched",
                "mean_qoe_per_segment",
                "mean_bitrate_kbps",
                "mean_rebuffer_ratio",
                "mean_startup_s",
                "mean_switch_count",
            ),
        )
        self.assertEqual(
            tuple(f.name for f in fields(Comparison)),
            ("rows", "matched_names", "summaries"),
        )

        # Scenario defaults: start_s=0, capacity_s=30.
        sc = Scenario("base", [2, 2], [([125_000] * 6, 4)])
        self.assertEqual(sc.start_s, 0)
        self.assertEqual(sc.capacity_s, 30)
        with self.assertRaises(FrozenInstanceError):
            sc.name = "changed"  # type: ignore[misc]

        comp = compare_baselines((sc,))
        self.assertIsInstance(comp, Comparison)
        self.assertIsInstance(comp.rows, tuple)
        self.assertIsInstance(comp.matched_names, tuple)
        self.assertIsInstance(comp.summaries, tuple)
        with self.assertRaises(FrozenInstanceError):
            comp.matched_names = ()  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            comp.rows[0].policy = "Other"  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            comp.summaries[0].completed = 99  # type: ignore[misc]

        for summary in comp.summaries:
            self.assertIs(type(summary.completed), int)
            self.assertIs(type(summary.exhausted), int)
            self.assertIs(type(summary.matched), int)
            self.assertIs(type(summary.mean_qoe_per_segment), float)
            self.assertIsInstance(summary.mean_bitrate_kbps, Fraction)
            self.assertIsInstance(summary.mean_rebuffer_ratio, Fraction)
            self.assertIsInstance(summary.mean_startup_s, Fraction)
            self.assertIsInstance(summary.mean_switch_count, Fraction)

    def test_hand_worked_paired_comparison_weighting_raw_qoe_and_selection_bias(self) -> None:
        s1 = _short_diverge_scenario()
        s3 = _only_tp_exhausts_download_scenario()
        s2 = _long_mixed_scenario()
        s4 = _only_linear_exhausts_wait_scenario()
        scenarios = [s1, s3, s2, s4]

        comp = compare_baselines(scenarios)

        # Matched set excludes s3 and s4 and preserves input order.
        self.assertEqual(comp.matched_names, ("short_diverge", "long_mixed"))
        self.assertEqual(len(comp.rows), 4 * len(scenarios))
        self.assertEqual(tuple(s.policy for s in comp.summaries), _POLICY_NAMES)

        # Row ordering: scenario order outer, fixed policy order inner.
        expected_pairs = [
            (sc.name, pol) for sc in scenarios for pol in _POLICY_NAMES
        ]
        self.assertEqual([(r.scenario, r.policy) for r in comp.rows], expected_pairs)

        rows_by_key = {(r.scenario, r.policy): r for r in comp.rows}

        # Verify exact exhaustion reporting and that subsequent policies still run and succeed.
        tp_s3 = rows_by_key[("only_tp_exhausts_dl", "ThroughputPolicy")]
        self.assertIsNone(tp_s3.episode)
        self.assertIs(type(tp_s3.exhausted_at), int)
        self.assertEqual(tp_s3.exhausted_at, 1)
        for surviving in ("FixedPolicy", "LinearBufferPolicy", "NominalBolaPolicy"):
            r = rows_by_key[("only_tp_exhausts_dl", surviving)]
            self.assertIsInstance(r.episode, EpisodeResult)
            self.assertIsNone(r.exhausted_at)
            self.assertEqual(r.episode.playback.startup_s, Fraction(4))

        lin_s4 = rows_by_key[("only_linear_exhausts_wait", "LinearBufferPolicy")]
        self.assertIsNone(lin_s4.episode)
        self.assertIs(type(lin_s4.exhausted_at), int)
        self.assertEqual(lin_s4.exhausted_at, 2)
        for surviving in ("FixedPolicy", "ThroughputPolicy", "NominalBolaPolicy"):
            r = rows_by_key[("only_linear_exhausts_wait", surviving)]
            self.assertIsInstance(r.episode, EpisodeResult)
            self.assertIsNone(r.exhausted_at)

        # Hand-worked expected trajectories and exact metrics on matched scenarios (s1: 2 segs, s2: 5 segs).
        # s1 (start=1/2, D=[16, 4]): startup=2 for all 4; step 1 diverges across all 4 policies.
        s1_expected = {
            "FixedPolicy": ((300, 300), (Fraction(0), Fraction(0)), Fraction(0), 0),
            "ThroughputPolicy": ((300, 1200), (Fraction(0), Fraction(9, 4)), Fraction(9, 89), 1),
            "LinearBufferPolicy": ((300, 2850), (Fraction(0), Fraction(13, 4)), Fraction(13, 93), 1),
            "NominalBolaPolicy": ((300, 750), (Fraction(0), Fraction(7, 4)), Fraction(7, 87), 1),
        }
        # s2 (start=1/4, D=[16, 6, 6, 4, 4]): startup=1/2 for all 4; distinct 5-segment paths.
        s2_expected = {
            "FixedPolicy": (
                (300, 300, 300, 300, 300),
                (Fraction(0),) * 5,
                Fraction(0),
                0,
            ),
            "ThroughputPolicy": (
                (300, 2850, 1850, 1200, 750),
                (Fraction(0),) * 5,
                Fraction(0),
                4,
            ),
            "LinearBufferPolicy": (
                (300, 2850, 2850, 2850, 300),
                (Fraction(0), Fraction(0), Fraction(0), Fraction(49, 4), Fraction(0)),
                Fraction(49, 193),
                2,
            ),
            "NominalBolaPolicy": (
                (300, 750, 2850, 4300, 2850),
                (Fraction(0), Fraction(0), Fraction(0), Fraction(0), Fraction(31, 4)),
                Fraction(31, 175),
                4,
            ),
        }

        expected_counts = {
            "FixedPolicy": (4, 0, 2),
            "ThroughputPolicy": (3, 1, 2),
            "LinearBufferPolicy": (3, 1, 2),
            "NominalBolaPolicy": (4, 0, 2),
        }

        summaries_by_policy = {s.policy: s for s in comp.summaries}
        for pol in _POLICY_NAMES:
            br1, st1, rr1, sw1 = s1_expected[pol]
            br2, st2, rr2, sw2 = s2_expected[pol]

            ep1 = rows_by_key[("short_diverge", pol)].episode
            ep2 = rows_by_key[("long_mixed", pol)].episode
            self.assertIsNotNone(ep1)
            self.assertIsNotNone(ep2)
            self.assertEqual(ep1.bitrates_kbps, br1)
            self.assertEqual(ep2.bitrates_kbps, br2)
            self.assertEqual(tuple(st.stall_s for st in ep1.playback.steps), st1)
            self.assertEqual(tuple(st.stall_s for st in ep2.playback.steps), st2)
            self.assertEqual(ep1.qoe.rebuffer_ratio, rr1)
            self.assertEqual(ep2.qoe.rebuffer_ratio, rr2)
            self.assertEqual(ep1.qoe.switch_count, sw1)
            self.assertEqual(ep2.qoe.switch_count, sw2)
            self.assertEqual(ep1.playback.startup_s, Fraction(2))
            self.assertEqual(ep2.playback.startup_s, Fraction(1, 2))

            qoe1 = _oracle_episode_mean_qoe(br1, st1)
            qoe2 = _oracle_episode_mean_qoe(br2, st2)
            mean_br1 = Fraction(sum(br1), len(br1))
            mean_br2 = Fraction(sum(br2), len(br2))

            expected_qoe = math.fsum((qoe1, qoe2)) / 2
            expected_br = (mean_br1 + mean_br2) / 2
            expected_rr = (rr1 + rr2) / 2
            expected_startup = (Fraction(2) + Fraction(1, 2)) / 2  # 5/4
            expected_sw = Fraction(sw1 + sw2, 2)

            summary = summaries_by_policy[pol]
            exp_comp, exp_exh, exp_mat = expected_counts[pol]
            self.assertEqual(summary.completed, exp_comp)
            self.assertEqual(summary.exhausted, exp_exh)
            self.assertEqual(summary.matched, exp_mat)
            self.assertEqual(summary.mean_qoe_per_segment, expected_qoe)
            self.assertEqual(summary.mean_bitrate_kbps, expected_br)
            self.assertEqual(summary.mean_rebuffer_ratio, expected_rr)
            self.assertEqual(summary.mean_startup_s, expected_startup)
            self.assertEqual(summary.mean_switch_count, expected_sw)

            # Verify equal-scenario weighting differs from segment-count weighting on non-fixed policies.
            if pol != "FixedPolicy":
                seg_weighted_br = Fraction(sum(br1) + sum(br2), len(br1) + len(br2))
                self.assertNotEqual(summary.mean_bitrate_kbps, seg_weighted_br)
                seg_weighted_qoe = (ep1.qoe.total_qoe + ep2.qoe.total_qoe) / (len(br1) + len(br2))
                self.assertNotEqual(summary.mean_qoe_per_segment, seg_weighted_qoe)

            # Verify selection-bias exclusion: s3 (startup=4) and s4 (startup=1) must NOT leak
            # into FixedPolicy or NominalBolaPolicy means even though both completed 4/4 scenarios.
            if pol in ("FixedPolicy", "NominalBolaPolicy"):
                all_four_startup = (Fraction(2) + Fraction(4) + Fraction(1, 2) + Fraction(1)) / 4
                self.assertNotEqual(summary.mean_startup_s, all_four_startup)
                self.assertEqual(summary.mean_startup_s, Fraction(5, 4))

        # Verify LinearBufferPolicy's massive stall in s2 (rebuf=49/4 -> penalty 32.585) is NOT clipped.
        lin_summary = summaries_by_policy["LinearBufferPolicy"]
        self.assertLess(lin_summary.mean_qoe_per_segment, -5.0)
        # Verify watch-time pooled rebuffer ratio differs from equal-scenario mean for BOLA.
        bola_summary = summaries_by_policy["NominalBolaPolicy"]
        bola_pooled_rr = (Fraction(7, 4) + Fraction(31, 4)) / (
            Fraction(20) + Fraction(36) + Fraction(7, 4) + Fraction(31, 4)
        )
        self.assertNotEqual(bola_summary.mean_rebuffer_ratio, bola_pooled_rr)
        self.assertEqual(bola_summary.mean_rebuffer_ratio, Fraction(1961, 15225))
        self.assertEqual(bola_summary.mean_switch_count, Fraction(5, 2))

        # Cross-check every Replay row against fresh independent run_policy rollouts.
        for sc in scenarios:
            for pol_cls in _POLICY_CLASSES:
                row = rows_by_key[(sc.name, pol_cls.__name__)]
                env = ABREnvironment(
                    sc.rates_mbps, sc.segments, start_s=sc.start_s, capacity_s=sc.capacity_s
                )
                try:
                    ref_ep = run_policy(env, pol_cls())
                except TraceExhausted:
                    self.assertIsNone(row.episode)
                    self.assertEqual(row.exhausted_at, env.observation.segment_index)
                else:
                    self.assertIsNone(row.exhausted_at)
                    self.assertEqual(row.episode, ref_ep)

    def test_single_policy_failure_first_last_and_startup_zero(self) -> None:
        # Case 1: Only FixedPolicy (first in order) fails at step 1; other 3 still run and succeed.
        only_fixed = Scenario(
            "only_fixed_fails",
            [2, 2, 2, 1],
            [
                ([500_000] * 6, 16),
                ([375_001, 125_000, 125_000, 125_000, 125_000, 125_000], 4),
            ],
        )
        comp_fixed = compare_baselines([only_fixed])
        self.assertEqual(comp_fixed.matched_names, ())
        by_pol = {r.policy: r for r in comp_fixed.rows}
        self.assertIsNone(by_pol["FixedPolicy"].episode)
        self.assertEqual(by_pol["FixedPolicy"].exhausted_at, 1)
        for name, expected_br in (
            ("ThroughputPolicy", (300, 1200)),
            ("LinearBufferPolicy", (300, 2850)),
            ("NominalBolaPolicy", (300, 750)),
        ):
            self.assertIsNotNone(by_pol[name].episode)
            self.assertIsNone(by_pol[name].exhausted_at)
            self.assertEqual(by_pol[name].episode.bitrates_kbps, expected_br)

        # Case 2: Only NominalBolaPolicy (last in order) fails at step 1; other 3 succeed.
        only_bola = Scenario(
            "only_bola_fails",
            [2, 2, 2, 1],
            [
                ([500_000] * 6, 16),
                ([125_000, 375_001, 125_000, 125_000, 125_000, 125_000], 4),
            ],
        )
        comp_bola = compare_baselines([only_bola])
        self.assertEqual(comp_bola.matched_names, ())
        by_pol = {r.policy: r for r in comp_bola.rows}
        self.assertIsNone(by_pol["NominalBolaPolicy"].episode)
        self.assertEqual(by_pol["NominalBolaPolicy"].exhausted_at, 1)
        for name in ("FixedPolicy", "ThroughputPolicy", "LinearBufferPolicy"):
            self.assertIsNotNone(by_pol[name].episode)
            self.assertIsNone(by_pol[name].exhausted_at)

        # Case 3: Startup exhaustion at segment index 0 for all 4 policies.
        startup_fail = Scenario("startup_fail", [0], [([1] * 6, 4)])
        comp_zero = compare_baselines([startup_fail])
        self.assertEqual(comp_zero.matched_names, ())
        for row in comp_zero.rows:
            self.assertIsNone(row.episode)
            self.assertIs(type(row.exhausted_at), int)
            self.assertEqual(row.exhausted_at, 0)
        for summary in comp_zero.summaries:
            self.assertEqual((summary.completed, summary.exhausted, summary.matched), (0, 1, 0))
            self.assertIsNone(summary.mean_qoe_per_segment)
            self.assertIsNone(summary.mean_bitrate_kbps)
            self.assertIsNone(summary.mean_rebuffer_ratio)
            self.assertIsNone(summary.mean_startup_s)
            self.assertIsNone(summary.mean_switch_count)

    def test_empty_intersection_sets_all_five_means_none_even_for_fully_completing_policies(
        self,
    ) -> None:
        s_tp = _only_tp_exhausts_download_scenario()
        s_lin = _only_linear_exhausts_wait_scenario()
        comp = compare_baselines([s_tp, s_lin])

        self.assertEqual(comp.matched_names, ())
        expected_counts = {
            "FixedPolicy": (2, 0, 0),
            "ThroughputPolicy": (1, 1, 0),
            "LinearBufferPolicy": (1, 1, 0),
            "NominalBolaPolicy": (2, 0, 0),
        }
        for summary in comp.summaries:
            self.assertEqual(
                (summary.completed, summary.exhausted, summary.matched),
                expected_counts[summary.policy],
            )
            self.assertIsNone(summary.mean_qoe_per_segment)
            self.assertIsNone(summary.mean_bitrate_kbps)
            self.assertIsNone(summary.mean_rebuffer_ratio)
            self.assertIsNone(summary.mean_startup_s)
            self.assertIsNone(summary.mean_switch_count)

    def test_reset_isolation_between_scenarios_order_invariance_and_repeatability(self) -> None:
        # Scenario 1 saturates ThroughputPolicy history at 100 Mbps.
        high_bw = Scenario(
            "high_bw",
            [100, 100, 100],
            [([1_250_000] * 6, 4), ([1_250_000] * 6, 4)],
        )
        # Scenario 2 starts with a 0-byte segment (no throughput sample), then a normal segment.
        # Any leaked 100 Mbps sample from high_bw would make ThroughputPolicy pick 4300 instead of 300.
        zero_start = Scenario(
            "zero_start",
            [1, 1, 1],
            [([0] * 6, 4), ([125_000] * 6, 4)],
        )

        comp_fwd = compare_baselines([high_bw, zero_start])
        comp_rev = compare_baselines([zero_start, high_bw])
        comp_solo = compare_baselines([zero_start])
        comp_repeat = compare_baselines([high_bw, zero_start])

        self.assertEqual(comp_fwd, comp_repeat)
        self.assertEqual(comp_fwd.matched_names, ("high_bw", "zero_start"))
        self.assertEqual(comp_rev.matched_names, ("zero_start", "high_bw"))

        # Exact same EpisodeResult for zero_start regardless of whether high_bw ran before it.
        fwd_zero = {r.policy: r.episode for r in comp_fwd.rows if r.scenario == "zero_start"}
        rev_zero = {r.policy: r.episode for r in comp_rev.rows if r.scenario == "zero_start"}
        solo_zero = {r.policy: r.episode for r in comp_solo.rows}
        self.assertEqual(fwd_zero, solo_zero)
        self.assertEqual(rev_zero, solo_zero)
        self.assertEqual(fwd_zero["ThroughputPolicy"].bitrates_kbps, (300, 300))

        # Summary means are identical under scenario permutation (2 matched scenarios).
        self.assertEqual(comp_fwd.summaries, comp_rev.summaries)

    def test_mean_qoe_uses_math_fsum_precision(self) -> None:
        # FixedPolicy stays at 300 kbps -> mean_qoe = -2.66 * stall_s / 2.
        # Large stall (50s -> -66.5) plus two tiny stalls (1/250e12 s -> -5.32e-15 each):
        # naive left-to-right sum drops both tiny terms, whereas math.fsum preserves them.
        tiny_stall = Fraction(1, 250_000_000_000_000)
        sc_big = Scenario(
            "big_stall",
            [1] + [0] * 50 + [1, 1],
            [([125_000] * 6, 1), ([125_000] * 6, 1)],
        )
        sc_tiny_1 = Scenario(
            "tiny_stall_1",
            [1, 1],
            [([125_000] * 6, 1 - tiny_stall), ([125_000] * 6, 1)],
        )
        sc_tiny_2 = Scenario(
            "tiny_stall_2",
            [1, 1],
            [([125_000] * 6, 1 - tiny_stall), ([125_000] * 6, 1)],
        )

        comp = compare_baselines([sc_big, sc_tiny_1, sc_tiny_2])
        fixed_rows = [r for r in comp.rows if r.policy == "FixedPolicy"]
        qoes = [r.episode.qoe.mean_qoe for r in fixed_rows]
        naive_mean = sum(qoes) / len(qoes)
        fsum_mean = math.fsum(qoes) / len(qoes)
        self.assertNotEqual(naive_mean, fsum_mean)

        fixed_summary = comp.summaries[0]
        self.assertEqual(fixed_summary.policy, "FixedPolicy")
        self.assertEqual(fixed_summary.mean_qoe_per_segment, fsum_mean)
        self.assertNotEqual(fixed_summary.mean_qoe_per_segment, naive_mean)

    def test_non_trace_exhausted_runtime_error_propagates(self) -> None:
        # Valid S04 scenario whose tiny positive stall triggers S03 ValueError underflow at step 1.
        # compare_baselines must NOT catch this as TraceExhausted.
        underflow_stall = Fraction(1, 10**325)
        bad_runtime = Scenario(
            "stall_underflow",
            [1, 1],
            [([125_000] * 6, 1 - underflow_stall), ([125_000] * 6, 1)],
        )
        with self.assertRaises(ValueError):
            compare_baselines([bad_runtime])

    def test_validation_exact_name_uniqueness_and_caller_immutability(self) -> None:
        valid = Scenario("valid", [2, 2], [([125_000] * 6, 4)])

        # Exact string uniqueness: whitespace padding and case produce distinct valid names.
        distinct_names = [
            Scenario("s1", [2, 2], [([125_000] * 6, 4)]),
            Scenario(" s1 ", [2, 2], [([125_000] * 6, 4)]),
            Scenario("S1", [2, 2], [([125_000] * 6, 4)]),
        ]
        comp_names = compare_baselines(distinct_names)
        self.assertEqual(comp_names.matched_names, ("s1", " s1 ", "S1"))
        self.assertEqual(
            tuple(r.scenario for r in comp_names.rows[::4]),
            ("s1", " s1 ", "S1"),
        )

        # Invalid containers / elements.
        valid_hashable = Scenario("valid_t", (2, 2), (((125_000,) * 6, 4),))
        invalid_inputs = [
            [],
            (),
            None,
            "valid",
            valid,
            {valid_hashable},
            (s for s in [valid]),
            [valid, "not_a_scenario"],
            [valid, None],
            [SimpleNamespace(name="x", rates_mbps=[2], segments=[([0] * 6, 4)], start_s=0, capacity_s=30)],
            [valid, Scenario("valid", [2, 2], [([125_000] * 6, 4)])],  # exact duplicate
        ]
        for bad in invalid_inputs:
            with self.subTest(bad_container=type(bad).__name__):
                with self.assertRaises(ValueError):
                    compare_baselines(bad)  # type: ignore[arg-type]

        # Invalid scenario fields (checked even when placed after a valid first scenario).
        invalid_scenarios = [
            ("", [2], [([0] * 6, 4)], 0, 30),
            ("   ", [2], [([0] * 6, 4)], 0, 30),
            ("\t\n", [2], [([0] * 6, 4)], 0, 30),
            (None, [2], [([0] * 6, 4)], 0, 30),
            (123, [2], [([0] * 6, 4)], 0, 30),
            (b"bytes", [2], [([0] * 6, 4)], 0, 30),
            ("empty_rates", [], [([0] * 6, 4)], 0, 30),
            ("neg_rate", [-1], [([0] * 6, 4)], 0, 30),
            ("nan_rate", [float("nan")], [([0] * 6, 4)], 0, 30),
            ("bad_start_neg", [2], [([0] * 6, 4)], -1, 30),
            ("bad_start_over", [2], [([0] * 6, 4)], 2, 30),
            ("bad_start_bool", [2], [([0] * 6, 4)], True, 30),
            ("bad_cap_zero", [2], [([0] * 6, 4)], 0, 0),
            ("bad_cap_bool", [2], [([0] * 6, 4)], 0, True),
            ("empty_segs", [2], [], 0, 30),
            ("five_cols", [2], [([0] * 5, 4)], 0, 30),
            ("neg_size", [2], [([-1, 0, 0, 0, 0, 0], 4)], 0, 30),
            ("dur_gt_cap", [2], [([0] * 6, 31)], 0, 30),
            ("dur_zero", [2], [([0] * 6, 0)], 0, 30),
        ]
        for args in invalid_scenarios:
            with self.subTest(bad_scenario=args[0]):
                with self.assertRaises(ValueError):
                    compare_baselines([valid, Scenario(*args)])  # type: ignore[arg-type]

        # Caller data immutability on nested mutable lists (both success and ValueError paths).
        rates_mut = [2, 2, 2, 4]
        segs_mut = [
            [[125_000, 250_000, 375_000, 500_000, 625_000, 750_000], 4],
            [[125_000, 250_000, 375_000, 500_000, 625_000, 750_000], 4],
        ]
        sc_list = [Scenario("mut_ok", rates_mut, segs_mut, start_s=0, capacity_s=30)]
        snapshot = copy.deepcopy((rates_mut, segs_mut, sc_list))
        compare_baselines(sc_list)
        self.assertEqual((rates_mut, segs_mut, sc_list), snapshot)

        bad_list = [sc_list[0], Scenario("mut_ok", rates_mut, segs_mut)]
        bad_snap = copy.deepcopy(bad_list)
        with self.assertRaises(ValueError):
            compare_baselines(bad_list)
        self.assertEqual(bad_list, bad_snap)
        self.assertEqual((rates_mut, segs_mut, sc_list), snapshot)


if __name__ == "__main__":
    unittest.main()
