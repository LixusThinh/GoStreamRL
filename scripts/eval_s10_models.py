"""Evaluate saved S10/S11 final models on validation windows of a chosen length and compare with baselines.

Validation only. Needs the baseline benchmark of the same window length (scripts/benchmark_baselines_v2.py).
Only windows where every baseline and the oracle finished are used, so every method is scored on one set."""

import argparse
import json
from pathlib import Path
import statistics as st
import sys

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.agents.ddqn import DoubleDQN
from ml.evaluation.benchmark import SEGMENT_COUNT, SEGMENT_DURATION_S, cbr_video_segments
from ml.training import s10
from ml.training.pilot import _configure_single_thread

POLICIES = ("FixedPolicy", "ThroughputPolicy", "LinearBufferPolicy", "NominalBolaPolicy")


def cvar(values, share=0.1):
    worst = sorted(values, reverse=True)[:max(1, round(len(values) * share))]
    return sum(worst) / len(worst)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--window-s", type=int, required=True)
    parser.add_argument("--variant", nargs=2, action="append", metavar=("NAME", "DIR"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    _configure_single_thread()
    bench = json.loads(args.benchmark.read_text())["sets"]["validation/zero"]
    base = {}
    for row in bench["rows"]:
        base.setdefault(row["scenario"], {})[row["policy"]] = row
    windows, _ = s10.split_windows("validation", args.window_s)
    segments = cbr_video_segments(SEGMENT_COUNT, SEGMENT_DURATION_S)
    names = [f"{w.file}@{w.start_s}" for w in windows]
    usable = [n for n in names if n in base and all(base[n][p]["exhausted_at"] is None for p in POLICIES)]
    out = {"window_s": args.window_s, "windows_total": len(names), "windows_all_baselines_finished": len(usable), "baselines": {}, "variants": {}}
    for p in POLICIES:
        qoe = [base[n][p]["qoe_per_segment"] for n in usable]
        rb = [base[n][p]["rebuffer_ratio"] for n in usable]
        out["baselines"][p] = {"qoe": st.fmean(qoe), "rebuffer": st.fmean(rb), "rebuffer_cvar10": cvar(rb)}
    if len(usable) == bench["matched"] and bench["oracle_mean_qoe_matched"] is not None:
        out["baselines"]["Oracle"] = {"qoe": bench["oracle_mean_qoe_matched"]}
    by_name = {f"{w.file}@{w.start_s}": w for w in windows}
    for name, folder in args.variant:
        per_seed = []
        for model in sorted(Path(folder).glob("*/online.pt")):
            agent = DoubleDQN(seed=0)
            agent.online.load_state_dict(torch.load(model))
            rows = [s10._run_episode(agent, by_name[n], s10.NETWORK, segments, epsilon=0.0, train=False) for n in usable]
            done = [r for r in rows if r["exhausted_at"] is None]
            rbs = [r["rebuffer_ratio"] for r in done]
            per_seed.append({"seed": model.parent.name, "finished": len(done), "of": len(usable),
                             "qoe": st.fmean(r["qoe_per_segment"] for r in done) if len(done) == len(rows) else None,
                             "qoe_on_finished": st.fmean(r["qoe_per_segment"] for r in done) if done else None,
                             "rebuffer": st.fmean(rbs) if rbs else None,
                             "rebuffer_cvar10": cvar(rbs) if rbs else None})
        qs = [s["qoe"] for s in per_seed if s["qoe"] is not None]
        out["variants"][name] = {"per_seed": per_seed, "qoe_mean": st.fmean(qs) if qs else None,
                                 "qoe_std": st.pstdev(qs) if qs else None,
                                 "finished_mean": st.fmean(s["finished"] for s in per_seed),
                                 "qoe_on_finished_mean": st.fmean(s["qoe_on_finished"] for s in per_seed if s["qoe_on_finished"] is not None),
                                 "rebuffer_mean": st.fmean(s["rebuffer"] for s in per_seed if s["rebuffer"] is not None),
                                 "rebuffer_cvar10_mean": st.fmean(s["rebuffer_cvar10"] for s in per_seed if s["rebuffer_cvar10"] is not None)}
    args.out.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(f"window {args.window_s}s: {out['windows_all_baselines_finished']}/{out['windows_total']} windows finished by all baselines")
    for p, v in out["baselines"].items():
        print(f"{p:20s} qoe={v['qoe']:.3f}" + (f" rb={v['rebuffer']:.4f} cvar10={v['rebuffer_cvar10']:.4f}" if "rebuffer" in v else ""))
    for n, v in out["variants"].items():
        q = f"{v['qoe_mean']:.3f}±{v['qoe_std']:.3f}" if v["qoe_mean"] is not None else "n/a"
        print(f"{n:20s} qoe={q} finished={v['finished_mean']:.1f}/{len(usable)} rb={v['rebuffer_mean']:.4f} cvar10={v['rebuffer_cvar10_mean']:.4f}")


if __name__ == "__main__":
    main()
