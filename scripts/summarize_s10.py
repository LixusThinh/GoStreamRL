"""Summarize S10 seeds against baselines and the oracle on the same validation windows (240 s)."""

import argparse
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.environments.trace_csv import load_trace_csv
from ml.evaluation.benchmark import BUFFER_CAPACITY_S, cbr_video_segments
from ml.evaluation.oracle import oracle_actions

NETWORK = ROOT / "datasets" / "processed" / "network-v2"
POLICIES = ("FixedPolicy", "ThroughputPolicy", "LinearBufferPolicy", "NominalBolaPolicy")


def mean(values):
    return sum(values) / len(values) if values else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    bench = json.loads(args.benchmark.read_text())["sets"]["validation/zero"]
    base = {}
    for row in bench["rows"]:
        base.setdefault(row["scenario"], {})[row["policy"]] = row["qoe_per_segment"]
    seeds = {}
    for folder in sorted(args.runs.iterdir()):
        if (folder / "report.json").exists():
            seeds[folder.name] = {r["scenario"]: r for r in json.loads((folder / "report.json").read_text())["validation"]}
    names = sorted(base)
    segments = cbr_video_segments()
    oracle = {}
    for name in names:
        file, start = name.rsplit("@", 1)
        rates = load_trace_csv(NETWORK / file)[int(start):int(start) + 240]
        found = oracle_actions(rates, segments, BUFFER_CAPACITY_S)
        oracle[name] = found[1] if found else None
    feasible = [n for n in names if oracle[n] is not None]
    base_matched = [n for n in names if all(base[n][p] is not None for p in POLICIES)]
    result = {"windows": len(names), "oracle_feasible": len(feasible), "baseline_matched": len(base_matched), "policies": {}}
    for p in POLICIES:
        done = [n for n in names if base[n][p] is not None]
        result["policies"][p] = {"completed": len(done), "qoe_baseline_matched": mean([base[n][p] for n in base_matched])}
    per_seed = {}
    for seed, rows in seeds.items():
        done = [n for n in names if rows[n]["qoe_per_segment"] is not None]
        both = [n for n in base_matched if rows[n]["qoe_per_segment"] is not None]
        per_seed[seed] = {"completed": len(done), "matched_with_baselines": len(both),
                          "qoe_on_those": mean([rows[n]["qoe_per_segment"] for n in both]),
                          "baseline_best_on_those": max(mean([base[n][p] for n in both]) for p in POLICIES[1:]) if both else None,
                          "oracle_on_those": mean([oracle[n] for n in both]),
                          "rebuffer_on_those": mean([rows[n]["rebuffer_ratio"] for n in both])}
    result["seeds"] = per_seed
    result["oracle_qoe_baseline_matched"] = mean([oracle[n] for n in base_matched])
    for key in ("completed", "qoe_on_those", "baseline_best_on_those", "oracle_on_those"):
        values = [s[key] for s in per_seed.values() if s[key] is not None]
        if values:
            result[f"seed_{key}"] = {"mean": statistics.fmean(values), "std": statistics.pstdev(values),
                                     "min": min(values), "max": max(values)}
    args.out.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in result.items() if k != "seeds"}, indent=1))


if __name__ == "__main__":
    main()
