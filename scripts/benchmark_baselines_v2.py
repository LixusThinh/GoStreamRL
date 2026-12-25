"""PROVISIONAL S09: four paired baselines on the network-v2 split (route/day groups).

Same simulator, video and window rules as S14 (192 s windows, 48 x 4 s CBR, 30 s buffer, ladder
0.3-4.3 Mbps). Sets: train and validation per gap mode; stress copies of validation parents;
external sets (ghent, oboe, starlink, fcc synthetic). ``test`` stays reserved and is never run.
Starlink is subsampled with a fixed stride because it has 2.5 M seconds.
"""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.environments.trace_csv import load_trace_csv
from ml.evaluation.benchmark import (BUFFER_CAPACITY_S, SLICE_START_S, WINDOW_S, cbr_video_segments,
                                     format_row, format_summary)
from ml.environments.episodes import Window
from ml.evaluation.paired import Scenario, compare_baselines
from ml.environments.abr import ABREnvironment
from ml.evaluation.oracle import oracle_actions
from ml.evaluation.rollout import run_policy

NETWORK = ROOT / "datasets" / "processed" / "network-v2"
MANIFESTS = ROOT / "datasets" / "manifests"
STARLINK_MAX_WINDOWS = 200
SEGMENTS = cbr_video_segments()


class _Replay:
    def __init__(self, actions):
        self.actions, self.i = actions, 0

    def reset(self):
        self.i = 0

    def select_action(self, observation):
        self.i += 1
        return self.actions[self.i - 1]
MODES = ("zero", "hold_last", "long_zero")


def read(name):
    with (MANIFESTS / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def entries(folder, rows, digest_key, id_key="trace_id", group_key="split_group", source_key="dataset_id"):
    return [(f"{folder}/{r[id_key]}.csv", r[digest_key], r[source_key] if source_key in r else "synthetic",
             r.get(group_key, r[id_key])) for r in rows]


CONFIG = {"window_s": WINDOW_S}


def windows_for(items, stride_cap=None):
    window_s = CONFIG["window_s"]
    out = []
    for file, digest, source, group in items:
        data = (NETWORK / file).read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"sha256 mismatch: {file}")
        seconds = data.count(b"\n") - 1
        for start in range(0, seconds - window_s + 1, window_s):
            out.append(Window(source, group, "n/a", file, digest, start, window_s))
    if stride_cap and len(out) > stride_cap:
        step = len(out) / stride_cap
        out = [out[int(i * step)] for i in range(stride_cap)]
    return out


def run(windows):
    segments = cbr_video_segments()
    scenarios, by_name, cache = [], {}, {}
    for w in windows:
        if w.file not in cache:
            cache = {w.file: load_trace_csv(NETWORK / w.file)}
        name = f"{w.file}@{w.start_s}"
        by_name[name] = w
        scenarios.append(Scenario(name, cache[w.file][w.start_s:w.start_s + w.duration_s], segments,
                                  SLICE_START_S, BUFFER_CAPACITY_S))
    if not scenarios:
        return {"windows": 0, "traces": 0, "groups": 0, "oracle_completed": 0, "oracle_mean_qoe_matched": None,
                "oracle_mean_qoe_all": None, "summaries": [], "matched": 0, "rows": []}
    comparison = compare_baselines(scenarios)
    oracle = {}
    for scenario in scenarios:
        found = oracle_actions(scenario.rates_mbps, segments, BUFFER_CAPACITY_S)
        if found is not None:
            env = ABREnvironment(scenario.rates_mbps, segments, capacity_s=BUFFER_CAPACITY_S)
            oracle[scenario.name] = float(run_policy(env, _Replay(found[0])).qoe.mean_qoe)
    matched = set(comparison.matched_names)
    on_matched = [v for k, v in oracle.items() if k in matched]
    return {"oracle_completed": len(oracle),
            "oracle_mean_qoe_matched": sum(on_matched) / len(on_matched) if on_matched else None,
            "oracle_mean_qoe_all": sum(oracle.values()) / len(oracle) if oracle else None,
            "windows": len(windows), "traces": len({w.file for w in windows}),
            "groups": len({w.group for w in windows}),
            "summaries": [format_summary(s) for s in comparison.summaries],
            "matched": len(comparison.matched_names),
            "rows": [format_row(r, by_name[r.scenario]) for r in comparison.rows]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--window-s", type=int, default=WINDOW_S)
    parser.add_argument("--modes", nargs="+", default=["zero"], choices=MODES)
    args = parser.parse_args()
    CONFIG["window_s"] = args.window_s
    rows = [r for r in read("network_traces.csv") if r["status"] == "converted"]
    report = {"provisional": True, "window_s": args.window_s, "note": "split v2 not final; test reserved", "sets": {}}
    for mode in args.modes:
        for split in ("train", "validation"):
            sel = [r for r in rows if r["split"] == split]
            report["sets"][f"{split}/{mode}"] = run(windows_for(entries(mode, sel, f"csv_sha256_{mode}")))
    stress = [r for r in read("stress_traces.csv") if r["split"] == "validation"]
    for label in ("stress", "stress_x3", "stress_x5"):
        sel = [r for r in stress if r["label"] == label]
        report["sets"][f"validation/{label}"] = run(windows_for(
            [(f"{label}/{r['stress_id']}.csv", r["csv_sha256"], "norway-hsdpa", r["split_group"]) for r in sel]))
    ghent = [r for r in rows if r["dataset_id"] == "ghent-4g"]
    report["sets"]["external/ghent-4g"] = run(windows_for(entries("zero", ghent, "csv_sha256_zero")))
    for name, table, folder in (("oboe", "oboe_traces.csv", "oboe"),):
        sel = [r for r in read(table) if r["status"] == "converted"]
        report["sets"][f"external/{name}"] = run(windows_for(entries(folder, sel, "csv_sha256", group_key="trace_id")))
    star = read("starlink_traces.csv")
    for flag, label in (("", "starlink-ok"), ("mostly_zero", "starlink-mostly-zero")):
        sel = [r for r in star if r["quality_flag"] == flag]
        report["sets"][f"external/{label}"] = run(windows_for(
            entries("starlink", sel, "csv_sha256"), STARLINK_MAX_WINDOWS))
    syn = read("fcc_synthetic.csv")
    for variant in ("calm", "variable"):
        sel = [r for r in syn if r["variant"] == variant]
        report["sets"][f"synthetic/fcc-{variant}"] = run(windows_for(
            entries("fcc_synthetic", sel, "csv_sha256", group_key="trace_id")))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(report, indent=1, sort_keys=True, allow_nan=False) + "\n")
    for key, value in report["sets"].items():
        cells = [f"{s['policy'][:6]} {s['completed']}/{value['windows']}" for s in value["summaries"]]
        cells.append(f"ORACLE {value['oracle_completed']}/{value['windows']}")
        print(f"{key:28s} traces={value['traces']:4d} groups={value['groups']:3d} matched={value['matched']:4d}  " + "  ".join(cells))


if __name__ == "__main__":
    main()
