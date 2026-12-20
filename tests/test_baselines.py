"""Independent specification tests for S05 baseline ABR policies."""

from decimal import Decimal
from fractions import Fraction
import inspect
from types import SimpleNamespace
import unittest

from ml.agents.baselines import FixedPolicy, LinearBufferPolicy, ThroughputPolicy
from ml.environments.abr import BITRATES_KBPS, Observation

EPS = Fraction(1, 10**30)


def make_obs(
    *,
    segment_index=0,
    remaining_segments=4,
    duration_s=Fraction(4),
    buffer_s=Fraction(0),
    previous_kbps=None,
    last_size_bytes=None,
    last_download_s=None,
    last_throughput_mbps=None,
    last_stall_s=None,
) -> Observation:
    """Build an S04 Observation directly from the S04 contract."""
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


def make_step_obs(
    segment_index: int,
    last_throughput_mbps: Fraction | None,
    *,
    remaining_segments: int = 10,
    duration_s: Fraction = Fraction(4),
    buffer_s: Fraction = Fraction(8),
    previous_kbps: int | None = None,
    last_size_bytes: int | None = None,
    last_download_s: Fraction | None = None,
    last_stall_s: Fraction | None = None,
) -> Observation:
    """Build an Observation for sequential ThroughputPolicy checks."""
    if segment_index == 0:
        return make_obs(
            segment_index=0,
            remaining_segments=remaining_segments,
            duration_s=duration_s,
            buffer_s=Fraction(0),
            previous_kbps=None,
            last_size_bytes=None,
            last_download_s=None,
            last_throughput_mbps=last_throughput_mbps,
            last_stall_s=None,
        )
    if previous_kbps is None:
        previous_kbps = 300
    if last_size_bytes is None:
        last_size_bytes = 0 if last_throughput_mbps is None else 125_000
    if last_download_s is None:
        last_download_s = Fraction(0) if last_throughput_mbps is None else Fraction(1)
    if last_stall_s is None:
        last_stall_s = Fraction(0)
    return make_obs(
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


class TestFixedPolicyContract(unittest.TestCase):
    """Specification tests for FixedPolicy."""

    def assertAction(self, actual, expected: int) -> None:
        self.assertIs(type(actual), int)
        self.assertEqual(actual, expected)

    def test_default_and_all_six_actions_including_first_observation(self) -> None:
        default_policy = FixedPolicy()
        obs0 = make_obs(segment_index=0, buffer_s=Fraction(0), last_throughput_mbps=None)
        obs1 = make_step_obs(1, Fraction(50), buffer_s=Fraction(25), previous_kbps=4300)

        self.assertAction(default_policy.select_action(obs0), 0)
        self.assertAction(default_policy.select_action(obs1), 0)
        self.assertIsNone(default_policy.reset())
        self.assertAction(default_policy.select_action(obs0), 0)

        for action in range(len(BITRATES_KBPS)):
            for policy in (FixedPolicy(action), FixedPolicy(action=action)):
                with self.subTest(action=action, policy=policy):
                    self.assertAction(policy.select_action(obs0), action)
                    self.assertAction(policy.select_action(obs1), action)
                    self.assertIsNone(policy.reset())
                    self.assertAction(policy.select_action(obs0), action)

    def test_invalid_action_and_non_observation_rejected(self) -> None:
        for bad_action in (
            -1,
            6,
            300,
            True,
            False,
            0.0,
            1.0,
            Fraction(1),
            "0",
            None,
            Decimal("1"),
        ):
            with self.subTest(bad_action=bad_action):
                with self.assertRaises(ValueError):
                    FixedPolicy(action=bad_action)

        policy = FixedPolicy(action=3)
        fake_obs = SimpleNamespace(
            segment_index=0,
            remaining_segments=1,
            duration_s=Fraction(4),
            buffer_s=Fraction(0),
            previous_kbps=None,
            last_size_bytes=None,
            last_download_s=None,
            last_throughput_mbps=None,
            last_stall_s=None,
        )
        for bad_obs in (None, 0, "obs", {}, (), fake_obs):
            with self.subTest(bad_obs=bad_obs):
                with self.assertRaises(ValueError):
                    policy.select_action(bad_obs)

    def test_interleaved_instances_are_independent(self) -> None:
        p_low = FixedPolicy(action=1)
        p_high = FixedPolicy(action=5)
        obs = make_obs()
        self.assertAction(p_low.select_action(obs), 1)
        self.assertAction(p_high.select_action(obs), 5)
        p_low.reset()
        self.assertAction(p_high.select_action(obs), 5)
        self.assertAction(p_low.select_action(obs), 1)


class TestThroughputPolicyContract(unittest.TestCase):
    """Specification tests for ThroughputPolicy."""

    def assertAction(self, actual, expected: int) -> None:
        self.assertIs(type(actual), int)
        self.assertEqual(actual, expected)

    def test_constructor_signature_is_keyword_only_with_expected_defaults(self) -> None:
        sig = inspect.signature(ThroughputPolicy.__init__)
        params = list(sig.parameters.values())[1:]
        self.assertEqual([p.name for p in params], ["window", "safety"])
        self.assertTrue(all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in params))
        with self.assertRaises(TypeError):
            ThroughputPolicy(5)
        with self.assertRaises(TypeError):
            ThroughputPolicy(5, Fraction(4, 5))

    def test_constructor_validation_rejects_invalid_window_and_safety(self) -> None:
        for bad_window in (0, -1, -5, True, False, 1.0, 5.0, Fraction(5), "5", None, Decimal("5")):
            with self.subTest(bad_window=bad_window):
                with self.assertRaises(ValueError):
                    ThroughputPolicy(window=bad_window)

        for bad_safety in (
            0,
            0.0,
            Fraction(0),
            -1,
            -0.5,
            Fraction(-1, 10**30),
            Fraction(1) + EPS,
            1.0000001,
            2,
            True,
            False,
            float("nan"),
            float("inf"),
            float("-inf"),
            "0.8",
            None,
            Decimal("0.8"),
        ):
            with self.subTest(bad_safety=bad_safety):
                with self.assertRaises(ValueError):
                    ThroughputPolicy(safety=bad_safety)

        # Valid edge values: safety == 1 (int/float/Fraction) and tiny positive Fraction.
        for valid_safety in (1, 1.0, Fraction(1), EPS, 0.8):
            with self.subTest(valid_safety=valid_safety):
                policy = ThroughputPolicy(window=1, safety=valid_safety)
                self.assertAction(policy.select_action(make_step_obs(0, None)), 0)

    def test_all_six_action_thresholds_exact_and_both_sides_default_safety(self) -> None:
        # With default safety = 4/5, single-sample budget = 800 * x kbps.
        # Exact threshold x_k = BITRATES_KBPS[k] / 800.
        thresholds = [
            (Fraction(3, 8), 0, 0),      # 300 kbps (below 300 still 0)
            (Fraction(15, 16), 0, 1),    # 750 kbps
            (Fraction(3, 2), 1, 2),      # 1200 kbps
            (Fraction(37, 16), 2, 3),    # 1850 kbps
            (Fraction(57, 16), 3, 4),    # 2850 kbps
            (Fraction(43, 8), 4, 5),     # 4300 kbps
        ]
        for exact_x, below_action, at_or_above_action in thresholds:
            for label, sample, expected in (
                ("below", exact_x - EPS, below_action),
                ("exact", exact_x, at_or_above_action),
                ("above", exact_x + EPS, at_or_above_action),
            ):
                with self.subTest(exact_x=exact_x, label=label):
                    policy = ThroughputPolicy()
                    self.assertAction(policy.select_action(make_step_obs(0, None)), 0)
                    self.assertAction(policy.select_action(make_step_obs(1, sample)), expected)

        # Very low and very high throughput samples, including huge/tiny Fractions without float overflow.
        for sample, expected in (
            (Fraction(1, 10**5000), 0),
            (EPS, 0),
            (Fraction(1, 10), 0),
            (Fraction(1000), 5),
            (Fraction(10**5000), 5),
        ):
            with self.subTest(sample=sample):
                policy = ThroughputPolicy()
                self.assertAction(policy.select_action(make_step_obs(0, None)), 0)
                self.assertAction(policy.select_action(make_step_obs(1, sample)), expected)

    def test_float_safety_uses_exact_decimal_fraction_not_binary_float(self) -> None:
        # In IEEE-754 float64, Fraction(0.8) > 4/5 while Fraction(str(0.8)) == 4/5.
        # At x = 15/16 - 1e-18: exact 4/5 -> budget < 750 -> action 0;
        # binary Fraction(0.8) would give budget > 750 -> action 1.
        p_08 = ThroughputPolicy(safety=0.8)
        self.assertAction(p_08.select_action(make_step_obs(0, None)), 0)
        self.assertAction(
            p_08.select_action(make_step_obs(1, Fraction(15, 16) - Fraction(1, 10**18))),
            0,
        )

        # In IEEE-754 float64, Fraction(0.3) < 3/10 while Fraction(str(0.3)) == 3/10.
        # At x = 5/2: exact 3/10 -> 1000 * 3/10 * 5/2 = 750 -> action 1;
        # binary Fraction(0.3) would give budget < 750 -> action 0.
        p_03 = ThroughputPolicy(safety=0.3)
        self.assertAction(p_03.select_action(make_step_obs(0, None)), 0)
        self.assertAction(p_03.select_action(make_step_obs(1, Fraction(5, 2))), 1)

        # Multi-sample exact threshold with float safety = 0.9 (binary > 9/10).
        # x1 = 19/4, x2 = 19/8 => H = 2 / (4/19 + 8/19) = 19/6 => 900 * 19/6 = 2850 kbps.
        for delta, expected in (
            (-Fraction(1, 10**20), 3),
            (Fraction(0), 4),
            (Fraction(1, 10**20), 4),
        ):
            with self.subTest(delta=delta):
                p_09 = ThroughputPolicy(window=2, safety=0.9)
                self.assertAction(p_09.select_action(make_step_obs(0, None)), 0)
                self.assertAction(p_09.select_action(make_step_obs(1, Fraction(19, 4))), 4)
                self.assertAction(
                    p_09.select_action(make_step_obs(2, Fraction(19, 8) + delta)),
                    expected,
                )

    def test_harmonic_mean_eviction_none_preservation_and_nominal_bitrate_ignored(self) -> None:
        # window=3, safety=3/4 (factor = 750).
        # Samples [1, 2, 6]:
        #   Harmonic mean H = 3 / (1 + 1/2 + 1/6) = 9/5 -> budget = 1350 -> action 2 (1200).
        #   (Arithmetic mean would be 3 -> budget = 2250 -> action 3.)
        policy = ThroughputPolicy(window=3, safety=Fraction(3, 4))
        self.assertAction(policy.select_action(make_step_obs(0, None)), 0)
        # 0-byte download at index 1 with high nominal previous_kbps=4300: still no samples -> 0.
        self.assertAction(
            policy.select_action(make_step_obs(1, None, previous_kbps=4300)),
            0,
        )
        # Sample 1: [1], H=1, budget=750 -> action 1 (even if previous_kbps=4300).
        self.assertAction(
            policy.select_action(make_step_obs(2, Fraction(1), previous_kbps=4300)),
            1,
        )
        # Sample 2: [1, 2], H=4/3, budget=1000 -> action 1.
        self.assertAction(
            policy.select_action(make_step_obs(3, Fraction(2), previous_kbps=300)),
            1,
        )
        # Sample 3: [1, 2, 6], H=9/5, budget=1350 -> action 2.
        self.assertAction(
            policy.select_action(make_step_obs(4, Fraction(6), previous_kbps=300)),
            2,
        )
        # 0-byte downloads (None) MUST NOT add or evict existing [1, 2, 6].
        self.assertAction(
            policy.select_action(make_step_obs(5, None, previous_kbps=4300)),
            2,
        )
        self.assertAction(
            policy.select_action(make_step_obs(6, None, previous_kbps=300)),
            2,
        )
        # Sample 4: 6 evicts 1 -> [2, 6, 6], H = 3 / (5/6) = 18/5 -> budget = 2700 -> action 3.
        self.assertAction(
            policy.select_action(make_step_obs(7, Fraction(6), previous_kbps=300)),
            3,
        )
        # Sample 5: 6 evicts 2 -> [6, 6, 6], H = 6 -> budget = 4500 -> action 5.
        self.assertAction(
            policy.select_action(make_step_obs(8, Fraction(6), previous_kbps=300)),
            5,
        )

    def test_window_one_replaces_immediately_and_preserves_on_none(self) -> None:
        policy = ThroughputPolicy(window=1, safety=1)
        self.assertAction(policy.select_action(make_step_obs(0, None)), 0)
        self.assertAction(policy.select_action(make_step_obs(1, Fraction(5))), 5)
        self.assertAction(policy.select_action(make_step_obs(2, None)), 5)
        self.assertAction(policy.select_action(make_step_obs(3, Fraction(3, 4))), 1)
        self.assertAction(policy.select_action(make_step_obs(4, None)), 1)

    def test_repeated_same_observation_does_not_double_count_sample(self) -> None:
        # window=2, default safety=4/5.
        policy = ThroughputPolicy(window=2, safety=Fraction(4, 5))
        obs0 = make_step_obs(0, None)
        obs1 = make_step_obs(1, Fraction(1))
        obs2 = make_step_obs(2, Fraction(4))
        obs2_equal = make_step_obs(2, Fraction(4))

        self.assertAction(policy.select_action(obs0), 0)
        self.assertAction(policy.select_action(obs0), 0)
        self.assertAction(policy.select_action(obs1), 1)
        # [1, 4] -> H = 8/5 -> budget = 1280 -> action 2.
        # If repeated obs2 were double-counted, history would become [4, 4] -> budget = 3200 -> 4.
        self.assertAction(policy.select_action(obs2), 2)
        for _ in range(4):
            self.assertAction(policy.select_action(obs2), 2)
        self.assertAction(policy.select_action(obs2_equal), 2)
        # Following 0-byte observation still sees [1, 4] -> action 2.
        self.assertAction(policy.select_action(make_step_obs(3, None)), 2)

    def test_out_of_order_changed_obs_invalid_fields_raise_and_preserve_history(self) -> None:
        policy = ThroughputPolicy(window=2, safety=Fraction(4, 5))

        # Before segment 0: non-zero index or non-None throughput at 0 must fail and keep state fresh.
        with self.assertRaises(ValueError):
            policy.select_action(make_step_obs(1, Fraction(4)))
        with self.assertRaises(ValueError):
            policy.select_action(make_step_obs(0, Fraction(4)))
        with self.assertRaises(ValueError):
            policy.select_action(None)

        # Valid start at index 0.
        obs0 = make_step_obs(0, None, buffer_s=Fraction(0))
        self.assertAction(policy.select_action(obs0), 0)
        # Changed observation at index 0 must raise and keep state at index 0.
        with self.assertRaises(ValueError):
            policy.select_action(make_step_obs(0, None, duration_s=Fraction(2)))
        with self.assertRaises(ValueError):
            policy.select_action(make_step_obs(0, Fraction(2)))

        # Advance to index 1 (sample = 1) and index 2 (sample = 4) -> history [1, 4], action 2.
        obs1 = make_step_obs(1, Fraction(1))
        obs2 = make_step_obs(2, Fraction(4))
        self.assertAction(policy.select_action(obs1), 1)
        self.assertAction(policy.select_action(obs2), 2)

        # Every invalid call below must raise ValueError without corrupting history [1, 4] or index 2.
        invalid_observations = [
            ("non_observation", SimpleNamespace(segment_index=3, last_throughput_mbps=Fraction(4))),
            ("skip_step", make_step_obs(4, Fraction(4))),
            ("backward_step_1", obs1),
            ("backward_step_0", obs0),
            ("changed_throughput_same_index", make_step_obs(2, Fraction(8))),
            ("changed_buffer_same_index", make_step_obs(2, Fraction(4), buffer_s=Fraction(9))),
            ("changed_duration_same_index", make_step_obs(2, Fraction(4), duration_s=Fraction(2))),
            ("negative_index", make_obs(segment_index=-1, last_throughput_mbps=Fraction(4))),
            ("bool_index", make_obs(segment_index=True, last_throughput_mbps=Fraction(4))),
            ("float_index", make_obs(segment_index=3.0, last_throughput_mbps=Fraction(4))),
            ("str_index", make_obs(segment_index="3", last_throughput_mbps=Fraction(4))),
            ("zero_fraction_tp", make_obs(segment_index=3, last_throughput_mbps=Fraction(0))),
            ("neg_fraction_tp", make_obs(segment_index=3, last_throughput_mbps=-EPS)),
            ("float_tp", make_obs(segment_index=3, last_throughput_mbps=4.0)),
            ("int_tp", make_obs(segment_index=3, last_throughput_mbps=4)),
            ("bool_tp", make_obs(segment_index=3, last_throughput_mbps=True)),
            ("str_tp", make_obs(segment_index=3, last_throughput_mbps="4")),
        ]
        for label, bad_obs in invalid_observations:
            with self.subTest(label=label):
                with self.assertRaises(ValueError):
                    policy.select_action(bad_obs)

        # History [1, 4] and last observation obs2 are completely intact.
        self.assertAction(policy.select_action(obs2), 2)
        self.assertAction(policy.select_action(make_step_obs(3, None)), 2)

        # Reset wipes history and restarts at segment_index 0.
        self.assertIsNone(policy.reset())
        with self.assertRaises(ValueError):
            policy.select_action(make_step_obs(1, Fraction(10)))
        self.assertAction(policy.select_action(make_step_obs(0, None)), 0)
        # 0-byte at index 1 proves old [1, 4] samples were cleared.
        self.assertAction(policy.select_action(make_step_obs(1, None)), 0)

    def test_interleaved_instances_do_not_share_state(self) -> None:
        fast = ThroughputPolicy(window=2, safety=Fraction(4, 5))
        slow = ThroughputPolicy(window=2, safety=Fraction(4, 5))

        self.assertAction(fast.select_action(make_step_obs(0, None)), 0)
        self.assertAction(slow.select_action(make_step_obs(0, None)), 0)

        self.assertAction(fast.select_action(make_step_obs(1, Fraction(10))), 5)
        self.assertAction(slow.select_action(make_step_obs(1, Fraction(1, 2))), 0)

        # Advance fast to index 2 while slow stays at index 1.
        self.assertAction(fast.select_action(make_step_obs(2, Fraction(10))), 5)
        self.assertAction(slow.select_action(make_step_obs(2, Fraction(1, 2))), 0)

        # Resetting fast does not affect slow.
        fast.reset()
        self.assertAction(slow.select_action(make_step_obs(3, None)), 0)
        self.assertAction(fast.select_action(make_step_obs(0, None)), 0)


