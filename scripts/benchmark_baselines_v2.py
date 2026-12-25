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

NETWORK = ROOT / "datasets" / "processed" / "network-v2"
MANIFESTS = ROOT / "datasets" / "manifests"
STARLINK_MAX_WINDOWS = 200
MODES = ("zero", "hold_last", "long_zero")


def read(name):
    with (MANIFESTS / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def entries(folder, rows, digest_key, id_key="trace_id", group_key="split_group", source_key="dataset_id"):
    return [(f"{folder}/{r[id_key]}.csv", r[digest_key], r[source_key] if source_key in r else "synthetic",
             r.get(group_key, r[id_key])) for r in rows]


def windows_for(items, stride_cap=None):
    out = []
    for file, digest, source, group in items:
        data = (NETWORK / file).read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"sha256 mismatch: {file}")
        seconds = data.count(b"\n") - 1
        for start in range(0, seconds - WINDOW_S + 1, WINDOW_S):
            out.append(Window(source, group, "n/a", file, digest, start, WINDOW_S))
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
    comparison = compare_baselines(scenarios)
    return {"windows": len(windows), "traces": len({w.file for w in windows}),
            "groups": len({w.group for w in windows}),
            "summaries": [format_summary(s) for s in comparison.summaries],
            "matched": len(comparison.matched_names),
            "rows": [format_row(r, by_name[r.scenario]) for r in comparison.rows]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = [r for r in read("network_traces.csv") if r["status"] == "converted"]
    report = {"provisional": True, "note": "split v2 not final; test reserved", "sets": {}}
    for mode in MODES:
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
        print(f"{key:28s} traces={value['traces']:4d} groups={value['groups']:3d} matched={value['matched']:4d}  " + "  ".join(cells))


if __name__ == "__main__":
    main()
