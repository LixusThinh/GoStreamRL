"""CLI for deterministic paired baseline benchmarking on train and validation splits."""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ml.evaluation.benchmark import (
    SPLITS_V1_SHA256,
    run_benchmark,
    serialize_benchmark,
)

PROCESSED_DIR = ROOT / "datasets" / "processed"
DEFAULT_MANIFEST = PROCESSED_DIR / "splits-v1.json"
DEFAULT_TRACES_DIR = PROCESSED_DIR / "network-v1"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the deterministic paired baseline benchmark on train and validation."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST,
        help="Path to the split manifest JSON file.",
    )
    parser.add_argument(
        "--traces-dir",
        type=Path,
        default=DEFAULT_TRACES_DIR,
        help="Path to the normalized trace CSV directory.",
    )
    parser.add_argument(
        "--expected-sha256",
        default=SPLITS_V1_SHA256,
        help="Expected SHA-256 hex digest of the split manifest.",
    )
    args = parser.parse_args(argv)

    report = run_benchmark(
        args.manifest,
        args.traces_dir,
        expected_sha256=args.expected_sha256,
    )
    payload = serialize_benchmark(report)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
