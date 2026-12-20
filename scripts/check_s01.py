"""Verify S01 fixtures or run them against the submitted clock, from any cwd."""

import argparse
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests" / "fixtures" / "s01_clock.json"


def check_fixture(case):
    """Integrate capacity over the given answer interval using exact arithmetic."""
    rates = [Fraction(str(x)) * 125000 for x in case["rates_mbps"]]
    start = Fraction(str(case["start_s"]))
    sizes = case["sizes_bytes"]

    def capacity(a, b):
        return sum(rate * max(0, min(b, i + 1) - max(a, i))
                   for i, rate in enumerate(rates))

    if case.get("error") == "ValueError":
        return min(rates) < 0
    if case.get("error") == "TraceExhausted":
        return len(sizes) == 1 and sizes[0] > capacity(start, len(rates))
    for count, answer in zip(sizes, case["finishes_s"], strict=True):
        end = Fraction(str(answer))
        if not start <= end <= len(rates) or capacity(start, end) != count:
            return False
        if count == 0 and end != start:
            return False
        if count > 0 and rates[math.ceil(end) - 1] <= 0:
            return False
        start = end
    return True


def run_case(case, clock):
    start = case["start_s"]
    for i, size in enumerate(case["sizes_bytes"]):
        try:
            actual = clock.finish_time_s(list(case["rates_mbps"]), start, size)
        except (clock.TraceExhausted, ValueError) as exc:
            if type(exc).__name__ == case.get("error"):
                return
            raise
        if "error" in case:
            raise AssertionError(f"expected {case['error']}, got {actual!r}")
        expected = case["finishes_s"][i]
        if isinstance(actual, bool) or not math.isclose(
            actual, expected, rel_tol=0.0, abs_tol=1e-9
        ):
            raise AssertionError(f"step {i}: expected {expected}, got {actual!r}")
        start = actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures-only", action="store_true")
    args = parser.parse_args()
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    if not cases or len({c["case"] for c in cases}) != len(cases):
        raise SystemExit("Invalid or duplicate S01 fixtures")
    for case in cases:
        if not check_fixture(case):
            raise SystemExit(f"Invalid fixture: {case['case']}")
    print(f"Fixture arithmetic verified: {len(cases)} cases")
    if args.fixtures_only:
        print("Implementation not evaluated (--fixtures-only)")
        return
    if not (ROOT / "ml/environments/trace_clock.py").is_file():
        print("WAITING_IMPL: ml/environments/trace_clock.py is missing", file=sys.stderr)
        sys.exit(2)
    sys.path.insert(0, str(ROOT))
    from ml.environments import trace_clock

    if not issubclass(trace_clock.TraceExhausted, RuntimeError):
        raise TypeError("TraceExhausted must inherit RuntimeError")
    for case in cases:
        try:
            run_case(case, trace_clock)
        except Exception as exc:
            raise AssertionError(f"FAIL {case['case']}: {exc}") from exc
        print("PASS", case["case"])


if __name__ == "__main__":
    main()
