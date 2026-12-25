"""Differential replay of the RL adapter against the original ABR simulator."""
from collections import Counter
from fractions import Fraction
from itertools import product
from math import isclose
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.environments.abr import ABREnvironment
from ml.environments.rl import ACTIONS_KBPS, RLABREnvironment
from ml.environments.trace_clock import TraceExhausted


def check(ok, context):
    if not ok:
        raise AssertionError(context)


def verify_state(actual, obs, capacity):
    if obs is None:
        check(actual is None, actual)
        return
    expected = (obs.remaining_segments / 3, obs.buffer_s / capacity, obs.duration_s / capacity,
                (obs.previous_kbps or 0) / 4300, (obs.last_size_bytes or 0) / 2150000,
                (obs.last_download_s or 0) / 4, (obs.last_throughput_mbps or 0) / 4.3,
                (obs.last_stall_s or 0) / 4, obs.segment_index > 0,
                obs.last_throughput_mbps is not None, obs.segment_index > 0)
    check(isinstance(actual, tuple) and len(actual) == 11, actual)
    for x, y in zip(actual, expected):
        check(type(x) is float and isclose(x, y, rel_tol=1e-12), (actual, expected))


def main():
    check(ACTIONS_KBPS == (300, 750, 1200, 1850, 2850, 4300), ACTIONS_KBPS)
    sizes = (0, 62500, 125000, 300000, 900000, 3000000)
    video = [(sizes, 2), (sizes[::-1], 1), (sizes, 2)]
    counts = Counter()
    for rates, cap in [([0], 2), ([1, 0, 2, 3], 2), ([0.5, 0, 1] * 10, 5),
                       ([8] * 15, Fraction(11, 2))]:
        args = dict(start_s=Fraction(1, 4), capacity_s=cap, clip_abs=0.25)
        base = ABREnvironment(rates, video, **args)
        rl = RLABREnvironment(rates, video, **args)
        for actions in product(range(6), repeat=3):
            verify_state(rl.reset(), base.reset(), cap)
            for index, action in enumerate(actions):
                step = rl.step(action)
                check(step.segment_index == index and rl.state == step.state, step)
                try:
                    ref = base.step(action)
                except TraceExhausted:
                    check(step.truncated and not step.terminated and
                          (step.state, step.reward, step.raw_qoe) == (None, None, None), step)
                    counts["truncated"] += 1
                    try:
                        rl.result()
                    except RuntimeError:
                        break
                    raise AssertionError("partial result returned")
                verify_state(step.state, ref.observation, cap)
                check(step.terminated == ref.done and not step.truncated, step)
                check((step.reward, step.raw_qoe) == (ref.reward, ref.qoe.raw_reward), step)
            else:
                check(rl.result() == base.result(), actions)
                counts["terminated"] += 1
            try:
                rl.step(0)
            except RuntimeError:
                continue
            raise AssertionError("closed episode accepted another action")
    check(min(counts["terminated"], counts["truncated"]) > 0, counts)
    print("PASS", sum(counts.values()), counts)


if __name__ == "__main__":
    main()
