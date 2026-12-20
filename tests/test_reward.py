"""Independent unittest suite for ml.training.reward (S03).

Designed strictly from docs/sessions/S03.md before inspecting any S03
implementation, fixture, or checker. Uses only the Python 3.11 standard
library.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
import inspect
import math
import sys
import unittest

from ml.evaluation.qoe import score_step
from ml.training.reward import training_reward


class TestTrainingRewardContract(unittest.TestCase):
    """Contract-driven independent tests for training_reward (S03)."""

    # ------------------------------------------------------------------
    # 1. Signature, keyword-only clip_abs, and return type
    # ------------------------------------------------------------------

    def test_signature_keyword_only_and_return_type(self) -> None:
        sig = inspect.signature(training_reward)
        params = list(sig.parameters.values())
        self.assertEqual([p.name for p in params], ["raw_reward", "clip_abs"])
        self.assertEqual(params[1].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertIsNone(params[1].default)

        with self.assertRaises(TypeError):
            training_reward(1.0, 10.0)  # type: ignore[misc]

        for val in (0, 1, -5, 0.0, 2.5, -13.3):
            out = training_reward(val)
            self.assertIsInstance(out, float)
            self.assertNotIsInstance(out, bool)
            self.assertEqual(out, float(val))

    # ------------------------------------------------------------------
    # 2. Default unclipped behavior (no hidden clipping)
    # ------------------------------------------------------------------

    def test_default_preserves_raw_reward_without_hidden_clipping(self) -> None:
        values = [
            0,
            -0.0,
            1e-30,
            -2.66e-30,
            1.3862943611198906,
            -13.3,
            25.0,
            -50.0,
            1e100,
            -1e100,
            sys.float_info.max,
            -sys.float_info.max,
        ]
        for val in values:
            with self.subTest(raw_reward=val):
                actual = training_reward(val)
                self.assertIsInstance(actual, float)
                self.assertEqual(actual, float(val))
                self.assertEqual(training_reward(val, clip_abs=None), float(val))

    # ------------------------------------------------------------------
    # 3. Two-sided clipping (upper, lower, interior, exact boundaries)
    # ------------------------------------------------------------------

    def test_two_sided_clipping_bounds_and_interior(self) -> None:
        cases = [
            # Classic clip_abs=10 (S03 milestone: -13.3 -> -10.0)
            (-13.3, 10, -10.0),
            (-10.000001, 10, -10.0),
            (-10.0, 10, -10.0),
            (-9.999999, 10, -9.999999),
            (0.0, 10, 0.0),
            (9.999999, 10, 9.999999),
            (10.0, 10, 10.0),
            (10.000001, 10, 10.0),
            (42.5, 10, 10.0),
            # Fractional clip_abs
            (3.75, 2.5, 2.5),
            (-3.75, 2.5, -2.5),
            (2.5, 2.5, 2.5),
            (-2.5, 2.5, -2.5),
            (1.25, 2.5, 1.25),
            (-1.25, 2.5, -1.25),
            # Int raw_reward + int clip_abs returns float
            (15, 10, 10.0),
            (-15, 10, -10.0),
            (3, 10, 3.0),
            # Very small and very large finite clip_abs
            (1e-29, 1e-30, 1e-30),
            (-1e-29, 1e-30, -1e-30),
            (-2.66e-30, 1e-29, -2.66e-30),
            (1e305, 1e300, 1e300),
            (-1e305, 1e300, -1e300),
        ]
        for raw, clip_abs, expected in cases:
            with self.subTest(raw=raw, clip_abs=clip_abs):
                actual = training_reward(raw, clip_abs=clip_abs)
                self.assertIsInstance(actual, float)
                self.assertTrue(math.isfinite(actual))
                self.assertEqual(actual, expected)

    def test_clipping_does_not_mutate_qoe_step(self) -> None:
        step = score_step(300, 5, previous_kbps=300)
        self.assertAlmostEqual(step.raw_reward, -13.3, delta=1e-12)

        unclipped = training_reward(step.raw_reward)
        clipped = training_reward(step.raw_reward, clip_abs=10)
        self.assertAlmostEqual(unclipped, -13.3, delta=1e-12)
        self.assertEqual(clipped, -10.0)
        self.assertAlmostEqual(step.raw_reward, -13.3, delta=1e-12)

    # ------------------------------------------------------------------
    # 4. Deterministic behavior
    # ------------------------------------------------------------------

    def test_deterministic_behavior(self) -> None:
        first = training_reward(-13.3, clip_abs=10)
        for _ in range(20):
            _ = training_reward(25.0, clip_abs=2.5)
            with self.assertRaises(ValueError):
                training_reward(1.0, clip_abs=-1)
            self.assertEqual(training_reward(-13.3, clip_abs=10), first)

    # ------------------------------------------------------------------
    # 5. Invalid inputs & float overflow -> ValueError
    # ------------------------------------------------------------------

    def test_invalid_raw_reward_raises_value_error(self) -> None:
        bad_raws: list[object] = [
            float("nan"),
            float("inf"),
            float("-inf"),
            True,
            False,
            None,
            "1.0",
            Decimal("1.0"),
            Fraction(1, 2),
            complex(1.0, 0.0),
            # Large ints not representable as finite float must raise ValueError, not OverflowError.
            10**400,
            -(10**400),
        ]
        for bad in bad_raws:
            for clip_abs in (None, 10):
                with self.subTest(raw_reward=repr(bad), clip_abs=clip_abs):
                    with self.assertRaises(ValueError):
                        training_reward(bad, clip_abs=clip_abs)  # type: ignore[arg-type]

    def test_invalid_clip_abs_raises_value_error(self) -> None:
        bad_clips: list[object] = [
            0,
            0.0,
            -0.0,
            -1,
            -0.0001,
            -10.0,
            float("nan"),
            float("inf"),
            float("-inf"),
            True,
            False,
            "10",
            Decimal("10"),
            Fraction(10, 1),
            complex(10.0, 0.0),
            10**400,
            -(10**400),
        ]
        for bad_c in bad_clips:
            with self.subTest(clip_abs=repr(bad_c)):
                with self.assertRaises(ValueError):
                    training_reward(0.0, clip_abs=bad_c)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
