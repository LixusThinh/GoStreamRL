"""Check interval conversion using synthetic examples or an existing local snapshot."""

import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.environments.trace_csv import load_trace_csv
from ml.environments.trace_preprocess import convert_log, csv_bytes
from scripts.preprocess_traces import DATA, logs


def check(condition, label):
    if not condition:
        raise AssertionError(label)


def synthetic():
    first = b"0 10000 x x 3 1500\n"
    second = b"0 11000 x x 5 1000\n"
    reverse, parts = convert_log(second + first)
    part, = parts
    check(reverse and part.seconds == (2, 4) and part.tail_bytes == 2, "rounding")
    check(csv_bytes(part) == b"second,rate_mbps\n0,0.000016\n1,0.000032\n", "CSV")
    _, parts = convert_log(first + b"0 11020 x x 0 1000\n0 12041 x x 0 1000\n")
    check(len(parts) == 2 and parts[0].adjusted_ms == 20 and
          parts[1].gap_before_ms == 21 and parts[1].seconds == (0,), "gap")
    for bad in (b"", first + first, first + b"0 10999 x x 1 1000", b"0 1 x x 1 0"):
        try:
            convert_log(bad)
        except ValueError:
            continue
        raise AssertionError("accepted invalid input")
    print("PASS rounding, CSV, reversal, gaps and invalid input")


def verify_snapshot():
    folder = DATA / "processed" / "network-v1"
    records = json.loads((folder / "index.json").read_text(encoding="utf-8"))["logs"]
    files = set()
    seconds = 0
    for record, (name, digest, data) in zip(records, logs(), strict=True):
        check(record["source"] == name and record["raw_sha256"] == digest
              and record["log_sha256"] == sha256(data).hexdigest(), name)
        check((record["status"] == "quarantined") ==
              (name == "norway/car.oslo-grimstad/report.2011-04-21_1135CEST.log"), name)
        if record["status"] == "quarantined":
            check(not record["parts"] and record["reason"] == "mixed or duplicate timestamps", name)
            continue
        rows = [tuple(int(line.split()[i]) for i in (1, 4, 5)) for line in data.splitlines()]
        if record["reversed"]:
            rows.reverse()
        previous = rows[0][0] - rows[0][2]
        cursor = 0
        for part in record["parts"]:
            start = part["start_ms"]
            check(start == previous + part["gap_before_ms"], name)
            check(start == rows[cursor][0] - rows[cursor][2], name)
            check(part["gap_before_ms"] > 20 if cursor else part["gap_before_ms"] == 0, name)
            adjusted = 0
            end = start + part["duration_ms"]
            bins = [Fraction()] * ((end - start + 999) // 1000)
            left = start
            while left < end:
                right, count, duration = rows[cursor]
                cursor += 1
                check(0 <= right - left - duration <= 20 and left < right <= end, name)
                adjusted += right - left - duration
                for i in range((left - start) // 1000, (right - start - 1) // 1000 + 1):
                    edge = start + i * 1000
                    overlap = min(right, edge + 1000) - max(left, edge)
                    bins[i] += Fraction(count * overlap, right - left)
                left = right
            check(adjusted == part["adjusted_ms"], name)
            previous = end
            check(sum(bins) == part["input_bytes"] and part["tail_ms"] == (end - start) % 1000, name)
            rates = ()
            if "file" in part:
                path = folder / part["file"]
                check(path.parent == folder and path not in files, name)
                files.add(path)
                check(sha256(path.read_bytes()).hexdigest() == part["sha256"], name)
                rates = load_trace_csv(path)
            check(len(rates) == part["seconds"] == (end - start) // 1000, name)
            seconds += len(rates)
            exact = actual = 0
            for i, rate in enumerate(rates):
                exact += bins[i]
                actual += Fraction(str(rate)) * 125000
                check(actual == round(exact), name)
            check(actual + part["tail_bytes"] == part["input_bytes"], name)
        check(cursor == len(rows), name)
    check(files == set(folder.glob("*.csv")), "unexpected files")
    print(f"PASS {len(records)} records, {len(files)} CSVs, {seconds} seconds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", action="store_true")
    synthetic()
    if parser.parse_args().snapshot:
        verify_snapshot()
