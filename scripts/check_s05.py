"""Check causal ABR baselines using hand cases and exact threshold inequalities."""

import argparse
from dataclasses import replace
from fractions import Fraction as F
from itertools import product
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.environments.abr import ABREnvironment, Observation
from ml.environments.playback import simulate_playback
from ml.environments.trace_clock import TraceExhausted
from ml.evaluation.qoe import evaluate_qoe

LEVELS = (300, 750, 1200, 1850, 2850, 4300)
FIRST = Observation(0, 10, F(1), F(0), None, None, None, None, None)


def require(condition, label):
    if not condition:
        raise AssertionError(label)


def expect(error, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except error:
        return
    raise AssertionError(f"expected {error.__name__} from {fn}")


def rate_index(samples, window=5, safety=F(4, 5)):
    # Test feasibility of each bitrate without computing a mean.
    values = [x for x in samples if x is not None][-window:]
    if not values:
        return 0
    return sum(sum(F(rate) / x for x in values) <= len(values) * 1000 * safety
               for rate in LEVELS[1:])


def buffer_index(buffer, low=F(5), high=F(20)):
    return sum(buffer >= low + F(rate - 300, 4000) * (high - low)
               for rate in LEVELS[1:])


def reference(case):
    """Every representation has the same size in these hand-timed fixtures."""
    options = dict(start_s=F(case.get("start", 0)), capacity_s=F(case.get("capacity", 30)))
    pairs = list(zip(case["sizes"], map(F, case["durations"]), strict=True))
    playback = simulate_playback(case["rates"], pairs, **options)
    buffers = [F(0)] + [s.buffer_s for s in playback.steps[:-1]]
    measured = []
    for (size, _), step in zip(pairs, playback.steps, strict=True):
        elapsed = step.finish_s - step.request_s
        measured.append(F(8 * size, 1_000_000) / elapsed if size else None)
    name = case["name"]
    require(buffers == list(map(F, case["buffer_before"])), name + " buffer")
    require(measured == [F(x) if x is not None else None for x in case["measured"]],
            name + " measurements")
    require([buffer_index(b) for b in buffers] == case["linear"], name + " buffer decisions")
    require([rate_index(measured[:i]) for i in range(len(pairs))] == case["throughput"],
            name + " throughput decisions")
    return options, pairs, playback


def compare(case, ref, policies, run):
    options, pairs, playback = ref
    rows = [([size] * 6, duration) for size, duration in pairs]
    candidates = [(policies.ThroughputPolicy(), case["throughput"]),
                  (policies.LinearBufferPolicy(), case["linear"])]
    candidates.extend((policies.FixedPolicy(i), [i] * len(rows)) for i in range(6))
    for clip in (None, 0.25):
        env = ABREnvironment(case["rates"], rows, clip_abs=clip, **options)
        for policy, actions in candidates:
            expected = tuple(LEVELS[i] for i in actions)
            episode = run(env, policy)
            require(episode.bitrates_kbps == expected, (case["name"], policy, expected))
            require(episode.playback == playback, case["name"] + " playback")
            require(episode.qoe == evaluate_qoe(playback, expected), case["name"] + " QoE")


def check_runner(policies, run):
    # The first decision changes transfer time and the measurements that follow.
    rows = [([125000, 125000, 250000, 375000, 500000, 750000], 4)] * 3
    env = ABREnvironment([2, 0, 1, 4], rows)
    policy = policies.ThroughputPolicy()
    episode = run(env, policy)
    require(episode.bitrates_kbps == (300, 1200, 750), "adaptive sizes")
    require(episode == run(env, policy), "episode isolation")
    require(run(env, policies.FixedPolicy()).bitrates_kbps == (300,) * 3, "fixed default")

    class Recorder:
        def __init__(self, action):
            self.action = action
            self.events = []

        def reset(self):
            self.events.append("reset")

        def select_action(self, observation):
            require(type(observation) is Observation, "policy input")
            self.events.append(observation.segment_index)
            return self.action

    spy = Recorder(0)
    run(env, spy)
    require(spy.events == ["reset", 0, 1, 2], "policy call order")
    # The trace carries 875000 bytes. One 750000-byte transfer fits, two do not.
    for action, error, calls in ((5, TraceExhausted, [0, 1]), (False, ValueError, [0])):
        spy = Recorder(action)
        expect(error, run, env, spy)
        require(spy.events == ["reset", *calls], ("unexpected calls", spy.events))
    require(run(env, policy) == episode, "recovery after failed rollout")


def sweep(policies):
    epsilon = F(1, 10**40)
    boundaries = 0
    for i, rate in enumerate(LEVELS[1:], 1):
        for delta in (-epsilon, F(0), epsilon):
            expected = i - int(delta < 0)
            policy = policies.ThroughputPolicy()
            policy.select_action(FIRST)
            sample = F(rate, 800) + delta
            obs = replace(FIRST, segment_index=1, last_throughput_mbps=sample)
            require(policy.select_action(obs) == expected, ("rate", i, delta))
            level = F(5) + F(15 * (rate - 300), 4000) + delta
            obs = replace(FIRST, buffer_s=level)
            require(policies.LinearBufferPolicy().select_action(obs) == expected,
                    ("buffer", i, delta))
            boundaries += 2

    sequences = 0
    for window, safety in product((1, 2, 5), (F(4, 5), F(1))):
        policy = policies.ThroughputPolicy(window=window, safety=safety)
        for samples in product((None, F(1), F(4)), repeat=6):
            policy.reset()
            require(policy.select_action(FIRST) == 0, "startup")
            for index, x in enumerate(samples, 1):
                obs = replace(FIRST, segment_index=index, last_throughput_mbps=x)
                expected = rate_index(samples[:index], window, safety)
                actual = policy.select_action(obs)
                require(type(actual) is int and actual == expected,
                        (window, safety, samples, index))
                require(policy.select_action(obs) == actual, "repeated observation")
            sequences += 1
    print(f"PASS {boundaries} threshold checks and {sequences} throughput histories")


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fixtures-only", action="store_true")
    mode.add_argument("--sweep", action="store_true")
    args = parser.parse_args()
    cases = json.loads((ROOT / "tests/fixtures/s05_baselines.json").read_text(encoding="utf8"))
    refs = [reference(case) for case in cases]
    print(f"Verified {len(refs)} S05 references")
    if args.fixtures_only:
        print("Implementation not evaluated (--fixtures-only)")
        return
    from ml.agents import baselines
    from ml.evaluation.rollout import run_policy

    for case, ref in zip(cases, refs, strict=True):
        compare(case, ref, baselines, run_policy)
        print("PASS", case["name"])
    check_runner(baselines, run_policy)
    print("PASS variable sizes, reset, call order and failure propagation")
    if args.sweep:
        sweep(baselines)


if __name__ == "__main__":
    main()
