"""Independent unittest suite for ml.evaluation.qoe (S03).

Designed strictly from docs/sessions/S03.md before inspecting any S03
implementation, fixture, or checker. Expected float values are computed
independently with 70-digit Decimal arithmetic and exact Fraction ratios.
"""

from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError, fields, is_dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
import inspect
import math
import sys
import unittest

from ml.environments.playback import PlaybackResult, PlaybackStep, simulate_playback
from ml.environments.trace_clock import TraceExhausted
import ml.evaluation.qoe as qoe_module
from ml.evaluation.qoe import QoEResult, QoEStep, evaluate_qoe, score_step
from ml.training.reward import training_reward

LADDER_KBPS = (300, 750, 1200, 1850, 2850, 4300)
REF_KBPS = 300
FLOAT_ABS_TOL = 1e-12


def _dec_ln_ratio(bitrate_kbps: int) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 70
        return (Decimal(bitrate_kbps) / Decimal(REF_KBPS)).ln()


def _dec_fraction(value: int | float | Fraction) -> Decimal:
    if isinstance(value, Fraction):
        with localcontext() as ctx:
            ctx.prec = 70
            return Decimal(value.numerator) / Decimal(value.denominator)
    if isinstance(value, int) and not isinstance(value, bool):
        return Decimal(value)
    return Decimal(str(value))


def _independent_step_expected(
    bitrate_kbps: int,
    stall_s: int | float | Fraction,
    previous_kbps: int | None = None,
) -> tuple[float, float, float, float]:
    """Independent 70-digit Decimal reference for (quality, switch, stall, raw)."""
    with localcontext() as ctx:
        ctx.prec = 70
        q_dec = _dec_ln_ratio(bitrate_kbps)
        if previous_kbps is None:
            sw_dec = Decimal(0)
        else:
            sw_dec = abs(q_dec - _dec_ln_ratio(previous_kbps))
        st_dec = (Decimal(133) / Decimal(50)) * _dec_fraction(stall_s)
        raw_dec = (q_dec - sw_dec) - st_dec
        return float(q_dec), float(sw_dec), float(st_dec), float(raw_dec)


