"""Build the Oboe manifest and 1 s CSVs from a local clone of USC-NSL/Oboe.

Oboe bandwidth is policy-induced (observed per chunk in one ABR session), so rows carry
policy_induced=true and the whole source is held out as ``external_policy_induced``.
Raw traces and generated CSVs stay local; only the manifest is tracked.
"""

import argparse
import csv
from hashlib import sha256
import io
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.environments.oboe_convert import convert

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ["trace_id", "dataset_id", "source_file", "raw_sha256", "license", "policy_induced", "split", "status",
          "quarantine_reason", "chunks", "duration_s", "mean_mbps", "min_mbps", "zero_frac", "csv_sha256"]


def build(traces):
    rows, payloads = [], {}
    for path in sorted(traces.glob("trace_*.txt"), key=lambda p: int(re.search(r"\d+", p.stem).group())):
        raw = path.read_bytes()
        trace_id = "oboe__" + path.stem
        row = dict(trace_id=trace_id, dataset_id="oboe", source_file=f"oboe/{path.name}",
                   raw_sha256=sha256(raw).hexdigest(), license="UNKNOWN", policy_induced="true",
                   split="external_policy_induced", quarantine_reason="", chunks="")
        try:
            seconds, data, _ = convert(raw.decode("ascii"))
        except ValueError as error:
            rows.append(dict(row, status="quarantined", quarantine_reason=str(error)))
            continue
        total = sum(seconds)
        payloads[trace_id] = data
        rows.append(dict(row, status="converted", chunks=len(raw.splitlines()) // 2, duration_s=len(seconds),
                         mean_mbps=f"{float(total) * 8 / 1e6 / len(seconds):.6f}",
                         min_mbps=f"{float(min(seconds)) * 8 / 1e6:.6f}",
                         zero_frac=f"{sum(1 for s in seconds if s == 0) / len(seconds):.6f}",
                         csv_sha256=sha256(data).hexdigest()))
    return rows, payloads


def write(rows, payloads, out, manifests):
    if out.exists():
        raise FileExistsError(out)
    out.mkdir(parents=True)
    for trace_id, data in payloads.items():
        with (out / f"{trace_id}.csv").open("xb") as stream:
            stream.write(data)
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    manifests.mkdir(parents=True, exist_ok=True)
    (manifests / "oboe_traces.csv").write_bytes(buffer.getvalue().encode("utf-8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--traces", type=Path, required=True, help="Oboe repo traces/ directory (local, not in Git)")
    parser.add_argument("--out", type=Path, default=ROOT / "datasets" / "processed" / "network-v2" / "oboe")
    args = parser.parse_args()
    rows, payloads = build(args.traces)
    write(rows, payloads, args.out, ROOT / "datasets" / "manifests")
    print(len(rows), "traces;", sum(r["status"] == "quarantined" for r in rows), "quarantined;",
          sum(int(r["duration_s"]) for r in rows if r["status"] == "converted"), "seconds")
