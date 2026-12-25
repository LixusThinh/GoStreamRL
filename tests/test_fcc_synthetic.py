import json
from pathlib import Path
import unittest

from ml.environments.fcc_synthetic import csv_bytes, generate, sample_level

TABLE = json.loads((Path(__file__).resolve().parents[1] / "datasets" / "manifests" / "fcc_distribution.json").read_text())
Q = TABLE["quantiles_mbps"]


class FccSyntheticTest(unittest.TestCase):
    def test_distribution_table(self):
        self.assertEqual(len(Q), 99)
        self.assertEqual(Q, sorted(Q))
        self.assertTrue(0.2 <= Q[0] and Q[-1] <= 6.0)

    def test_inverse_cdf(self):
        self.assertEqual(sample_level(0, Q), 0.2)
        self.assertEqual(sample_level(1, Q), 6.0)
        self.assertAlmostEqual(sample_level(0.5, Q), Q[49])
        self.assertTrue(sample_level(0.1, Q) < sample_level(0.9, Q))
        for bad in (-0.1, 1.1):
            with self.assertRaises(ValueError):
                sample_level(bad, Q)

    def test_generate_is_deterministic_and_positive(self):
        a = generate(2.0, 0.3, 0.95, 400, 7)
        self.assertEqual(a, generate(2.0, 0.3, 0.95, 400, 7))
        self.assertNotEqual(a, generate(2.0, 0.3, 0.95, 400, 8))
        self.assertTrue(all(v > 0 for v in a))
        self.assertEqual(len(a), 400)

    def test_zero_sigma_is_flat(self):
        self.assertEqual(set(generate(1.5, 0.0, 0.9, 10, 1)), {1.5})

    def test_rejects_bad_params(self):
        for args in ((0, 0.1, 0.9, 5, 1), (1, -1, 0.9, 5, 1), (1, 0.1, 1.0, 5, 1), (1, 0.1, 0.9, 0, 1)):
            with self.assertRaises(ValueError):
                generate(*args)
        self.assertEqual(csv_bytes((1.5,)), b"second,rate_mbps\n0,1.500000\n")


if __name__ == "__main__":
    unittest.main()
