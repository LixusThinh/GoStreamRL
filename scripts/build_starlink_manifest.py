"""Build the Starlink (StarNet US) manifest and 1 s CSVs from local text logs.

Only ``network_measurements.log`` text is read; the pickle files in the download are never opened.
Each log session becomes one or more gap-free segments; segments shorter than MIN_SEGMENT_S are dropped.
The whole source is held out as ``ood_test``. Raw logs and generated CSVs stay local.
"""

import argparse
import csv
from hashlib import sha256
import io
from pathlib import Path
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.environments.starlink_convert import csv_bytes, samples, segments

ROOT = Path(__file__).resolve().parents[1]
MIN_SEGMENT_S = 193
# quality_flag=mostly_zero marks traces with >50% zero seconds. The log cannot tell a dish outage from an idle probe,
# so such traces are kept in the manifest but must be reported separately, never as observed outage.
FIELDS = ["trace_id", "dataset_id", "session", "split_group", "start_ds", "source_file", "raw_sha256", "license",
          "country", "network_type", "split", "duration_s", "mean_mbps", "min_mbps", "zero_frac", "quality_flag", "csv_sha256"]


def file_digest(path):
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def build(root):
    rows, payloads, dropped = [], {}, {"short_segments": 0, "short_seconds": 0}
    for session in sorted(p for p in root.iterdir() if p.is_dir() and (p / "network_measurements.log").exists()):
        log = session / "network_measurements.log"
        with log.open(encoding="ascii", errors="strict") as stream:
            segs = segments(samples(stream))
        digest = file_digest(log)
        for n, (start, values) in enumerate(segs):
            if len(values) < MIN_SEGMENT_S:
                dropped["short_segments"] += 1
                dropped["short_seconds"] += len(values)
                continue
            trace_id = f"starlink-us__{session.name}__{n:04d}"
            data = csv_bytes(values)
            payloads[trace_id] = data
            rows.append(dict(trace_id=trace_id, dataset_id="starlink-us", session=session.name,
                             split_group=f"starlink-us.{session.name}", start_ds=start * 10,
                             source_file=f"starlink/us/{session.name}/network_measurements.log",
                             raw_sha256=digest, license="UNKNOWN", country="US", network_type="Starlink",
                             split="ood_test", duration_s=len(values),
                             mean_mbps=f"{statistics.fmean(values) / 1e6:.6f}",
                             min_mbps=f"{min(values) / 1e6:.6f}",
                             zero_frac=f"{sum(1 for v in values if v == 0) / len(values):.6f}",
                             quality_flag="mostly_zero" if sum(1 for v in values if v == 0) * 2 > len(values) else "",
                             csv_sha256=sha256(data).hexdigest()))
    return rows, payloads, dropped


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
    (manifests / "starlink_traces.csv").write_bytes(buffer.getvalue().encode("utf-8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="local StarNet US folder (not in Git)")
    parser.add_argument("--out", type=Path, default=ROOT / "datasets" / "processed" / "network-v2" / "starlink")
    args = parser.parse_args()
    rows, payloads, dropped = build(args.root)
    write(rows, payloads, args.out, ROOT / "datasets" / "manifests")
    print(len(rows), "segments;", sum(int(r["duration_s"]) for r in rows), "seconds;", dropped)
