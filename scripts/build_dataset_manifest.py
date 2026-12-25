"""Build the S08A network manifest, route/day splits and gap-mode CSV variants.

Reads the pinned Norway and Ghent logs (verified against sources.sha256), and writes
  datasets/processed/network-v2/{hold_last,zero}/*.csv   (local only, ignored by Git)
  datasets/manifests/network_traces.csv                   (tracked)
  datasets/manifests/splits_v2.csv                        (tracked)
Raw traces never enter Git: their license is unknown and Oboe forbids redistribution.
"""

import argparse
import csv
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
import io
from pathlib import Path
import re
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.environments.gap_fill import GAP_MODES, Stitched, stitch, stitched_csv_bytes
from ml.environments.outage_injection import derive_seed, estimate_markov, inject
from ml.environments.trace_preprocess import MAX_JITTER_MS, convert_log
from scripts.preprocess_traces import logs
from scripts.network_data import DATA

SEED = 20261225
PREPROCESSING_VERSION = "network-v2"
RULE_VERSION = "route-day-v1"
RATIOS = (("train", Fraction(70, 100)), ("validation", Fraction(15, 100)), ("test", Fraction(15, 100)))
MODES = {"bus", "car", "ferry", "metro", "train", "tram", "bicycle", "foot"}
NORWAY = re.compile(r"norway/([a-z]+)\.([a-z]+-[a-z]+)/report\.(\d{4}-\d{2}-\d{2})_(\d{4})(CES?T)\.log")
GHENT = re.compile(r"ghent/logs_all\.zip!report_([a-z]+)_([0-9]{4})\.log")
FIELDS = [
    "trace_id", "dataset_id", "source_file", "raw_sha256", "log_sha256", "country", "network_type",
    "mobility", "route_id", "session_day", "split_group", "license", "status", "quarantine_reason",
    "parts", "has_gaps", "gap_count", "gap_ms_total", "fill_s", "duration_s", "measured_bytes",
    "dropped_tail_bytes", "mean_mbps_hold_last", "mean_mbps_zero", "min_mbps_hold_last",
    "min_mbps_zero", "zero_frac_hold_last", "zero_frac_zero", "long_interval_s",
    "csv_sha256_hold_last", "csv_sha256_zero", "mean_mbps_long_zero", "zero_frac_long_zero",
    "long_zero_discarded_bytes", "csv_sha256_long_zero", "preprocessing_version", "max_jitter_ms", "seed", "split",
]


def describe(source):
    """Return identity fields for one log. Direction is merged into route_id."""
    if match := NORWAY.fullmatch(source):
        mode, endpoints, day, hhmm, zone = match.groups()
        a, b = sorted(endpoints.split("-"))
        route = f"{mode}.{a}-{b}"
        return dict(dataset_id="norway-hsdpa", country="NO", network_type="3G-HSDPA", mobility=mode,
                    route_id=route, session_day=day, split_group=f"{route}@{day}",
                    trace_id=f"norway__{mode}.{endpoints}__{day}_{hhmm}{zone}")
    if match := GHENT.fullmatch(source):
        mode, number = match.groups()
        return dict(dataset_id="ghent-4g", country="BE", network_type="4G-LTE", mobility=mode,
                    route_id=f"ghent.{mode}", session_day="", split_group=f"ghent.{mode}.{number}",
                    trace_id=f"ghent__{mode}_{number}")
    raise ValueError(f"unrecognized source: {source}")


def long_interval_seconds(data):
    """Seconds covered by rows whose interval exceeds max(2 s, 3x median). Not altered by resampling."""
    durations = [int(line.split()[5]) for line in data.splitlines()]
    limit = max(2000, 3 * statistics.median(durations))
    return sum(d for d in durations if d > limit) / 1000


STRESS_LEVELS = (("stress", 1), ("stress_x3", 3), ("stress_x5", 5))  # multiplier > 1 is a self-chosen parameter
STRESS_FIELDS = ["stress_id", "parent_trace_id", "label", "p_start_multiplier", "parameter_origin", "split",
                 "split_group", "fit_source", "p_start", "p_end", "seed", "duration_s", "outage_s", "outage_runs", "mean_mbps", "zero_frac", "csv_sha256"]


def zero_long_intervals(data):
    """Return (log bytes, discarded byte count) with long-interval rows set to 0 bytes.

    Assumption: a row whose interval exceeds max(2 s, 3x median) is an outage, not a smeared average.
    """
    lines = data.splitlines()
    durations = [int(line.split()[5]) for line in lines]
    limit = max(2000, 3 * statistics.median(durations))
    out, discarded = [], 0
    for line, duration in zip(lines, durations):
        fields = line.split()
        if duration > limit:
            discarded += int(fields[4])
            fields[4] = b"0"
        out.append(b" ".join(fields))
    return b"\n".join(out) + b"\n", discarded