class TestLinearBufferPolicyContract(unittest.TestCase):
    """Specification tests for LinearBufferPolicy."""

    def assertAction(self, actual, expected: int) -> None:
        self.assertIs(type(actual), int)
        self.assertEqual(actual, expected)

    def test_constructor_signature_is_keyword_only_with_expected_defaults(self) -> None:
        sig = inspect.signature(LinearBufferPolicy.__init__)
        params = list(sig.parameters.values())[1:]
        self.assertEqual([p.name for p in params], ["low_s", "high_s"])
        self.assertTrue(all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in params))
        with self.assertRaises(TypeError):
            LinearBufferPolicy(5, 20)

    def test_constructor_validation_rejects_invalid_bounds(self) -> None:
        invalid_pairs = [
            (-1, 20),
            (-EPS, 20),
            (-0.1, 20),
            (5, 5),
            (0, 0),
            (20, 5),
            (Fraction(10), Fraction(10) - EPS),
            (True, 20),
            (False, 20),
            (5, True),
            (float("nan"), 20),
            (5, float("inf")),
            (float("-inf"), 20),
            ("5", 20),
            (5, "20"),
            (None, 20),
            (5, None),
            (Decimal("5"), 20),
        ]
        for low_s, high_s in invalid_pairs:
            with self.subTest(low_s=low_s, high_s=high_s):
                with self.assertRaises(ValueError):
                    LinearBufferPolicy(low_s=low_s, high_s=high_s)

        # Valid tight bounds starting at 0.
        policy = LinearBufferPolicy(low_s=0, high_s=EPS)
        self.assertAction(policy.select_action(make_obs(buffer_s=Fraction(0))), 0)
        self.assertAction(policy.select_action(make_obs(buffer_s=EPS)), 5)

    def test_default_bounds_all_six_thresholds_exact_and_both_sides(self) -> None:
        # Default low_s=5, high_s=20: budget = 300 + 4000 * (B - 5) / 15.
        # Exact transition points B_k = 5 + 3 * (BITRATES_KBPS[k] - 300) / 800.
        policy = LinearBufferPolicy()
        thresholds = [
            (Fraction(5), 0, 0),          # 300 kbps
            (Fraction(107, 16), 0, 1),    # 750 kbps (6.6875 s; linear action index would pick 0)
            (Fraction(67, 8), 1, 2),      # 1200 kbps (8.375 s; linear action index would pick 1)
            (Fraction(173, 16), 2, 3),    # 1850 kbps (10.8125 s; linear action index would pick 1)
            (Fraction(233, 16), 3, 4),    # 2850 kbps (14.5625 s; linear action index would pick 3)
            (Fraction(20), 4, 5),         # 4300 kbps
        ]
        for exact_b, below_action, at_or_above_action in thresholds:
            for label, buf, expected in (
                ("below", exact_b - EPS, below_action),
                ("exact", exact_b, at_or_above_action),
                ("above", exact_b + EPS, at_or_above_action),
            ):
                with self.subTest(exact_b=exact_b, label=label):
                    self.assertAction(policy.select_action(make_obs(buffer_s=buf)), expected)

        # Extremes and midpoint example from spec (B = 12.5 s -> 2300 kbps -> action 3).
        for buf, expected in (
            (Fraction(0), 0),
            (Fraction(4), 0),
            (Fraction(25, 2), 3),
            (Fraction(100), 5),
        ):
            with self.subTest(buf=buf):
                self.assertAction(policy.select_action(make_obs(buffer_s=buf)), expected)

    def test_custom_float_bounds_use_exact_decimal_fraction(self) -> None:
        # low_s = 0.1 = 1/10, high_s = 0.3 = 3/10 => span = 1/5.
        # budget = 300 + 20000 * (B - 1/10).
        # At B = 49/400: 20000 * (9/400) = 450 => budget = 750 -> action 1.
        # Binary IEEE-754 Fraction(0.1) > 1/10 and Fraction(0.3) < 3/10 would give budget < 750 -> 0.
        policy = LinearBufferPolicy(low_s=0.1, high_s=0.3)
        self.assertAction(policy.select_action(make_obs(buffer_s=Fraction(49, 400) - EPS)), 0)
        self.assertAction(policy.select_action(make_obs(buffer_s=Fraction(49, 400))), 1)
        self.assertAction(policy.select_action(make_obs(buffer_s=Fraction(3, 10) - EPS)), 4)
        self.assertAction(policy.select_action(make_obs(buffer_s=Fraction(3, 10))), 5)

    def test_validation_and_interleaved_instances(self) -> None:
        p1 = LinearBufferPolicy(low_s=2, high_s=10)
        p2 = LinearBufferPolicy(low_s=10, high_s=20)
        obs = make_obs(buffer_s=Fraction(10))

        self.assertAction(p1.select_action(obs), 5)
        self.assertAction(p2.select_action(obs), 0)
        self.assertIsNone(p1.reset())
        self.assertAction(p1.select_action(obs), 5)
        self.assertAction(p2.select_action(obs), 0)

        # Reject non-Observation and invalid buffer_s values.
        for bad_obs in (
            None,
            {},
            SimpleNamespace(buffer_s=Fraction(10)),
            make_obs(buffer_s=-EPS),
            make_obs(buffer_s=Fraction(-1)),
            make_obs(buffer_s=10),
            make_obs(buffer_s=10.0),
            make_obs(buffer_s=True),
            make_obs(buffer_s=None),
        ):
            with self.subTest(bad_obs=bad_obs):
                with self.assertRaises(ValueError):
                    p1.select_action(bad_obs)


if __name__ == "__main__":
    unittest.main()
