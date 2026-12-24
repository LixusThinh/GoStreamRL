"""Conservative extraction of consecutive active samples from UCC LTE logs."""

from collections import Counter
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
from io import StringIO
import re

FORMAT = "%Y.%m.%d_%H.%M.%S"
SECOND = timedelta(seconds=1)


@dataclass(frozen=True)
class Run:
    start: datetime
    kbps: tuple[int, ...]

    def csv_bytes(self):
        rows = ["second,rate_mbps"]
        for i, rate in enumerate(self.kbps):
            rows.append(f"{i},{rate // 1000}.{rate % 1000:03d}")
        return ("\n".join(rows) + "\n").encode("ascii")


def parse_lte(data: bytes) -> tuple[dict, tuple[Run, ...]]:
    """Audit one CSV. Never infer missing observations from adjacent rates."""
    reader = csv.reader(StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    samples = {}
    modes = Counter()
    rows = idle = backwards = 0
    previous = None
    try:
        header = next(reader, [])
        required = ("Timestamp", "State", "DL_bitrate", "NetworkMode")
        if not set(required) <= set(header) or len(header) != len(set(header)):
            raise ValueError("missing or duplicate column")
        columns = [header.index(key) for key in required]
        for row in reader:
            if len(row) != len(header):
                raise ValueError(f"wrong field count at line {reader.line_num}")
            stamp, state, rate, mode = (row[i] for i in columns)
            if (not re.fullmatch(r"[0-9]{4}(?:\.[0-9]{2}){2}_[0-9]{2}(?:\.[0-9]{2}){2}", stamp)
                    or state not in ("D", "I") or not re.fullmatch("[0-9]+", rate)):
                raise ValueError(f"invalid sample at line {reader.line_num}")
            time = datetime.strptime(stamp, FORMAT)
            rows += 1
            idle += state == "I"
            modes[mode] += 1
            if previous is not None and time < previous:
                backwards += 1
            previous = time
            samples.setdefault(time, set()).add((state, int(rate)))
    except csv.Error as exc:
        raise ValueError("invalid CSV") from exc
    if not samples:
        raise ValueError("empty log")

    start, end = min(samples), max(samples)
    stats = dict(start=start.isoformat(), end=end.isoformat(), rows=rows, idle_rows=idle,
                 modes=dict(modes), duplicate_rows=rows - len(samples),
                 conflicts=sum(len(v) > 1 for v in samples.values()),
                 missing_seconds=int((end - start).total_seconds()) + 1 - len(samples),
                 backwards=backwards)
    if backwards:
        return stats, ()

    runs = []
    rates = []
    previous = None
    for time, values in samples.items():
        if len(values) != 1:
            continue
        state, rate = next(iter(values))
        if state != "D":
            continue
        if previous is None or time - previous != SECOND:
            if rates:
                runs.append(Run(first, tuple(rates)))
            first = time
            rates = []
        rates.append(rate)
        previous = time
    if rates:
        runs.append(Run(first, tuple(rates)))
    return stats, tuple(runs)


def overlap_groups(records):
    """Group overlapping inclusive time spans transitively, across operators."""
    groups = {}
    until = None
    number = 0
    for record in sorted(records, key=lambda r: (r["start"], r["source"])):
        if until is None or record["start"] > until:
            number += 1
            until = record["end"]
        else:
            until = max(until, record["end"])
        groups[record["source"]] = number
    return groups
