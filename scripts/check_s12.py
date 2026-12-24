"""Read-only audit of local S12 partitions."""
from collections import Counter
from datetime import datetime, timedelta
from itertools import combinations
import json

from split_traces import ROOT, DEST, build, serialize


def check():
    data = DEST.read_bytes()
    if data != serialize(build(ROOT / "network-v1")):
        raise ValueError("manifest mismatch")
    logs = json.loads(data)["logs"]
    totals = Counter()
    groups = {}
    intervals = []
    names = set()
    for row in logs:
        split = row["split"]
        if groups.setdefault(row["group"], split) != split:
            raise ValueError("group leakage")
        for part in row["files"]:
            if part["file"] in names:
                raise ValueError("duplicate file")
            names.add(part["file"])
            totals[split] += part["seconds"]
    index = json.loads((ROOT / "network-v1/index.json").read_bytes())
    for log, row in zip(index["logs"], logs, strict=True):
        if row["split"] in {"external_test", "excluded"}:
            continue
        stamp = log["source"].split("report.")[1].split("C")[0]
        start = datetime.strptime(stamp, "%Y-%m-%d_%H%M")
        end_ms = max(p["start_ms"] + p["duration_ms"] for p in log["parts"])
        intervals.append((start, start + timedelta(milliseconds=end_ms, minutes=1), row))
    for (a, b, x), (c, d, y) in combinations(intervals, 2):
        if a <= d and c <= b and x["split"] != y["split"]:
            raise ValueError((x["source"], y["source"]))
    if len(names) != 266 or len(logs) != 126 or totals != dict(
        train=71950, validation=11538, test=16572, external_test=18018
    ):
        raise ValueError(totals)
    print("PASS", len(names), totals)


if __name__ == "__main__":
    check()
