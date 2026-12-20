"""Verify nominal BOLA with independent crossover thresholds and S04 replay."""

from decimal import Context, Decimal, localcontext
from fractions import Fraction as F
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.agents.bola import NominalBolaPolicy
from ml.environments.abr import ABREnvironment, Observation
from ml.environments.trace_clock import TraceExhausted
from ml.evaluation.rollout import run_policy


def check(condition, case):
    if not condition:
        raise AssertionError(case)


def observe(buffer):
    return Observation(1, 2, F(4), buffer, 300, 125000, F(1), F(1), F(0))


def main():
    # Solve the intersection between adjacent rates with higher precision.
    rates = (300, 750, 1200, 1850, 2850, 4300)
    with localcontext(Context(prec=90)):
        logs = [F(Decimal(r).ln()) for r in rates]
    thresholds = []
    for i, (a, b) in enumerate(zip(rates, rates[1:])):
        cross = logs[i] - logs[0] - a * (logs[i+1] - logs[i]) / (b-a)
        thresholds.append((5 + cross) / (5 + logs[-1] - logs[0]))

    for target in (26, 0.1, F(11, 7)):
        policy = NominalBolaPolicy(target_s=target)
        scale = F(str(target))
        for index, point in enumerate(thresholds):
            for side in (-1, 1):
                buffer = scale * (point + side * F(1, 10**40))
                check(policy.select_action(observe(buffer)) == index + int(side > 0),
                      (target, index, side))
        for i in range(1201):
            ratio = F(i, 1000)
            expected = sum(ratio > point for point in thresholds)
            check(policy.select_action(observe(scale * ratio)) == expected, (target, i))
    print("PASS 30 crossover probes and 3603 buffer levels")

    policy = NominalBolaPolicy()
    for b, expected in zip((0, 14, 15, 18, 19, 21, 22, 26, 30),
                           (0, 0, 1, 2, 3, 4, 5, 5, 5), strict=True):
        check(policy.select_action(observe(F(b))) == expected, b)

    rows = [([125000] * 6, 4)] * 10
    env = ABREnvironment([1] * 12, rows, clip_abs=0.1)
    episode = run_policy(env, policy)
    check(episode.bitrates_kbps == (300,)*5 + (750,1850,4300,4300,4300), "trajectory")
    check(episode.playback.end_s == 41 and episode.playback.wait_s == 2, "drain")
    check(run_policy(env, policy) == episode, "reset")
    check(run_policy(ABREnvironment([1]*12, rows), policy) == episode, "clip")
    try:
        run_policy(ABREnvironment([1]*11, rows), policy)
    except TraceExhausted:
        pass
    else:
        raise AssertionError("expected exhaustion")
    print("PASS hand cases, reset, clip, waiting and exhaustion")


if __name__ == "__main__":
    main()
