"""Check the online ABR environment against hand timelines and S02/S03."""
import argparse
from dataclasses import fields, is_dataclass
from fractions import Fraction as F
from itertools import product
import json
from math import log
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.environments.playback import simulate_playback
from ml.environments.trace_clock import TraceExhausted
from ml.evaluation.qoe import evaluate_qoe

LEVELS = (300, 750, 1200, 1850, 2850, 4300)
OBS = ("segment_index", "remaining_segments", "duration_s", "buffer_s",
       "previous_kbps", "last_size_bytes", "last_download_s",
       "last_throughput_mbps", "last_stall_s")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def expect(error, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except error as exc:
        require(type(exc) is error, f"expected {error}, got {type(exc)}")
        return
    raise AssertionError(f"expected {error.__name__} from {fn.__name__}")


def exact(actual, expected, label):
    """Equality alone does not distinguish Fraction(0), 0.0 and False."""
    require(type(actual) is type(expected) and actual == expected,
            f"{label}: expected {expected!r}, got {actual!r}")
    if is_dataclass(expected):
        for field in fields(expected):
            exact(getattr(actual, field.name), getattr(expected, field.name),
                  f"{label}.{field.name}")
    elif isinstance(expected, tuple):
        for i, (a, b) in enumerate(zip(actual, expected, strict=True)):
            exact(a, b, f"{label}[{i}]")


def snapshot(obj, cls, names, values):
    require(type(obj) is cls and is_dataclass(obj) and cls.__dataclass_params__.frozen,
            f"expected frozen {cls.__name__}")
    require(tuple(f.name for f in fields(obj)) == names, f"{cls.__name__} schema")
    for name, value in zip(names, values, strict=True):
        exact(getattr(obj, name), value, name)


def reference(case):
    rows = list(zip(case["sizes"], map(F, case["durations"]), strict=True))
    options = dict(start_s=F(case.get("start", 0)), capacity_s=F(case.get("capacity", 30)))
    actions = case["actions"]
    sizes = [row[a] for (row, _), a in zip(rows, actions, strict=True)]
    exact(sizes, case["selected"], "action mapping")
    selected = list(zip(sizes, map(F, case["durations"]), strict=True))
    playback = simulate_playback(case["rates"], selected, **options)
    for name, key in (("finish_s", "finishes"), ("stall_s", "stalls"), ("wait_s", "waits")):
        exact(tuple(getattr(s, name) for s in playback.steps), tuple(map(F, case[key])), key)
    exact(playback.end_s, F(case["end"]), "end")
    bitrates = tuple(LEVELS[a] for a in actions)
    return rows, options, playback, bitrates, evaluate_qoe(playback, bitrates)


def compare(abr, case, ref):
    rows, options, playback, bitrates, qoe = ref
    clip = case.get("clip")
    env = abr.ABREnvironment(case["rates"], rows, **options, clip_abs=clip)
    first = env.observation
    expect(RuntimeError, env.result)
    obs = env.reset()
    exact(obs, first, "initial observation")
    history = (None,) * 5
    buffer = F(0)
    for i, action in enumerate(case["actions"]):
        snapshot(obs, abr.Observation, OBS, (i, len(rows)-i, rows[i][1], buffer, *history))
        exact(env.observation, obs, "current observation")
        step = env.step(action)
        timing = playback.steps[i]
        score = qoe.steps[i]
        reward = score.raw_reward
        if clip is not None:
            reward = float(max(-clip, min(clip, reward)))
        done = i + 1 == len(rows)
        snapshot(step, abr.StepResult, ("observation", "playback", "qoe", "reward", "done"),
                 (None if done else env.observation, timing, score, reward, done))
        size = case["selected"][i]
        elapsed = timing.finish_s - timing.request_s
        mbps = F(8 * size, 1_000_000) / elapsed if elapsed else None
        history = (bitrates[i], size, elapsed, mbps, timing.stall_s)
        buffer = timing.buffer_s
        obs = step.observation
    exact(env.observation, None, "terminal observation")
    expect(RuntimeError, env.step, 0)
    episode = env.result()
    snapshot(episode, abr.EpisodeResult, ("bitrates_kbps", "playback", "qoe"),
             (bitrates, playback, qoe))
    exact(env.reset(), first, "reset")
    expect(RuntimeError, env.result)
    for action in case["actions"]:
        env.step(action)
    exact(env.result(), episode, "replay")


def check_boundaries(Env):
    # Same prefix and manifest timings, different unchosen cells and future network.
    rates = [1, 1]
    rows = [([125000] * 6, 1), ([125000] * 6, 1)]
    a = Env(rates, rows)
    b = Env([1, 0, 2], [([125000, 0, 1, 2, 3, 4], 1), ([999] * 6, 1)])
    rates[0] = 0
    rows[0][0][0] = 1
    rows.clear()
    exact(a.observation, b.observation, "causal reset")
    for invalid in (-1, 6, 300, 1.0, True, None, "0"):
        expect(ValueError, a.step, invalid)
        exact(a.observation, b.observation, "invalid action")
    exact(a.step(0), b.step(0), "causal prefix and input snapshot")
    exact(a.step(0).playback.finish_s, F(2), "input snapshot")
    require(b.step(0).playback.finish_s > 2, "suffix must diverge")

    row = ([0, 125000, 125001, 0, 0, 0], 1)
    env = Env([1], [row, row])
    env.step(0)
    before = env.observation
    expect(TraceExhausted, env.step, 2)
    exact(env.observation, before, "exhaustion rollback")
    expect(RuntimeError, env.result)
    env.step(1)
    exact(env.result().bitrates_kbps, (300, 750), "retry history")
    env = Env([0], [row, row], start_s=1, capacity_s=1)
    env.step(0)
    expect(TraceExhausted, env.step, 0)
    expect(RuntimeError, env.result)

    tiny = F(1, 10**325)
    env = Env([1, 1], [(row[0], 1-tiny), row])
    env.step(1)
    before = env.observation
    expect(ValueError, env.step, 1)
    exact(env.observation, before, "S03 failure rollback")
    env.step(0)
    exact(env.result().bitrates_kbps, (750, 300), "score retry history")

    for value in (-1, True, 2.0, "2"):
        expect(ValueError, Env, [0], [row, ([0]*5 + [value], 1)])
    for bad in ([], [([0]*5, 1)], [row, ([0]*6, 31)], [([0]*6, False)]):
        expect(ValueError, Env, [1], bad)
    for bad in (dict(start_s=2), dict(capacity_s=0), dict(clip_abs=float("nan"))):
        expect(ValueError, Env, [1], [row], **bad)


def sweep(Env):
    """Compare every three-action prefix with batch playback on six networks."""
    scenarios = [
        ([1, 0, 0, 1, 1, 0, 2, 1, 0, 2], 0, 3, None),
        ([0.3, 0.3, 0, 0, 0.1, 0, 2, 2, 2, 2], 0.1, 2, 0.25),
        ([0.1 + 0.7, 4, 0, 0, 4], 0, 30, 10),
        ([1, 1], F(1, 3), 2, None),
        ([0], 1, 3, 1),
        ([2] * 10, F(2, 7), F(9, 4), 1),
    ]
    rows = [
        ([0, 1, 37500, 100000, 125000, 250000], F(3, 2)),
        ([500000, 0, 1, 125000, 150000, 250000], 2),
        ([125001, 0, 100000, 1, 37500, 250000], F(3, 4)),
    ]
    complete = exhausted = steps = 0
    for rates, start, capacity, clip in scenarios:
        options = dict(start_s=start, capacity_s=capacity)
        env = Env(rates, rows, clip_abs=clip, **options)
        for actions in product(range(len(LEVELS)), repeat=len(rows)):
            env.reset()
            selected, bitrates = [], []
            for i, action in enumerate(actions):
                label = f"start={start} capacity={capacity} actions={actions} index={i}"
                before = env.observation
                selected.append((rows[i][0][action], rows[i][1]))
                current = LEVELS[action]
                previous = bitrates[-1] if bitrates else current
                bitrates.append(current)
                try:
                    playback = simulate_playback(rates, selected, **options)
                except TraceExhausted:
                    expect(TraceExhausted, env.step, action)
                    exact(env.observation, before, label)
                    expect(RuntimeError, env.result)
                    exhausted += 1
                    break
                qoe = evaluate_qoe(playback, bitrates)
                step = env.step(action)
                exact(step.playback, playback.steps[-1], label)
                exact(step.qoe, qoe.steps[-1], label)
                exact(step.done, i == len(rows) - 1, label)
                # Independent form of quality minus switching penalty.
                raw = log(F(min(current, previous)**2, 300 * previous))
                raw -= float(F(133, 50) * playback.steps[-1].stall_s)
                reward = raw if clip is None else max(-clip, min(clip, raw))
                require(abs(step.qoe.raw_reward - raw) < 1e-12, label)
                require(abs(step.reward - reward) < 1e-12, label)
                steps += 1
            else:
                result = env.result()
                exact(result.playback, playback, label)
                exact(result.qoe, qoe, label)
                exact(result.bitrates_kbps, tuple(bitrates), label)
                complete += 1
    exact((complete, exhausted, steps), (835, 461, 2797), "sweep coverage")
    print(f"PASS sweep: {complete} complete, {exhausted} exhausted, {steps} successful steps")


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fixtures-only", action="store_true")
    mode.add_argument("--sweep", action="store_true", help="also check all 1296 short episodes")
    args = parser.parse_args()
    cases = json.loads((ROOT / "tests/fixtures/s04_abr.json").read_text(encoding="utf8"))
    references = [reference(c) for c in cases]
    print(f"Verified {len(cases)} S04 references against S02 and S03")
    if args.fixtures_only:
        print("Implementation not evaluated (--fixtures-only)")
        return 0
    if not (ROOT / "ml/environments/abr.py").is_file():
        print("WAITING_IMPL: ml/environments/abr.py")
        return 2
    from ml.environments import abr

    exact(abr.BITRATES_KBPS, LEVELS, "ladder")
    for case, ref in zip(cases, references, strict=True):
        compare(abr, case, ref)
        print("PASS", case["name"])
    check_boundaries(abr.ABREnvironment)
    print("PASS causality, replay, error recovery and validation")
    if args.sweep:
        sweep(abr.ABREnvironment)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
