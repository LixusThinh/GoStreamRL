"""Tests for Markov outage injection and long-interval zeroing (S08A stress/assumption variants)."""

import unittest

from ml.environments.outage_injection import derive_seed, estimate_markov, inject
from ml.environments.trace_preprocess import convert_log
from scripts.build_dataset_manifest import zero_long_intervals


class MarkovTests(unittest.TestCase):
    def test_estimate_counts_runs(self):
        fit = estimate_markov([[5, 0, 0, 5, 5, 0, 5, 5, 5, 5]])
        self.assertEqual((fit["runs"], fit["outage_s"], fit["up_s"]), (2, 3, 7))
        self.assertAlmostEqual(fit["p_start"], 2 / 7)
        self.assertAlmostEqual(fit["p_end"], 2 / 3)

    def test_no_outage_cannot_be_fitted(self):
        with self.assertRaises(ValueError):
            estimate_markov([[1, 2, 3]])

    def test_inject_is_deterministic_copy_and_only_zeroes(self):
        base = tuple(range(1, 2001))
        a = inject(base, 0.01, 0.3, 7)
        self.assertEqual(a, inject(base, 0.01, 0.3, 7))
        self.assertNotEqual(a[0], inject(base, 0.01, 0.3, 8)[0])
        out, seconds, runs = a
        self.assertEqual(base, tuple(range(1, 2001)))
        self.assertEqual(seconds, sum(1 for v in out if v == 0))
        self.assertTrue(all(o in (0, b) for o, b in zip(out, base)))
        self.assertGreater(runs, 0)
        self.assertLessEqual(runs, seconds)

    def test_rates_match_parameters(self):
        out, seconds, runs = inject((1,) * 200000, 0.002, 0.35, 1)
        self.assertAlmostEqual(seconds / 200000, 0.002 / (0.002 + 0.35), delta=0.002)
        self.assertAlmostEqual(seconds / runs, 1 / 0.35, delta=0.5)

    def test_bad_probabilities(self):
        with self.assertRaises(ValueError):
            inject((1,), 0.0, 0.5, 1)

    def test_seed_depends_on_trace(self):
        self.assertNotEqual(derive_seed(1, "a"), derive_seed(1, "b"))


class ZeroLongTests(unittest.TestCase):
    def log(self, rows):
        return ("\n".join(f"1 {e} 0 0 {b} {d}" for e, b, d in rows) + "\n").encode()

    def test_only_long_rows_are_zeroed_and_counted(self):
        rows = [(1000, 1000, 1000), (2000, 1000, 1000), (3000, 1000, 1000), (4000, 1000, 1000), (14000, 7000, 10000)]
        data, discarded = zero_long_intervals(self.log(rows))
        self.assertEqual(discarded, 7000)
        _, (part,) = convert_log(data)
        self.assertEqual(part.seconds, (1000,) * 4 + (0,) * 10)

    def test_regular_log_unchanged_in_content(self):
        rows = [(i * 1000, 500, 1000) for i in range(1, 6)]
        data, discarded = zero_long_intervals(self.log(rows))
        self.assertEqual((discarded, convert_log(data)[1][0].seconds), (0, (500,) * 5))


if __name__ == "__main__":
    unittest.main()
