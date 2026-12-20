"""Check hand-computed S02 timelines, then compare the submitted simulator."""
import argparse
import json
import sys
from dataclasses import is_dataclass
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.environments.trace_clock import TraceExhausted, finish_time_exact_s

STEP = ("wait_s", "request_s", "finish_s", "buffer_s", "stall_s")
TOTAL = ("startup_s", "rebuffer_s", "stall_count", "wait_s", "end_s")


def require(condition, label):
    if not condition:
        raise AssertionError(label)


def unpack(case):
    segments = [(size, F(d)) for size, d in case["segments"]]
    start, capacity = F(case["start"]), F(case["capacity"])
    steps = [tuple(map(F, row)) for row in case["steps"]]
    result = case["result"]
    if result == "TraceExhausted":
        total = None
    else:
        require(type(result[2]) is int, "stall_count fixture must be int")
        total = tuple(x if i == 2 else F(x) for i, x in enumerate(result))
    return segments, start, capacity, steps, total


def check_fixture(case):
    """Verify the specified timeline using conservation and the S01 clock."""
    segments, start, capacity, steps, total = unpack(case)
    require(0 < len(steps) == len(segments) - int(total is None), "step count")
    first = steps[0][2] - start
    t, buffer = start, F(0)
    stalled = waited = media = F(0)
    events = 0
    for i, (wait, request, finish, after, stall) in enumerate(steps):
        size, duration = segments[i]
        require(0 < duration <= capacity, "segment duration")
        require(request == t + wait and 0 <= wait <= buffer, "request time")
        free = capacity - buffer + wait
        require(free >= duration and (wait == 0 or free == duration), "minimal wait")
        require(finish == finish_time_exact_s(case["rates"], request, size), "network")
        require(0 <= stall <= finish - request, "stall range")
        require(not stall or (i > 0 and after == duration), "stall before empty")
        require(duration <= after <= capacity, "buffer range")
        media += duration
        waited += wait
        stalled += stall
        events += int(stall > 0)
        require(finish - start + after == first + media + stalled, "conservation")
        t, buffer = finish, after
    if total is None:
        size, duration = segments[-1]
        request = t + max(0, buffer + duration - capacity)
        if request <= len(case["rates"]):
            try:
                finish_time_exact_s(case["rates"], request, size)
            except TraceExhausted:
                return
            raise AssertionError("last segment did not exhaust trace")
        return
    require(total == (first, stalled, events, waited, t + buffer), "summary")


def compare(obj, cls, names, values):
    require(type(obj) is cls and is_dataclass(obj) and cls.__dataclass_params__.frozen,
            f"expected frozen {cls.__name__}")
    for field, expected in zip(names, values, strict=True):
        value = getattr(obj, field)
        require(type(value) is type(expected) and value == expected,
                f"{field}: expected {expected!r}, got {value!r}")


def check_submission(case, module):
    segments, start, capacity, steps, total = unpack(case)
    rates = list(case["rates"])
    before = segments.copy()
    try:
        result = module.simulate_playback(rates, segments, start_s=start, capacity_s=capacity)
    except TraceExhausted:
        if total is not None:
            raise
        return
    finally:
        require(rates == case["rates"] and before == segments, "input mutation")
    require(total is not None, "expected TraceExhausted")
    compare(result, module.PlaybackResult, TOTAL, total)
    require(type(result.steps) is tuple, "steps must be a tuple")
    for step, row in zip(result.steps, steps, strict=True):
        compare(step, module.PlaybackStep, STEP, row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures-only", action="store_true")
    args = parser.parse_args()
    cases = json.loads((ROOT / "tests/fixtures/s02_playback.json").read_text(encoding="utf8"))
    require(cases and len({c["name"] for c in cases}) == len(cases), "fixture IDs")
    for case in cases:
        try:
            check_fixture(case)
        except Exception as exc:
            raise AssertionError(f"Invalid fixture {case['name']}: {exc}") from exc
    print(f"Verified {len(cases)} S02 fixture timelines")
    if args.fixtures_only:
        print("Implementation not evaluated (--fixtures-only)")
        return 0
    if not (ROOT / "ml/environments/playback.py").is_file():
        print("WAITING_IMPL: ml/environments/playback.py is missing", file=sys.stderr)
        return 2
    from ml.environments import playback
    for case in cases:
        try:
            check_submission(case, playback)
        except Exception as exc:
            raise AssertionError(f"FAIL {case['name']}: {exc}") from exc
        print("PASS", case["name"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
