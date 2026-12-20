"""Check the LTE parser and independently replay every retained timestamp."""

from collections import Counter, defaultdict
import argparse
import csv
from datetime import datetime, timedelta
from fractions import Fraction
from hashlib import sha256
from io import TextIOWrapper
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.environments.ireland_lte import parse_lte, overlap_groups
from ml.environments.trace_csv import load_trace_csv
from scripts.preprocess_ireland import DATA, verified_source


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def synthetic():
    header = b"Timestamp,State,DL_bitrate,NetworkMode\n"
    rows = [(0, "D", 1), (0, "D", 1), (1, "D", 0), (2, "D", 3),
            (2, "D", 4), (3, "D", 1234), (4, "I", 0), (6, "D", 8)]
    lines = [f"2018.01.01_00.00.{i:02},{s},{r},LTE\n".encode() for i, s, r in rows]
    stats, runs = parse_lte(header + b"".join(lines))
    check([r.kbps for r in runs] == [(1, 0), (1234,), (8,)], "runs")
    check(stats["duplicate_rows"] == 2 and stats["conflicts"] == 1
          and stats["missing_seconds"] == 1, "accounting")
    check(not parse_lte(header + lines[-1] + lines[0])[1], "clock reversal")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "test.csv"
        path.write_bytes(runs[0].csv_bytes())
        check(load_trace_csv(path) == (0.001, 0), "S08")
    records = [dict(source=i, start=a, end=b) for i, (a, b) in
               enumerate([(4, 5), (1, 2), (2, 4), (6, 7)])]
    check(overlap_groups(records) == {0: 1, 1: 1, 2: 1, 3: 2}, "overlap")
    print("PASS duplicates, idle, gaps, reversal, S08 and overlap")


def snapshot():
    folder = DATA / "processed" / "ireland-v1"
    source, digest = verified_source()
    index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    records = index["logs"]
    check(index["raw_sha256"] == digest and len(records) == 135, "source")
    seen = set()
    lengths = []
    spans = []
    with ZipFile(source) as raw, ZipFile(folder / "traces.zip") as output:
        names = sorted(n for n in raw.namelist() if n.endswith(".csv"))
        for name, record in zip(names, records, strict=True):
            check(record["source"] == name and
                  record["sha256"] == sha256(raw.read(name)).hexdigest(), name)
            groups = defaultdict(list)
            times = []
            modes = Counter()
            with TextIOWrapper(raw.open(name), encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    time = datetime.strptime(row["Timestamp"], "%Y.%m.%d_%H.%M.%S")
                    times.append(time)
                    modes[row["NetworkMode"]] += 1
                    groups[time].append((row["State"], int(row["DL_bitrate"])))
            low, high = min(times), max(times)
            spans.append((low, high))
            backward = sum(a > b for a, b in zip(times, times[1:]))
            expected = {t: v[0][1] for t, v in groups.items()
                        if not backward and v[0][0] == "D" and len(set(v)) == 1}
            stats = dict(rows=len(times), start=low.isoformat(), end=high.isoformat(),
                         modes=modes, duplicate_rows=len(times) - len(groups),
                         backwards=backward, conflicts=sum(len(set(v)) > 1 for v in groups.values()),
                         idle_rows=sum(s == "I" for v in groups.values() for s, _ in v),
                         missing_seconds=int((high-low).total_seconds()) + 1 - len(groups),
                         status="quarantined" if backward else ("converted" if expected else "empty"))
            check(all(record[k] == v for k, v in stats.items()), name)
            next_time = None
            for part in record["parts"]:
                key = part["file"]
                payload = output.read(key)
                check(key not in seen and part["sha256"] == sha256(payload).hexdigest(), key)
                seen.add(key)
                t = datetime.fromisoformat(part["start"])
                check(next_time is None or t > next_time, key)
                lines = payload.decode("ascii").splitlines()
                check(lines[0] == "second,rate_mbps" and len(lines)-1 == part["seconds"] > 0, key)
                lengths.append(part["seconds"])
                for i, line in enumerate(lines[1:]):
                    second, rate = line.split(",")
                    check(second == str(i) and Fraction(rate)*1000 == expected.pop(t), key)
                    t += timedelta(seconds=1)
                next_time = t
            check(not expected, name)
        check(len(output.namelist()) == len(seen) and seen == set(output.namelist()), "inventory")
    # Independent connected components via all intersecting pairs.
    labels = list(range(len(spans)))
    for i, (a, b) in enumerate(spans):
        for j, (c, d) in enumerate(spans[:i]):
            if a <= d and c <= b:
                labels = [labels[j] if x == labels[i] else x for x in labels]
    pairs = set(zip(labels, (r["group"] for r in records)))
    check(len(pairs) == len(set(labels)) == len({r["group"] for r in records}), "groups")
    print(f"PASS {len(records)} logs, {len(pairs)} groups, {len(seen)} runs, "
          f"{sum(lengths)} seconds, longest {max(lengths)} s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", action="store_true")
    synthetic()
    if parser.parse_args().snapshot:
        snapshot()