class TestQoEContract(unittest.TestCase):
    """Contract-driven independent tests for score_step and evaluate_qoe."""

    def assertFiniteFloat(
        self,
        actual: object,
        expected: float,
        *,
        delta: float = FLOAT_ABS_TOL,
        msg: str | None = None,
    ) -> None:
        self.assertIsInstance(actual, float, msg=msg)
        self.assertNotIsInstance(actual, bool, msg=msg)
        self.assertTrue(math.isfinite(actual), msg=msg)
        self.assertAlmostEqual(actual, expected, delta=delta, msg=msg)

    # ------------------------------------------------------------------
    # 1. Dataclass schema, frozen immutability, signatures & isolation
    # ------------------------------------------------------------------

    def test_dataclasses_frozen_field_order_and_signatures(self) -> None:
        self.assertTrue(is_dataclass(QoEStep))
        self.assertTrue(is_dataclass(QoEResult))

        self.assertEqual(
            tuple(f.name for f in fields(QoEStep)),
            ("quality", "switch_penalty", "stall_penalty", "raw_reward"),
        )
        self.assertEqual(
            tuple(f.name for f in fields(QoEResult)),
            ("steps", "total_qoe", "mean_qoe", "switch_count", "rebuffer_ratio"),
        )

        sig_step = inspect.signature(score_step)
        params_step = list(sig_step.parameters.values())
        self.assertEqual(
            [p.name for p in params_step],
            ["bitrate_kbps", "stall_s", "previous_kbps"],
        )
        self.assertEqual(params_step[2].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertIsNone(params_step[2].default)

        with self.assertRaises(TypeError):
            score_step(300, 0, 300)  # type: ignore[misc]

        sig_eval = inspect.signature(evaluate_qoe)
        self.assertEqual(
            [p.name for p in sig_eval.parameters.values()],
            ["playback", "bitrates_kbps"],
        )

        step = score_step(750, 0)
        with self.assertRaises(FrozenInstanceError):
            step.raw_reward = 0.0  # type: ignore[misc]

        pb = simulate_playback([2.0], [(125_000, 4)])
        res = evaluate_qoe(pb, [750])
        with self.assertRaises(FrozenInstanceError):
            res.total_qoe = 0.0  # type: ignore[misc]

    def test_qoe_module_does_not_import_training_module(self) -> None:
        # S03 contract: evaluation module must not import training module,
        # including via `from ml import training` or `from .. import training as tr`.
        def _imports_training(source: str) -> bool:
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if "training" in alias.name.split("."):
                            return True
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    if "training" in mod.split("."):
                        return True
                    for alias in node.names:
                        if alias.name == "training" or "training" in alias.name.split("."):
                            return True
            return False

        # Self-check detector against synthetic import forms (CX-02).
        for forbidden in (
            "import ml.training",
            "import ml.training.reward as r",
            "from ml.training import reward",
            "from ml import training",
            "from .. import training as tr",
            "from ..training import reward",
        ):
            with self.subTest(synthetic_import=forbidden):
                self.assertTrue(_imports_training(forbidden))

        self.assertFalse(_imports_training(inspect.getsource(qoe_module)))

    # ------------------------------------------------------------------
    # 2. All six bitrate levels & first-segment behavior
    # ------------------------------------------------------------------

    def test_all_six_bitrate_levels_first_segment_zero_stall(self) -> None:
        for bitrate in LADDER_KBPS:
            with self.subTest(bitrate_kbps=bitrate):
                exp_q, exp_sw, exp_st, exp_raw = _independent_step_expected(
                    bitrate, 0, previous_kbps=None
                )
                step = score_step(bitrate, 0)
                self.assertIsInstance(step, QoEStep)
                self.assertFiniteFloat(step.quality, exp_q)
                self.assertFiniteFloat(step.switch_penalty, exp_sw)
                self.assertFiniteFloat(step.stall_penalty, exp_st)
                self.assertFiniteFloat(step.raw_reward, exp_raw)
                # First segment never incurs a switch penalty (even for 4300 kbps).
                self.assertEqual(step.switch_penalty, 0.0)
                self.assertEqual(step.stall_penalty, 0.0)

        # Reference level 300 kbps gives exact quality 0.0.
        self.assertEqual(score_step(300, 0).quality, 0.0)

    def test_first_segment_with_positive_stall_still_penalized_in_score_step(self) -> None:
        # Single-step helper still applies stall penalty even when previous_kbps is None.
        step = score_step(4300, Fraction(3, 2), previous_kbps=None)
        exp_q, exp_sw, exp_st, exp_raw = _independent_step_expected(
            4300, Fraction(3, 2), previous_kbps=None
        )
        self.assertFiniteFloat(step.quality, exp_q)
        self.assertEqual(step.switch_penalty, 0.0)
        self.assertFiniteFloat(step.stall_penalty, exp_st)
        self.assertFiniteFloat(step.raw_reward, exp_raw)

    # ------------------------------------------------------------------
    # 3. Switching up, switching down, and holding constant across all pairs
    # ------------------------------------------------------------------

    def test_all_ordered_bitrate_pairs_up_down_and_hold(self) -> None:
        for prev_kbps in LADDER_KBPS:
            for curr_kbps in LADDER_KBPS:
                with self.subTest(prev_kbps=prev_kbps, curr_kbps=curr_kbps):
                    exp_q, exp_sw, exp_st, exp_raw = _independent_step_expected(
                        curr_kbps, 0, previous_kbps=prev_kbps
                    )
                    step = score_step(curr_kbps, 0, previous_kbps=prev_kbps)
                    self.assertFiniteFloat(step.quality, exp_q)
                    self.assertFiniteFloat(step.switch_penalty, exp_sw)
                    self.assertEqual(step.stall_penalty, 0.0)
                    self.assertFiniteFloat(step.raw_reward, exp_raw)
                    if curr_kbps == prev_kbps:
                        self.assertEqual(step.switch_penalty, 0.0)
                    else:
                        self.assertGreater(step.switch_penalty, 0.0)

    def test_asymmetry_of_switch_up_vs_switch_down_hand_milestones(self) -> None:
        # [300, 1200]: step 0 -> 0, step 1 -> ln(4) - ln(4) = 0, switch_count = 1.
        pb2 = simulate_playback([4.0, 4.0], [(125_000, 4), (125_000, 4)])
        up = evaluate_qoe(pb2, [300, 1200])
        self.assertFiniteFloat(up.steps[0].raw_reward, 0.0)
        self.assertFiniteFloat(up.steps[1].raw_reward, 0.0)
        self.assertFiniteFloat(up.total_qoe, 0.0)
        self.assertFiniteFloat(up.mean_qoe, 0.0)
        self.assertEqual(up.switch_count, 1)
        self.assertEqual(up.rebuffer_ratio, Fraction(0))

        # [1200, 300]: step 0 -> ln(4), step 1 -> 0 - ln(4) = -ln(4), total = 0, switch_count = 1.
        ln4 = float(_dec_ln_ratio(1200))
        down = evaluate_qoe(pb2, [1200, 300])
        self.assertFiniteFloat(down.steps[0].raw_reward, ln4)
        self.assertFiniteFloat(down.steps[1].raw_reward, -ln4)
        self.assertFiniteFloat(down.total_qoe, 0.0)
        self.assertFiniteFloat(down.mean_qoe, 0.0)
        self.assertEqual(down.switch_count, 1)

        # Reference 300 kbps applies even when 300 is never chosen: [1850, 2850, 2850, 750].
        pb4 = simulate_playback([4.0] * 4, [(125_000, 4)] * 4)
        bitrates = [1850, 2850, 2850, 750]
        res = evaluate_qoe(pb4, bitrates)
        self.assertEqual(res.switch_count, 2)  # 1850->2850 and 2850->750; hold does not count.
        exp_raws = [
            _independent_step_expected(1850, 0, None)[3],
            _independent_step_expected(2850, 0, 1850)[3],
            _independent_step_expected(2850, 0, 2850)[3],
            _independent_step_expected(750, 0, 2850)[3],
        ]
        for step, exp_r in zip(res.steps, exp_raws, strict=True):
            self.assertFiniteFloat(step.raw_reward, exp_r)
        self.assertFiniteFloat(res.total_qoe, math.fsum(exp_raws))
        self.assertFiniteFloat(res.mean_qoe, math.fsum(exp_raws) / 4.0)

    # ------------------------------------------------------------------
    # 4. Startup delay, intentional waiting, offset & exact rebuffer_ratio
    # ------------------------------------------------------------------

    def test_startup_and_wait_are_not_penalized_and_excluded_properly(self) -> None:
        # Trace with 3 s initial outage (startup=4 s), active wait (wait=3 s across outage),
        # and zero post-start stalls -> stall_penalty=0, rebuffer_ratio=Fraction(0).
        rates = [0, 0, 0, 1, 0, 0, 0, 2, 2]
        segments = [(125_000, 4), (250_000, 4)]
        pb = simulate_playback(rates, segments, start_s=0, capacity_s=5)
        self.assertEqual(pb.startup_s, Fraction(4))
        self.assertEqual(pb.wait_s, Fraction(3))
        self.assertEqual(pb.rebuffer_s, Fraction(0))

        qoe = evaluate_qoe(pb, [1200, 1200])
        ln4 = float(_dec_ln_ratio(1200))
        self.assertEqual(qoe.rebuffer_ratio, Fraction(0))
        self.assertIsInstance(qoe.rebuffer_ratio, Fraction)
        self.assertEqual(qoe.switch_count, 0)
        self.assertFiniteFloat(qoe.steps[0].stall_penalty, 0.0)
        self.assertFiniteFloat(qoe.steps[1].stall_penalty, 0.0)
        self.assertFiniteFloat(qoe.total_qoe, math.fsum([ln4, ln4]))
        self.assertFiniteFloat(qoe.mean_qoe, ln4)

    def test_rebuffer_ratio_excludes_startup_includes_wait_and_handles_nonzero_start(
        self,
    ) -> None:
        # Case A (S03 worked example): [1,0,0,0,0,0,1], segs [(125000,1),(125000,2)].
        # Startup = 1 s, plays from t=1 to t=9, rebuffer = 5 s -> ratio = 5/8 (NOT 5/9!).
        pb_a = simulate_playback([1, 0, 0, 0, 0, 0, 1], [(125_000, 1), (125_000, 2)])
        qoe_a = evaluate_qoe(pb_a, [300, 300])
        self.assertIsInstance(qoe_a.rebuffer_ratio, Fraction)
        self.assertEqual(qoe_a.rebuffer_ratio, Fraction(5, 8))
        self.assertFiniteFloat(qoe_a.steps[0].raw_reward, 0.0)
        self.assertFiniteFloat(qoe_a.steps[1].raw_reward, -13.3)
        self.assertFiniteFloat(qoe_a.total_qoe, -13.3)
        self.assertFiniteFloat(qoe_a.mean_qoe, -6.65)

        # Case B: Non-zero fractional start_s = Fraction(3, 2) + active wait + stall + variable D.
        # Trace [2, 2, 2, 0, 0, 0, 0, 1, 1] (len 9), start_s = 3/2, capacity_s = 4.
        # Seg 0: (125_000, Fraction(5, 2)) -> [3/2, 2) at 250k B/s -> fin=2, startup=1/2, B=5/2.
        # Seg 1: (125_000, Fraction(7, 2)) -> w = 5/2 + 7/2 - 4 = 2, b = 1/2, req = 4 (in outage [3,7)).
        #        [4, 7) outage + [7, 8) at 125k B/s -> fin = 8, d = 4, stall = 4 - 1/2 = 7/2, B = 7/2.
        # end_s = 8 + 7/2 = 23/2.
        # Denominator = end_s - start_s - startup_s = 23/2 - 3/2 - 1/2 = 19/2 = (5/2 + 7/2) + 7/2.
        # rebuffer_ratio = (7/2) / (19/2) = Fraction(7, 19).
        # (Forgetting "- playback.steps[0].request_s" gives (7/2) / (23/2 - 1/2) = 7/22, WRONG!)
        # (Subtracting wait_s gives (7/2) / (15/2) = 7/15, WRONG!)
        pb_b = simulate_playback(
            [2, 2, 2, 0, 0, 0, 0, 1, 1],
            [(125_000, Fraction(5, 2)), (125_000, Fraction(7, 2))],
            start_s=Fraction(3, 2),
            capacity_s=4,
        )
        self.assertEqual(pb_b.startup_s, Fraction(1, 2))
        self.assertEqual(pb_b.wait_s, Fraction(2))
        self.assertEqual(pb_b.rebuffer_s, Fraction(7, 2))

        qoe_b = evaluate_qoe(pb_b, [750, 1850])
        self.assertEqual(qoe_b.rebuffer_ratio, Fraction(7, 19))
        self.assertEqual(qoe_b.switch_count, 1)
        exp0 = _independent_step_expected(750, 0, None)
        exp1 = _independent_step_expected(1850, Fraction(7, 2), 750)
        self.assertFiniteFloat(qoe_b.steps[0].raw_reward, exp0[3])
        self.assertFiniteFloat(qoe_b.steps[1].stall_penalty, exp1[2])
        self.assertFiniteFloat(qoe_b.steps[1].raw_reward, exp1[3])
        self.assertFiniteFloat(qoe_b.total_qoe, math.fsum([exp0[3], exp1[3]]))

    # ------------------------------------------------------------------
    # 5. Tiny stall precision & exact Fraction preservation
    # ------------------------------------------------------------------

    def test_tiny_stall_preserved_when_equal_logs_cancel(self) -> None:
        # S03 contract: when quality and switch_penalty are equal logs (e.g. P=300 -> R),
        # subtracting stall_penalty must still preserve a tiny 2.66e-30 penalty rather than
        # losing it via quality - (switch_penalty + stall_penalty).
        tiny_s = Fraction(1, 10**30)
        expected_stall_pen = float(Fraction(133, 50) * tiny_s)  # 2.66e-30

        for bitrate in LADDER_KBPS:
            with self.subTest(bitrate_kbps=bitrate):
                step = score_step(bitrate, tiny_s, previous_kbps=300)
                self.assertEqual(step.stall_penalty, expected_stall_pen)
                self.assertLess(step.raw_reward, 0.0)
                self.assertEqual(step.raw_reward, -expected_stall_pen)

        # End-to-end with S02 sub-ULP duration producing exact stall_s = Fraction(1, 10**30).
        pb = simulate_playback(
            [1, 1, 1],
            [(125_000, Fraction(1) - tiny_s), (125_000, 2)],
            start_s=0,
            capacity_s=10,
        )
        self.assertEqual(pb.rebuffer_s, tiny_s)
        qoe = evaluate_qoe(pb, [300, 4300])

        self.assertEqual(qoe.steps[0].raw_reward, 0.0)
        self.assertEqual(qoe.steps[1].stall_penalty, expected_stall_pen)
        self.assertEqual(qoe.steps[1].raw_reward, -expected_stall_pen)
        self.assertEqual(qoe.total_qoe, -expected_stall_pen)
        self.assertEqual(qoe.mean_qoe, -expected_stall_pen / 2.0)
        # Exact Fraction rebuffer_ratio: (1e-30) / ((1 - 1e-30) + 2 + 1e-30) = 1 / (3 * 10**30).
        self.assertEqual(qoe.rebuffer_ratio, Fraction(1, 3 * 10**30))

    def test_decimal_float_stall_uses_exact_fraction_multiplication(self) -> None:
        # 0.1 s -> Fraction(133, 50) * Fraction(1, 10) = Fraction(133, 500) = 0.266 exactly.
        # 0.3 s -> Fraction(133, 50) * Fraction(3, 10) = Fraction(399, 500) = 0.798 exactly.
        # 0.7 s -> Fraction(133, 50) * Fraction(7, 10) = Fraction(931, 500) = 1.862 exactly,
        #          whereas direct float 2.66 * 0.7 yields 1.8619999999999999 (CX-02).
        expected_01 = float(Fraction(133, 500))
        expected_03 = float(Fraction(399, 500))
        expected_07 = float(Fraction(931, 500))
        self.assertNotEqual(2.66 * 0.7, expected_07)

        step_01 = score_step(300, 0.1)
        step_03 = score_step(300, 0.3)
        step_07 = score_step(300, 0.7)
        self.assertEqual(step_01.stall_penalty, expected_01)
        self.assertEqual(step_03.stall_penalty, expected_03)
        self.assertEqual(step_07.stall_penalty, expected_07)
        self.assertEqual(step_01.raw_reward, -expected_01)
        self.assertEqual(step_03.raw_reward, -expected_03)
        self.assertEqual(step_07.raw_reward, -expected_07)

    def test_stall_penalty_underflow_cx01_score_step_and_s02_playback(self) -> None:
        # CX-01: exact zero remains valid; smallest representable non-zero subnormal
        # penalty (10^-324 s -> 5e-324) is preserved; positive stall that underflows
        # penalty to 0.0 (10^-325 s) must raise ValueError in both score_step and evaluate_qoe.
        # 1. Exact zero stays valid.
        for zero_s in (0, 0.0, Fraction(0)):
            step_zero = score_step(1200, zero_s, previous_kbps=300)
            self.assertEqual(step_zero.stall_penalty, 0.0)
            self.assertEqual(step_zero.raw_reward, 0.0)

        # 2. s = Fraction(1, 10**324): 2.66 * 10^-324 rounds to subnormal 5e-324 > 0.
        s_subnormal = Fraction(1, 10**324)
        expected_sub = float(Fraction(133, 50) * s_subnormal)
        self.assertEqual(expected_sub, 5e-324)
        self.assertGreater(expected_sub, 0.0)

        step_sub = score_step(1200, s_subnormal, previous_kbps=300)
        self.assertEqual(step_sub.stall_penalty, expected_sub)
        self.assertEqual(step_sub.raw_reward, -expected_sub)

        pb_sub = simulate_playback(
            [1, 1],
            [(125_000, Fraction(1) - s_subnormal), (125_000, 1)],
        )
        self.assertEqual(pb_sub.stall_count, 1)
        self.assertEqual(pb_sub.rebuffer_s, s_subnormal)
        qoe_sub = evaluate_qoe(pb_sub, [300, 1200])
        self.assertEqual(qoe_sub.steps[1].stall_penalty, expected_sub)
        self.assertEqual(qoe_sub.steps[1].raw_reward, -expected_sub)
        self.assertEqual(qoe_sub.total_qoe, -expected_sub)
        self.assertEqual(qoe_sub.mean_qoe, -expected_sub / 2.0)
        self.assertEqual(qoe_sub.rebuffer_ratio, Fraction(1, 2 * 10**324))

        # 3. s = Fraction(1, 10**325): positive stall whose penalty underflows to 0.0 -> ValueError.
        s_underflow = Fraction(1, 10**325)
        self.assertEqual(float(Fraction(133, 50) * s_underflow), 0.0)

        with self.assertRaises(ValueError):
            score_step(1200, s_underflow, previous_kbps=300)
        with self.assertRaises(ValueError):
            score_step(300, s_underflow)

        pb_underflow = simulate_playback(
            [1, 1],
            [(125_000, Fraction(1) - s_underflow), (125_000, 1)],
        )
        self.assertEqual(pb_underflow.stall_count, 1)
        self.assertEqual(pb_underflow.rebuffer_s, s_underflow)
        with self.assertRaises(ValueError):
            evaluate_qoe(pb_underflow, [300, 1200])

    # ------------------------------------------------------------------
    # 6. Stepwise raw reward sum matches session QoE & independence from clipping
    # ------------------------------------------------------------------

    def test_stepwise_raw_sum_matches_total_qoe_and_is_unaffected_by_clipping(
        self,
    ) -> None:
        # Multi-segment session with 2 s startup, 0 s wait, switches, and a 5 s stall
        # on step 2 (raw_reward ~= -15.5513 < -10, triggering clip_abs=10).
        rates = [0, 1, 2, 0, 0, 0, 0, 0, 0, 0, 1, 4]
        segments = [(125_000, 2), (250_000, 2), (125_000, 2), (250_000, 2)]
        bitrates = [750, 2850, 300, 4300]

        pb = simulate_playback(rates, segments, start_s=0, capacity_s=10)
        qoe_before = evaluate_qoe(pb, bitrates)

        # Online agent computing score_step step-by-step with zero future info.
        online_steps: list[QoEStep] = []
        prev: int | None = None
        for pb_step, bitrate in zip(pb.steps, bitrates, strict=True):
            s = score_step(bitrate, pb_step.stall_s, previous_kbps=prev)
            online_steps.append(s)
            prev = bitrate

        self.assertEqual(tuple(online_steps), qoe_before.steps)
        self.assertEqual(
            math.fsum(s.raw_reward for s in online_steps),
            qoe_before.total_qoe,
        )
        self.assertEqual(
            math.fsum(training_reward(s.raw_reward) for s in online_steps),
            qoe_before.total_qoe,
        )

        # Apply training clipping at clip_abs=10: must clip step 2 (< -10) WITHOUT
        # altering reported QoEResult, QoEStep, or PlaybackResult!
        clipped = [training_reward(s.raw_reward, clip_abs=10) for s in qoe_before.steps]
        self.assertLess(qoe_before.steps[2].raw_reward, -10.0)
        self.assertEqual(clipped[2], -10.0)
        self.assertNotAlmostEqual(math.fsum(clipped), qoe_before.total_qoe, delta=1.0)

        qoe_after = evaluate_qoe(pb, bitrates)
        self.assertEqual(qoe_after, qoe_before)

    # ------------------------------------------------------------------
    # 7. Input immutability, tuple/list acceptance & deterministic behavior
    # ------------------------------------------------------------------

    def test_input_immutability_and_deterministic_behavior(self) -> None:
        pb = simulate_playback([2, 2, 0, 1, 2], [(125_000, 2), (125_000, 2), (125_000, 2)])
        bitrates_list = [300, 1850, 4300]
        snapshot = list(bitrates_list)

        res_list = evaluate_qoe(pb, bitrates_list)
        self.assertEqual(bitrates_list, snapshot)

        res_tuple = evaluate_qoe(pb, tuple(bitrates_list))
        self.assertEqual(res_list, res_tuple)

        for _ in range(20):
            _ = score_step(4300, 1.5, previous_kbps=750)
            with self.assertRaises(ValueError):
                score_step(999, 0)
            self.assertEqual(evaluate_qoe(pb, bitrates_list), res_list)
        self.assertEqual(bitrates_list, snapshot)

        # S02 TraceExhausted produces no completed PlaybackResult to evaluate.
        with self.assertRaises(TraceExhausted):
            simulate_playback([1.0], [(500_000, 2)])

    # ------------------------------------------------------------------
    # 8. Input validation & non-finite float overflow -> ValueError
    # ------------------------------------------------------------------

    def test_score_step_invalid_inputs_and_overflow_raise_value_error(self) -> None:
        bad_bitrates: list[object] = [
            0,
            1,
            5,
            -300,
            299,
            301,
            500,
            4301,
            300.0,
            750.0,
            Fraction(300),
            Decimal("300"),
            True,
            False,
            None,
            "300",
        ]
        for bad in bad_bitrates:
            with self.subTest(bitrate_kbps=repr(bad)):
                with self.assertRaises(ValueError):
                    score_step(bad, 0)  # type: ignore[arg-type]
            if bad is not None:
                with self.subTest(previous_kbps=repr(bad)):
                    with self.assertRaises(ValueError):
                        score_step(300, 0, previous_kbps=bad)  # type: ignore[arg-type]

        bad_stalls: list[object] = [
            -1,
            -0.001,
            -Fraction(1, 10**400),
            float("nan"),
            float("inf"),
            float("-inf"),
            True,
            False,
            None,
            "0",
            Decimal("0"),
            # Non-finite float overflow when multiplying by 2.66 -> ValueError!
            10**400,
            Fraction(10**400, 1),
            sys.float_info.max,
        ]
        for bad_s in bad_stalls:
            with self.subTest(stall_s=repr(bad_s)):
                with self.assertRaises(ValueError):
                    score_step(300, bad_s)  # type: ignore[arg-type]

    def test_evaluate_qoe_invalid_inputs_and_inconsistent_playback_raise_value_error(
        self,
    ) -> None:
        valid_pb = simulate_playback([2, 2], [(125_000, 2), (125_000, 2)])

        # Invalid playback type or bitrates container/length/elements.
        for bad_pb in (None, {}, [], valid_pb.steps):
            with self.subTest(playback=repr(bad_pb)):
                with self.assertRaises(ValueError):
                    evaluate_qoe(bad_pb, [300, 750])  # type: ignore[arg-type]

        bad_bitrates_lists: list[object] = [
            None,
            [],
            [300],
            [300, 750, 1200],
            (x for x in [300, 750]),
            {300, 750},
            "300",
            [300, 500],
            [300, 750.0],
            [300, True],
        ]
        for bad_br in bad_bitrates_lists:
            with self.subTest(bitrates=repr(bad_br)):
                with self.assertRaises(ValueError):
                    evaluate_qoe(valid_pb, bad_br)  # type: ignore[arg-type]

        # Fabricated inconsistent / malformed PlaybackResult objects.
        s0 = PlaybackStep(Fraction(0), Fraction(0), Fraction(1), Fraction(2), Fraction(0))
        s1_stall = PlaybackStep(
            Fraction(0), Fraction(1), Fraction(4), Fraction(2), Fraction(1)
        )
        s0_bad_stall = PlaybackStep(
            Fraction(0), Fraction(0), Fraction(1), Fraction(2), Fraction(1)
        )
        s1_float_stall = PlaybackStep(
            Fraction(0), Fraction(1), Fraction(4), Fraction(2), 1.0  # type: ignore[arg-type]
        )
        s1_neg_stall = PlaybackStep(
            Fraction(0), Fraction(1), Fraction(4), Fraction(2), Fraction(-1)
        )
        s1_huge_stall = PlaybackStep(
            Fraction(0),
            Fraction(1),
            Fraction(10**400 + 3),
            Fraction(2),
            Fraction(10**400),
        )

        malformed_playbacks = [
            # Empty steps tuple
            PlaybackResult((), Fraction(0), Fraction(0), 0, Fraction(0), Fraction(1)),
            # steps is list instead of tuple
            PlaybackResult(
                [s0],  # type: ignore[arg-type]
                Fraction(1),
                Fraction(0),
                0,
                Fraction(0),
                Fraction(3),
            ),
            # Non-PlaybackStep element
            PlaybackResult(
                ("not_a_step",),  # type: ignore[arg-type]
                Fraction(1),
                Fraction(0),
                0,
                Fraction(0),
                Fraction(3),
            ),
            # First step has positive stall_s
            PlaybackResult(
                (s0_bad_stall,), Fraction(1), Fraction(1), 1, Fraction(0), Fraction(3)
            ),
            # Non-Fraction stall_s
            PlaybackResult(
                (s0, s1_float_stall),
                Fraction(1),
                Fraction(1),
                1,
                Fraction(0),
                Fraction(6),
            ),
            # Negative stall_s
            PlaybackResult(
                (s0, s1_neg_stall),
                Fraction(1),
                Fraction(-1),
                0,
                Fraction(0),
                Fraction(6),
            ),
            # Mismatched rebuffer_s summary
            PlaybackResult(
                (s0, s1_stall), Fraction(1), Fraction(2), 1, Fraction(0), Fraction(6)
            ),
            # Mismatched stall_count summary
            PlaybackResult(
                (s0, s1_stall), Fraction(1), Fraction(1), 0, Fraction(0), Fraction(6)
            ),
            # Bool stall_count
            PlaybackResult(
                (s0, s1_stall),
                Fraction(1),
                Fraction(1),
                True,  # type: ignore[arg-type]
                Fraction(0),
                Fraction(6),
            ),
            # Non-Fraction startup_s
            PlaybackResult(
                (s0, s1_stall),
                1.0,  # type: ignore[arg-type]
                Fraction(1),
                1,
                Fraction(0),
                Fraction(6),
            ),
            # Negative startup_s
            PlaybackResult(
                (s0, s1_stall),
                Fraction(-1),
                Fraction(1),
                1,
                Fraction(0),
                Fraction(6),
            ),
            # Zero denominator (end_s - request_0 - startup_s == 0)
            PlaybackResult(
                (s0,), Fraction(1), Fraction(0), 0, Fraction(0), Fraction(1)
            ),
            # Negative denominator
            PlaybackResult(
                (s0,), Fraction(2), Fraction(0), 0, Fraction(0), Fraction(1)
            ),
            # rebuffer_ratio == 1 (outside [0, 1))
            PlaybackResult(
                (s0, s1_stall), Fraction(1), Fraction(1), 1, Fraction(0), Fraction(2)
            ),
            # rebuffer_ratio > 1
            PlaybackResult(
                (s0, s1_stall), Fraction(1), Fraction(1), 1, Fraction(0), Fraction(3, 2)
            ),
            # Huge stall causes float overflow -> must raise ValueError
            PlaybackResult(
                (s0, s1_huge_stall),
                Fraction(1),
                Fraction(10**400),
                1,
                Fraction(0),
                Fraction(10**400 + 5),
            ),
            # Individual step penalties finite (~0.8*float_info.max) but fsum overflows -> ValueError
            PlaybackResult(
                (
                    s0,
                    PlaybackStep(
                        Fraction(0),
                        Fraction(1),
                        Fraction(5 * 10**307),
                        Fraction(2),
                        Fraction(5 * 10**307),
                    ),
                    PlaybackStep(
                        Fraction(0),
                        Fraction(5 * 10**307),
                        Fraction(10 * 10**307),
                        Fraction(2),
                        Fraction(5 * 10**307),
                    ),
                ),
                Fraction(1),
                Fraction(10 * 10**307),
                2,
                Fraction(0),
                Fraction(10 * 10**307 + 10),
            ),
        ]
        for idx, bad_pb in enumerate(malformed_playbacks):
            br = [300] * max(1, len(bad_pb.steps)) if isinstance(bad_pb.steps, (list, tuple)) else [300]
            with self.subTest(malformed_index=idx):
                with self.assertRaises(ValueError):
                    evaluate_qoe(bad_pb, br)


if __name__ == "__main__":
    unittest.main()
