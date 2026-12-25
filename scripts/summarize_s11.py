"""Compare S10 plain DDQN and S11 variants with baselines and the oracle on validation (240 s)."""

import argparse
import json
from pathlib import Path
import statistics

POLICIES = ("FixedPolicy", "ThroughputPolicy", "LinearBufferPolicy", "NominalBolaPolicy")


def mean(values):
    return sum(values) / len(values) if values else None


def cvar(values, share=0.1):
    if not values:
        return None
    worst = sorted(values, reverse=True)[:max(1, round(len(values) * share))]
    return sum(worst) / len(worst)


def load_runs(folder):
    runs = {}
    for report in sorted(Path(folder).glob("*/report.json")):
        runs[report.parent.name] = {r["scenario"]: r for r in json.loads(report.read_text())["validation"]}
    return runs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--variant", nargs=2, action="append", metavar=("NAME", "DIR"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    bench = json.loads(args.benchmark.read_text())["sets"]["validation/zero"]
    base = {}
    for row in bench["rows"]:
        base.setdefault(row["scenario"], {})[row["policy"]] = row
    names = sorted(base)
    matched = [n for n in names if all(base[n][p]["qoe_per_segment"] is not None for p in POLICIES)]
    out = {"windows": len(names), "baseline_matched": len(matched), "baselines": {}, "variants": {}}
    for p in POLICIES:
        done = [n for n in names if base[n][p]["qoe_per_segment"] is not None]
        out["baselines"][p] = {"completed": len(done),
                               "qoe_matched": mean([base[n][p]["qoe_per_segment"] for n in matched]),
                               "rebuffer_matched": mean([base[n][p]["rebuffer_ratio"] for n in matched]),
                               "rebuffer_cvar10_matched": cvar([base[n][p]["rebuffer_ratio"] for n in matched])}
    for name, folder in args.variant:
        runs = load_runs(folder)
        rows = []
        for seed, data in runs.items():
            done = [n for n in names if data[n]["qoe_per_segment"] is not None]
            both = [n for n in matched if data[n]["qoe_per_segment"] is not None]
            thr = [n for n in done if base[n]["ThroughputPolicy"]["qoe_per_segment"] is not None]
            rows.append({"seed": seed, "completed": len(done), "matched_both": len(both),
                         "qoe_both": mean([data[n]["qoe_per_segment"] for n in both]),
                         "rebuffer_both": mean([data[n]["rebuffer_ratio"] for n in both]),
                         "rebuffer_cvar10_both": cvar([data[n]["rebuffer_ratio"] for n in both]),
                         "vs_throughput_n": len(thr),
                         "qoe_minus_throughput": mean([data[n]["qoe_per_segment"] - base[n]["ThroughputPolicy"]["qoe_per_segment"] for n in thr])})
        agg = {}
        for key in ("completed", "qoe_both", "rebuffer_both", "rebuffer_cvar10_both", "qoe_minus_throughput"):
            values = [r[key] for r in rows if r[key] is not None]
            agg[key] = {"mean": statistics.fmean(values), "std": statistics.pstdev(values)} if values else None
        out["variants"][name] = {"seeds": len(rows), "aggregate": agg, "per_seed": rows}
    args.out.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(f"baseline matched {out['baseline_matched']}/{out['windows']}")
    for p, v in out["baselines"].items():
        print(f"{p[:10]:10s} done={v['completed']} qoe={v['qoe_matched']:.3f} rb={v['rebuffer_matched']:.4f} cvar10={v['rebuffer_cvar10_matched']:.4f}")
    for name, v in out["variants"].items():
        a = v["aggregate"]
        print(f"{name:14s} n={v['seeds']} done={a['completed']['mean']:.1f}±{a['completed']['std']:.1f} qoe={a['qoe_both']['mean']:.3f} "
              f"rb={a['rebuffer_both']['mean']:.4f} cvar10={a['rebuffer_cvar10_both']['mean']:.4f} d_thr={a['qoe_minus_throughput']['mean']:.3f}")


if __name__ == "__main__":
    main()