def series_stats(seconds):
    total = sum(seconds)
    return dict(mean=f"{total * 8 / 1_000_000 / len(seconds):.6f}",
                min=f"{min(seconds) * 8 / 1_000_000:.6f}",
                zero=f"{sum(1 for s in seconds if s == 0) / len(seconds):.6f}")


def assign_splits(groups, seed=SEED):
    """groups: {group_id: (stratum, seconds)} -> {group_id: split}.

    Whole groups stay together. Within each stratum groups are ordered by a seeded hash and
    each goes to the split with the largest remaining share of the 70/15/15 target (by seconds).
    A stratum of None is an out-of-distribution source and is never mixed into the in-source splits.
    """
    result = {}
    strata = defaultdict(list)
    for group, (stratum, seconds) in groups.items():
        if stratum is None:
            result[group] = "ood_test"
        else:
            strata[stratum].append((sha256(f"{seed}:{group}".encode()).hexdigest(), group, seconds))
    for stratum, items in strata.items():
        items.sort()
        total = sum(s for _, _, s in items)
        assigned = Counter()
        for _, group, seconds in items:
            deficit = {name: ratio * total - assigned[name] for name, ratio in RATIOS}
            best = max(deficit, key=lambda name: (deficit[name], -[n for n, _ in RATIOS].index(name)))
            assigned[best] += seconds
            result[group] = best
    return result


def build(root=DATA):
    out = root / "processed" / PREPROCESSING_VERSION
    rows, variants, series = [], {}, {}
    for source, digest, data in logs():
        info = describe(source)
        row = dict(info, source_file=source, raw_sha256=digest, log_sha256=sha256(data).hexdigest(),
                   license="UNKNOWN", preprocessing_version=PREPROCESSING_VERSION,
                   max_jitter_ms=MAX_JITTER_MS, seed=SEED, quarantine_reason="", split="excluded")
        try:
            _, parts = convert_log(data)
        except ValueError as error:
            rows.append(dict(row, status="quarantined", quarantine_reason=str(error)))
            continue
        stitched = {mode: stitch(parts, mode) for mode in GAP_MODES}
        hold, zero = stitched["hold_last"], stitched["zero"]
        if not hold.seconds:
            rows.append(dict(row, status="quarantined", quarantine_reason="no complete second"))
            continue
        gaps = [p.gap_before_ms for p in parts[1:] if p.gap_before_ms]
        assert len(hold.seconds) == len(zero.seconds) and hold.measured_bytes == zero.measured_bytes
        payload = {mode: stitched_csv_bytes(s) for mode, s in stitched.items()}
        h, z = series_stats(hold.seconds), series_stats(zero.seconds)
        row.update(status="converted", parts=len(parts), has_gaps=int(bool(gaps)), gap_count=len(gaps),
                   gap_ms_total=sum(gaps), fill_s=sum(n for _, n in hold.fills), duration_s=len(hold.seconds),
                   measured_bytes=hold.measured_bytes, dropped_tail_bytes=hold.dropped_tail_bytes,
                   mean_mbps_hold_last=h["mean"], mean_mbps_zero=z["mean"], min_mbps_hold_last=h["min"],
                   min_mbps_zero=z["min"], zero_frac_hold_last=h["zero"], zero_frac_zero=z["zero"],
                   long_interval_s=f"{long_interval_seconds(data):.3f}",
                   csv_sha256_hold_last=sha256(payload["hold_last"]).hexdigest(),
                   csv_sha256_zero=sha256(payload["zero"]).hexdigest())
        long_data, discarded = zero_long_intervals(data)
        lz = stitch(convert_log(long_data)[1], "zero")
        payload["long_zero"] = stitched_csv_bytes(lz)
        lstat = series_stats(lz.seconds)
        row.update(mean_mbps_long_zero=lstat["mean"], zero_frac_long_zero=lstat["zero"],
                   long_zero_discarded_bytes=discarded, csv_sha256_long_zero=sha256(payload["long_zero"]).hexdigest())
        rows.append(row)
        variants[row["trace_id"]] = payload
        series[row["trace_id"]] = zero.seconds

    groups = {}
    for row in rows:
        if row["status"] == "converted":
            stratum = None if row["dataset_id"] == "ghent-4g" else row["mobility"]
            _, seconds = groups.get(row["split_group"], (stratum, 0))
            groups[row["split_group"]] = (stratum, seconds + row["duration_s"])
    split = assign_splits(groups)
    for row in rows:
        if row["status"] == "converted":
            row["split"] = split[row["split_group"]]
    check(rows, variants)
    return out, rows, variants, stress(rows, series)


