"""Write datasets/manifests/SPLIT_LOCK.json: hashes of every tracked manifest plus the evaluation standard.

The lock records what 'final split' means for S10 onward. Changing any listed file changes its hash,
so a later edit is visible. License status stays UNKNOWN; Belgium and Ireland 5G answers are pending.
"""

from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = ROOT / "datasets" / "manifests"
FILES = ["network_traces.csv", "splits_v2.csv", "stress_traces.csv", "oboe_traces.csv", "starlink_traces.csv",
         "fcc_synthetic.csv", "fcc_distribution.json"]


def main():
    target = MANIFESTS / "SPLIT_LOCK.json"
    lock = {
        "lock_version": 1,
        "split_rule": "route-day-v1",
        "split_seed": 20261225,
        "standard_window_s": 240,
        "secondary_window_s": 192,
        "secondary_window_note": "Oboe (~178 s) and FCC synthetic (200 s) are shorter than 240 s; report them at 192 s only.",
        "video": {"segments": 48, "segment_s": 4, "kind": "synthetic_cbr", "ladder_kbps": [300, 750, 1200, 1850, 2850, 4300]},
        "buffer_capacity_s": 30,
        "gap_mode_for_training": "zero",
        "reserved": "test is never used for development; ood_test, oboe, starlink and synthetic are evaluation only",
        "license_status": "UNKNOWN for all sources; Belgium and Ireland 5G replies pending",
        "manifest_sha256": {name: sha256((MANIFESTS / name).read_bytes()).hexdigest() for name in FILES},
    }
    with target.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(lock, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
