"""Why does DDQN fail to finish windows that Fixed finishes? Prints counts per run folder."""

import argparse
import json
from pathlib import Path
import statistics as st


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--runs", type=Path, nargs="+", required=True)
    args = parser.parse_args()
    rows = json.loads(args.benchmark.read_text())["sets"]["validation/zero"]["rows"]
    fixed = {r["scenario"]: r for r in rows if r["policy"] == "FixedPolicy"}
    thr = {r["scenario"]: r for r in rows if r["policy"] == "ThroughputPolicy"}
    for folder in args.runs:
        total = failed = thr_ok = 0
        idx_failed, idx_ok, exhausted = [], [], []
        for report in sorted(folder.glob("*/report.json")):
            for row in json.loads(report.read_text())["validation"]:
                name = row["scenario"]
                if fixed[name]["exhausted_at"] is not None:
                    continue
                total += 1
                mean_action = st.mean(row["actions"])
                if row["exhausted_at"] is not None:
                    failed += 1
                    idx_failed.append(mean_action)
                    exhausted.append(row["exhausted_at"])
                    thr_ok += thr[name]["exhausted_at"] is None
                else:
                    idx_ok.append(mean_action)
        if total:
            print(f"{folder}: windows Fixed finishes={total} DDQN fails={failed} ({failed/total:.0%}) "
                  f"Throughput finishes those={thr_ok} mean_action_failed={st.mean(idx_failed):.2f} "
                  f"mean_action_ok={st.mean(idx_ok):.2f} mean_exhausted_at={st.mean(exhausted):.1f}")


if __name__ == "__main__":
    main()
