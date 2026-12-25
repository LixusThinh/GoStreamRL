from itertools import product
import unittest

from ml.environments.abr import ABREnvironment, BITRATES_KBPS
from ml.evaluation.oracle import oracle_actions
from ml.evaluation.paired import Scenario, compare_baselines
from ml.evaluation.rollout import run_policy


class Replay:
    def __init__(self, actions):
        self.actions, self.i = actions, 0

    def reset(self):
        self.i = 0

    def select_action(self, observation):
        action = self.actions[self.i]
        self.i += 1
        return action


def segments(count, seconds=4):
    return tuple((tuple(b * 125 * seconds for b in BITRATES_KBPS), seconds) for _ in range(count))


def replay(rates, segs, actions, capacity=30):
    return run_policy(ABREnvironment(rates, segs, capacity_s=capacity), Replay(actions)).qoe.mean_qoe


class OracleTest(unittest.TestCase):
    def test_matches_exhaustive_search_and_exact_replay(self):
        rates = [5, 5, 0, 0, 3, 3, 6, 1, 1, 4, 4, 4, 2, 2, 8, 8, 8, 1, 1, 1, 6, 6, 6, 6]
        segs = segments(4)
        best = None
        for actions in product(range(6), repeat=4):
            try:
                value = replay(rates, segs, actions, 12)
            except Exception:
                continue
            best = value if best is None or value > best else best
        actions, mean = oracle_actions(rates, segs, 12)
        self.assertAlmostEqual(replay(rates, segs, actions, 12), mean, places=6)
        self.assertAlmostEqual(mean, best, places=2)

    def test_fast_link_picks_top_bitrate(self):
        actions, mean = oracle_actions([100] * 60, segments(8))
        self.assertEqual(actions, (5,) * 8)
        self.assertGreater(mean, 2.0)

    def test_infeasible_returns_none(self):
        self.assertIsNone(oracle_actions([0.01] * 10, segments(8)))

    def test_oracle_not_worse_than_baselines(self):
        rates = [3, 2, 1, 0.5, 4, 5, 2, 1, 6, 6, 3, 2] * 6
        segs = segments(10)
        comparison = compare_baselines([Scenario("w", rates, segs, 0, 30)])
        _, mean = oracle_actions(rates, segs)
        for summary in comparison.summaries:
            if summary.mean_qoe_per_segment is not None:
                self.assertGreaterEqual(mean + 1e-9, summary.mean_qoe_per_segment)


if __name__ == "__main__":
    unittest.main()
