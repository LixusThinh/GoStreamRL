"""Check hand-specified playback timelines and independent logarithmic identities."""
import argparse
import json
import math
import sys
from dataclasses import fields, is_dataclass
from decimal import Decimal, localcontext
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.environments.playback import simulate_playback

STEP = ("quality", "switch_penalty", "stall_penalty", "raw_reward")
TOTAL = ("steps", "total_qoe", "mean_qoe", "switch_count", "rebuffer_ratio")


def require(condition, label):
    if not condition:
        raise AssertionError(label)


def near(x, expected, label):
    # Tighten the bound near tiny nonzero stalls to catch accidental rounding to 0.
    y = float(expected)
    tol = min(1e-12, abs(y) * 1e-10) if 0 < abs(y) < 1e-12 else 1e-12
    require(type(x) is float and math.isfinite(x) and abs(x - y) <= tol,
            f"{label}: expected {y!r}, got {x!r}")


def decimal(q):
    return Decimal(q.numerator) / Decimal(q.denominator)


def reference(case):
    """Use log of a rational product as a separate check of the per-step sum."""
    segments = [(n, F(d)) for n, d in case["segments"]]
    p = simulate_playback(case["rates"], segments, start_s=F(case["start"]),
                          capacity_s=F(case["capacity"]))
    stalls = list(map(F, case["stalls"]))
    require([s.stall_s for s in p.steps] == stalls, "S02 stall timeline")
    require((p.startup_s, p.wait_s) == (F(case["startup"]), F(case["wait"])), "timing")
    stalled = sum(stalls, F(0))
    media = sum(d for _, d in segments)
    require(stalled / (media + stalled) == F(case["ratio"]), "stall ratio")
    rates = case["bitrates"]
    require(sum(a != b for a, b in zip(rates, rates[1:])) == case["switches"],
            "switch count")
    rows = []
    product = F(1)
    with localcontext() as ctx:
        ctx.prec = 70
        for r, prev, stall in zip(rates, [rates[0], *rates[:-1]], stalls, strict=True):
            quality = F(r, 300)
            change = F(max(r, prev), min(r, prev))
            factor = quality / change
            product *= factor
            penalty = decimal(stall * F(133, 50))
            rows.append((decimal(quality).ln(), decimal(change).ln(), penalty,
                         decimal(factor).ln() - penalty))
        require(product == F(case["quality_product"]), "hand-computed quality product")
        total = decimal(product).ln() - decimal(stalled * F(133, 50))
        require(abs(total - sum(row[3] for row in rows)) < Decimal("1e-60"),
                "independent reference totals")
        return p, rows, total, total / len(rows)


def schema(obj, cls, names):
    require(type(obj) is cls and is_dataclass(obj) and cls.__dataclass_params__.frozen,
            f"expected frozen {cls.__name__}")
    require(tuple(f.name for f in fields(obj)) == names, "dataclass fields")


def compare(case, expected, qoe, train):
    p, rows, total, mean = expected
    rates = list(case["bitrates"])
    result = qoe.evaluate_qoe(p, rates)
    schema(result, qoe.QoEResult, TOTAL)
    require(type(result.steps) is tuple, "steps type")
    require(type(result.rebuffer_ratio) is F and result.rebuffer_ratio == F(case["ratio"]),
            "rebuffer ratio")
    require(type(result.switch_count) is int and result.switch_count == case["switches"],
            "switch count")
    near(result.total_qoe, total, "total")
    near(result.mean_qoe, mean, "mean")
    for i, (step, row) in enumerate(zip(result.steps, rows, strict=True)):
        schema(step, qoe.QoEStep, STEP)
        single = qoe.score_step(rates[i], p.steps[i].stall_s,
                                previous_kbps=rates[i-1] if i else None)
        schema(single, qoe.QoEStep, STEP)
        require(single == step, f"step {i} differs from online score")
        for name, value in zip(STEP, row, strict=True):
            near(getattr(step, name), value, f"step {i} {name}")
            near(getattr(single, name), value, f"online {i} {name}")
        x = step.raw_reward
        near(train(x), x, "default training")
        for bound in (10, 0.5):
            near(train(x, clip_abs=bound), max(-bound, min(x, bound)), "clipping")
    require(result.total_qoe == math.fsum(s.raw_reward for s in result.steps), "raw sum")
    require(result.mean_qoe == result.total_qoe / len(result.steps), "raw mean")
    require(rates == case["bitrates"], "input mutated")
    require(qoe.evaluate_qoe(p, tuple(rates)) == result, "score changed after training")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures-only", action="store_true")
    args = parser.parse_args()
    cases = json.loads((ROOT / "tests/fixtures/s03_qoe.json").read_text(encoding="utf8"))
    require(len(cases) == len({c["name"] for c in cases}) == 14, "fixture list")
    expected = []
    for case in cases:
        try:
            expected.append(reference(case))
        except Exception as exc:
            raise AssertionError(f"Invalid fixture {case['name']}: {exc}") from exc
    print(f"Verified {len(cases)} S03 references")
    if args.fixtures_only:
        print("Implementation not evaluated (--fixtures-only)")
        return 0
    missing = [f for f in ("ml/evaluation/qoe.py", "ml/training/reward.py")
               if not (ROOT / f).is_file()]
    if missing:
        print("WAITING_IMPL:", ", ".join(missing), file=sys.stderr)
        return 2
    from ml.evaluation import qoe
    from ml.training.reward import training_reward
    for case, answer in zip(cases, expected, strict=True):
        try:
            compare(case, answer, qoe, training_reward)
        except Exception as exc:
            raise AssertionError(f"FAIL {case['name']}: {exc}") from exc
        print("PASS", case["name"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
