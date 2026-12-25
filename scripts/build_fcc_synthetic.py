"""Generate FCC-distribution synthetic traces (label ``synthetic``) and their manifest.

Level: sampled from datasets/manifests/fcc_distribution.json (real FCC MBA quantiles, 0.2-6 Mbps).
Fluctuation (assumptions, recorded per row): AR(1) on log-rate, phi=0.95; sigma_log is the FCC
per-unit cv (calm) or 3x that (variable). CSVs stay local; only the manifest is tracked.
"""

import argparse
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import random
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.environments.fcc_synthetic import csv_bytes, generate, sample_level
from ml.environments.outage_injection import derive_seed

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261225
SECONDS = 200
COUNT = 100
PHI = 0.95
FIELDS = ["trace_id", "label", "variant", "parameter_origin", "split", "seed", "level_mbps", "sigma_log", "phi",
          "duration_s", "mean_mbps", "min_mbps", "csv_sha256"]


def build(table):
    quantiles, cv = table["quantiles_mbps"], table["per_unit_cv_median"]
    variants = (("calm", cv, "sigma_log = FCC per-unit cv (measured across tests); phi self-chosen"),
                ("variable", 3 * cv, "sigma_log = 3 x FCC per-unit cv and phi both self-chosen"))
    rows, payloads = [], {}
    for variant, sigma, origin in variants:
        for n in range(COUNT):
            trace_id = f"synthetic-fcc-{variant}__{n:04d}"
            seed = derive_seed(SEED, trace_id)
            level = sample_level(random.Random(seed ^ 0x5EED).random(), quantiles)
            values = generate(level, sigma, PHI, SECONDS, seed)
            data = csv_bytes(values)
            payloads[trace_id] = data
            rows.append(dict(trace_id=trace_id, label="synthetic", variant=variant, parameter_origin=origin,
                             split="synthetic", seed=seed, level_mbps=f"{level:.6f}", sigma_log=f"{sigma:.4f}",
                             phi=PHI, duration_s=SECONDS, mean_mbps=f"{statistics.fmean(values):.6f}",
                             min_mbps=f"{min(values):.6f}", csv_sha256=sha256(data).hexdigest()))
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
    (manifests / "fcc_synthetic.csv").write_bytes(buffer.getvalue().encode("utf-8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "datasets" / "processed" / "network-v2" / "fcc_synthetic")
    args = parser.parse_args()
    manifests = ROOT / "datasets" / "manifests"
    rows, payloads = build(json.loads((manifests / "fcc_distribution.json").read_text()))
    write(rows, payloads, args.out, manifests)
    means = [float(r["mean_mbps"]) for r in rows]
    print(len(rows), "traces; mean Mbps min/median/max", min(means), statistics.median(means), max(means))
