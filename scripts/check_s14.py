"""Audit S14 JSON by replaying CSV slices without the benchmark or paired runner."""
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml.agents.baselines import FixedPolicy, ThroughputPolicy, LinearBufferPolicy
from ml.agents.bola import NominalBolaPolicy
from ml.environments.abr import ABREnvironment
from ml.environments.trace_clock import TraceExhausted
from ml.environments.trace_csv import load_trace_csv
from ml.evaluation.rollout import run_policy

POLICIES = (FixedPolicy, ThroughputPolicy, LinearBufferPolicy, NominalBolaPolicy)
FIELDS = ("qoe_per_segment", "bitrate_kbps", "rebuffer_ratio", "startup_s", "switch_count")
VIDEO = [((150000, 375000, 600000, 925000, 1425000, 2150000), 4)] * 48


def verify(actual, expected, key):
    if isinstance(expected, float):
        if type(actual) in (int, float) and math.isclose(actual, expected, rel_tol=1e-11, abs_tol=1e-11):
            return
    elif actual == expected:
        return
    raise ValueError((key, actual, expected))


def replay(env, factory):
    try:
        episode = run_policy(env, factory())
    except TraceExhausted:
        return env.observation.segment_index, (None,) * 5
    rates = episode.bitrates_kbps
    quality = [math.log(x / 300) for x in rates]
    changes = [abs(x - y) for x, y in zip(quality, quality[1:])]
    stalls = float(episode.playback.rebuffer_s)
    qoe = (sum(quality) - sum(changes) - 2.66 * stalls) / 48
    return None, (qoe, sum(rates) / 48, stalls / (192 + stalls),
                  float(episode.playback.startup_s), sum(x > 0 for x in changes))


def check(report):
    verify(set(report), {"config", "train", "validation"}, "splits")
    folder = ROOT / "datasets/processed"
    logs = json.loads((folder / "splits-v1.json").read_bytes())["logs"]
    for split, size in (("train", 324), ("validation", 28)):
        data = report[split]
        verify(len(data["rows"]), size * 4, split)
        rows = iter(data["rows"])
        common = []
        successful = [0] * 4
        samples = [[] for _ in POLICIES]
        for log in logs:
            if log["split"] != split:
                continue
            for part in log["files"]:
                rates = load_trace_csv(folder / "network-v1" / part["file"])
                for start in range(0, len(rates) - 191, 192):
                    name = f"{part['file']}@{start}"
                    env = ABREnvironment(rates[start:start+192], VIDEO, capacity_s=30)
                    values = []
                    for i, factory in enumerate(POLICIES):
                        row = next(rows)
                        failed, metrics = replay(env, factory)
                        expected = dict(scenario=name, policy=factory.__name__, source=log["source"],
                                        group=log["group"], exhausted_at=failed, **dict(zip(FIELDS, metrics)))
                        for key, value in expected.items():
                            verify(row[key], value, (name, key))
                        successful[i] += failed is None
                        values.append(metrics)
                    if all(v[0] is not None for v in values):
                        common.append(name)
                        for bucket, v in zip(samples, values):
                            bucket.append(v)
        verify(data["matched_names"], common, split)
        for i, (factory, summary) in enumerate(zip(POLICIES, data["summaries"], strict=True)):
            verify(summary["policy"], factory.__name__, split)
            verify(summary["completed"], successful[i], split)
            verify(summary["exhausted"], size - successful[i], split)
            verify(summary["matched"], len(common), split)
            for j, field in enumerate(FIELDS):
                avg = math.fsum(v[j] for v in samples[i]) / len(common) if common else None
                verify(summary["mean_" + field], avg, field)
        print("PASS", split, size, successful, len(common))


if __name__ == "__main__":
    check(json.loads(Path(sys.argv[1]).read_bytes()))
