"""Audit non-overlapping S13 windows against the local S12 snapshot."""
from collections import Counter
import csv
from decimal import Decimal
import json
from pathlib import Path
import sys

from check_s12 import check as check_s12
from split_traces import DEST, ROOT

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.environments.episodes import iter_windows, load_window


def check():
    check_s12()
    manifest = json.loads(DEST.read_bytes())
    windows = iter(iter_windows(manifest))
    counts = Counter()
    folder = ROOT / "network-v1"
    for log in json.loads(DEST.read_bytes())["logs"]:
        for part in log["files"]:
            with (folder / part["file"]).open(encoding="utf-8-sig", newline="") as stream:
                rates = [Decimal(row["rate_mbps"]) for row in csv.DictReader(stream)]
            if len(rates) != part["seconds"]:
                raise ValueError(part["file"])
            for end in range(192, len(rates) + 1, 192):
                w = next(windows)
                expected = (log["source"], log["group"], log["split"], part["file"],
                            part["sha256"], end - 192, 192)
                if (w.source, w.group, w.split, w.file, w.sha256, w.start_s, w.duration_s) != expected:
                    raise ValueError(expected)
                samples = load_window(folder, w)
                if not isinstance(samples, tuple) or [Decimal(str(x)) for x in samples] != rates[end-192:end]:
                    raise ValueError(w)
                counts[w.split] += 1
    if list(windows) or counts != dict(train=324, validation=28, test=71, external_test=72):
        raise ValueError(counts)
    print("PASS", sum(counts.values()), counts)


if __name__ == "__main__":
    check()
