"""Synthetic checks for paired evaluation, including incomplete comparisons."""

from fractions import Fraction as F
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.evaluation.paired import Scenario, compare_baselines


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def main():
    single = Scenario("single", [2], [([125000] * 6, 4)], start_s=F(1, 2))
    outage = Scenario("outage", [1, 0, 0, 0, 0, 0, 1],
                      [([125000] * 6, 1), ([125000] * 6, 2)])
    partial = Scenario("partial", [2], [([125000] * 6, 4),
                                       ([125000, 0, 125001, 0, 0, 0], 4)])
    offline = Scenario("offline", [0], [([1] * 6, 1)])
    cases = [single, partial, outage, offline]
    result = compare_baselines(cases)
    check(result == compare_baselines(cases), "repeatability")
    check(result.summaries == compare_baselines(cases[::-1]).summaries, "order")
    check(result.matched_names == ("single", "outage"), "matched set")
    names = ("FixedPolicy", "ThroughputPolicy", "LinearBufferPolicy", "NominalBolaPolicy")
    check([(r.scenario, r.policy) for r in result.rows] ==
          [(c.name, n) for c in cases for n in names], "row order")
    for row in result.rows:
        failed = row.scenario == "partial" and row.policy == "ThroughputPolicy"
        index = 0 if row.scenario == "offline" else 1 if failed else None
        check(row.exhausted_at == index and (row.episode is None) == (index is not None),
              "failure index")
    for s in result.summaries:
        adaptive = s.policy == "ThroughputPolicy"
        check(s.completed == (2 if adaptive else 3) and s.completed + s.exhausted == 4,
              "completion counts")
        check(s.matched == 2 and s.mean_rebuffer_ratio == F(5, 16), "ratio")
        check(s.mean_bitrate_kbps == (F(825, 2) if adaptive else 300), "bitrate")
        check(s.mean_switch_count == (F(1, 2) if adaptive else 0), "switches")
        check(s.mean_startup_s == F(3, 4), "startup")
        check(abs(s.mean_qoe_per_segment + 3.325) < 1e-12, "QoE")
    empty = compare_baselines([partial, offline])
    for s in empty.summaries:
        check(s.matched == 0 and all(x is None for x in (
            s.mean_qoe_per_segment, s.mean_bitrate_kbps, s.mean_rebuffer_ratio,
            s.mean_startup_s, s.mean_switch_count)), "undefined means")
    print("PASS 16 replays, matched means, order, repeatability and empty intersection")


if __name__ == "__main__":
    main()