def stress(rows, series):
    """Markov outage copies of in-source traces. Parameters are fitted on observed Ghent outages only."""
    ghent = [series[r["trace_id"]] for r in rows if r["status"] == "converted" and r["dataset_id"] == "ghent-4g"]
    fit = estimate_markov(ghent)
    copies, table = {}, []
    for label, mult in STRESS_LEVELS:
        p_start = min(1.0, fit["p_start"] * mult)
        origin = "fitted on ghent-4g" if mult == 1 else f"self-chosen: fitted p_start x{mult}"
        for r in rows:
            if r["status"] != "converted" or r["dataset_id"] != "norway-hsdpa":
                continue
            seed = derive_seed(SEED, r["trace_id"])
            values, seconds, runs = inject(series[r["trace_id"]], p_start, fit["p_end"], seed)
            payload = stitched_csv_bytes(Stitched(values, (), sum(values), 0, 0, 0))
            st = series_stats(values)
            stress_id = f"{label}__" + r["trace_id"]
            copies[stress_id] = payload
            table.append(dict(stress_id=stress_id, parent_trace_id=r["trace_id"], label=label,
                              p_start_multiplier=mult, parameter_origin=origin, split=r["split"],
                              split_group=r["split_group"], fit_source="ghent-4g observed zero seconds",
                              p_start=f"{p_start:.6f}", p_end=f"{fit['p_end']:.6f}", seed=seed,
                              duration_s=len(values), outage_s=seconds, outage_runs=runs, mean_mbps=st["mean"],
                              zero_frac=st["zero"], csv_sha256=sha256(payload).hexdigest()))
    return copies, table, fit


def check(rows, variants):
    ids = [r["trace_id"] for r in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate trace_id")
    where = defaultdict(set)
    for r in rows:
        if r["status"] == "converted":
            where[r["split_group"]].add(r["split"])
    if any(len(v) != 1 for v in where.values()):
        raise ValueError("a split_group spans several splits")
    for mode in GAP_MODES:
        digests = [r[f"csv_sha256_{mode}"] for r in rows if r["status"] == "converted"]
        if len(set(digests)) != len(digests):
            raise ValueError(f"duplicate stitched trace in mode {mode}")


def write(out, rows, variants, stressed, manifests):
    if out.exists():
        raise FileExistsError(out)
    manifests.mkdir(parents=True, exist_ok=True)
    for mode in (*GAP_MODES, "long_zero"):
        (out / mode).mkdir(parents=True)
        for trace_id, payload in variants.items():
            with (out / mode / f"{trace_id}.csv").open("xb") as stream:
                stream.write(payload[mode])
    for label, _ in STRESS_LEVELS:
        (out / label).mkdir()
    for stress_id, payload in stressed[0].items():
        with (out / stress_id.split("__")[0] / f"{stress_id}.csv").open("xb") as stream:
            stream.write(payload)
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, STRESS_FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(sorted(stressed[1], key=lambda r: r["stress_id"]))
    (manifests / "stress_traces.csv").write_bytes(buffer.getvalue().encode("utf-8"))
    for name, fields, make in (
        ("network_traces.csv", FIELDS, lambda r: r),
        ("splits_v2.csv", ["trace_id", "split", "split_group", "rule_version", "seed"],
         lambda r: dict(r, rule_version=RULE_VERSION)),
    ):
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(make(r) for r in sorted(rows, key=lambda r: r["trace_id"]))
        (manifests / name).write_bytes(buffer.getvalue().encode("utf-8"))


def summarize(rows):
    seconds, count = Counter(), Counter()
    for r in rows:
        if r["status"] == "converted":
            seconds[r["split"]] += r["duration_s"]
            count[r["split"]] += 1
    return {k: (count[k], seconds[k]) for k in sorted(seconds)}


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    out, rows, variants, stressed = build()
    write(out, rows, variants, stressed, Path(__file__).resolve().parents[1] / "datasets" / "manifests")
    print(len(rows), "logs;", sum(r["status"] == "quarantined" for r in rows), "quarantined")
    print(summarize(rows))
    fit = stressed[2]
    print(f"stress copies {len(stressed[0])}, p_start={fit['p_start']:.6f}, p_end={fit['p_end']:.6f}, "
          f"injected outage seconds {sum(r['outage_s'] for r in stressed[1])}")
