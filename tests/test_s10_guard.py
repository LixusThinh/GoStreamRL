"""S10/S11 must never read test, OOD or external splits, and the split lock must match the manifests."""

import hashlib
import json
from pathlib import Path
import unittest

from ml.training import s10

ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = ROOT / "datasets" / "manifests"


class S10GuardTest(unittest.TestCase):
    def test_reserved_splits_are_refused(self):
        for split in ("test", "ood_test", "external_policy_induced", "synthetic"):
            with self.assertRaises(ValueError):
                s10.split_windows(split)

    def test_lock_hashes_match_manifests(self):
        lock = json.loads((MANIFESTS / "SPLIT_LOCK.json").read_text())
        self.assertEqual(lock["standard_window_s"], 240)
        self.assertTrue(lock["manifest_sha256"])
        for name, value in lock["manifest_sha256"].items():
            self.assertEqual(hashlib.sha256((MANIFESTS / name).read_bytes()).hexdigest(), value, name)


if __name__ == "__main__":
    unittest.main()
