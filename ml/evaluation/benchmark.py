"""Deterministic paired benchmark of the four default ABR baselines."""

from fractions import Fraction
from hashlib import sha256
import json
import math
from pathlib import Path

from ml.environments.abr import BITRATES_KBPS
from ml.environments.episodes import Window, iter_windows, load_window
from ml.evaluation.paired import Replay, Scenario, Summary, compare_baselines

BENCHMARK_VERSION = 1
SPLITS_V1_SHA256 = "d9cdaca10a5aaddf93ef5fb2eadca6b1c677998514d2fa955d2c8d97d262e88f"
ALLOWED_SPLITS = ("train", "validation")
WINDOW_S = 192
SLICE_START_S = 0
BUFFER_CAPACITY_S = 30
SEGMENT_COUNT = 48
SEGMENT_DURATION_S = 4
CBR_SEGMENT_SIZES_BYTES = tuple(bitrate * 500 for bitrate in BITRATES_KBPS)
WEIGHTING = "equal_per_matched_window"

_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


def _require_int(value: object, name: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an int >= {minimum}")
    return value


def _validate_sha256_hex(value: object, name: str) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(c not in _HEX_DIGITS for c in value):
        raise ValueError(f"{name} must be a 64-character hexadecimal SHA-256 string")
    return value.lower()


def _to_json_number(value: int | float | Fraction | None) -> int | float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("boolean value is not a valid JSON metric number")
    if isinstance(value, Fraction):
        number = float(value)
    elif isinstance(value, float):
        number = value
    elif isinstance(value, int):
        return value
    else:
        raise ValueError(f"unsupported metric value type: {type(value).__name__}")
    if not math.isfinite(number):
        raise ValueError("metric value must be finite")
    return number


def cbr_video_segments(
    segment_count: int = SEGMENT_COUNT,
    segment_duration_s: int = SEGMENT_DURATION_S,
) -> tuple[tuple[tuple[int, ...], int], ...]:
    """Build synthetic constant-bitrate DASH segments for the six-level ladder."""
    count = _require_int(segment_count, "segment_count", minimum=1)
    duration_s = _require_int(segment_duration_s, "segment_duration_s", minimum=1)
    sizes_bytes = tuple(bitrate * 125 * duration_s for bitrate in BITRATES_KBPS)
    return tuple((sizes_bytes, duration_s) for _ in range(count))


def load_verified_manifest(
    manifest_path: str | Path,
    expected_sha256: str = SPLITS_V1_SHA256,
) -> tuple[dict, str]:
    """Verify the raw manifest SHA-256 digest before parsing JSON."""
    if not isinstance(manifest_path, (str, Path)):
        raise ValueError("manifest_path must be a str or pathlib.Path")
    expected = _validate_sha256_hex(expected_sha256, "expected_sha256")
    raw = Path(manifest_path).read_bytes()
    actual = sha256(raw).hexdigest()
    if actual != expected:
        raise ValueError(f"manifest sha256 mismatch: expected {expected}, got {actual}")
    manifest = json.loads(raw.decode("utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("manifest JSON root must be an object")
    return manifest, actual


def format_summary(summary: Summary) -> dict[str, object]:
    """Convert an S07 Summary into a JSON-serializable dictionary."""
    return {
        "policy": summary.policy,
        "completed": summary.completed,
        "exhausted": summary.exhausted,
        "matched": summary.matched,
        "mean_qoe_per_segment": _to_json_number(summary.mean_qoe_per_segment),
        "mean_bitrate_kbps": _to_json_number(summary.mean_bitrate_kbps),
        "mean_rebuffer_ratio": _to_json_number(summary.mean_rebuffer_ratio),
        "mean_startup_s": _to_json_number(summary.mean_startup_s),
        "mean_switch_count": _to_json_number(summary.mean_switch_count),
    }


def format_row(replay: Replay, window: Window) -> dict[str, object]:
    """Convert an S07 Replay and its Window metadata into a JSON row."""
    episode = replay.episode
    if episode is None:
        return {
            "scenario": replay.scenario,
            "source": window.source,
            "group": window.group,
            "policy": replay.policy,
            "exhausted_at": replay.exhausted_at,
            "qoe_per_segment": None,
            "bitrate_kbps": None,
            "rebuffer_ratio": None,
            "startup_s": None,
            "switch_count": None,
        }
    mean_bitrate = Fraction(sum(episode.bitrates_kbps), len(episode.bitrates_kbps))
    return {
        "scenario": replay.scenario,
        "source": window.source,
        "group": window.group,
        "policy": replay.policy,
        "exhausted_at": None,
        "qoe_per_segment": _to_json_number(episode.qoe.mean_qoe),
        "bitrate_kbps": _to_json_number(mean_bitrate),
        "rebuffer_ratio": _to_json_number(episode.qoe.rebuffer_ratio),
        "startup_s": _to_json_number(episode.playback.startup_s),
        "switch_count": episode.qoe.switch_count,
    }


def benchmark_split(
    manifest: dict,
    traces_dir: str | Path,
    split: str,
    *,
    window_s: int = WINDOW_S,
    capacity_s: int = BUFFER_CAPACITY_S,
    segment_count: int = SEGMENT_COUNT,
    segment_duration_s: int = SEGMENT_DURATION_S,
) -> dict[str, object]:
    """Run paired baseline evaluation on a single allowed split (train or validation)."""
    if not isinstance(split, str) or split not in ALLOWED_SPLITS:
        raise ValueError(f"split must be one of {ALLOWED_SPLITS}, got {split!r}")
    if not isinstance(traces_dir, (str, Path)):
        raise ValueError("traces_dir must be a str or pathlib.Path")
    capacity = _require_int(capacity_s, "capacity_s", minimum=1)
    segments = cbr_video_segments(
        segment_count=segment_count,
        segment_duration_s=segment_duration_s,
    )

    windows = [w for w in iter_windows(manifest, window_s=window_s) if w.split == split]
    scenarios: list[Scenario] = []
    windows_by_name: dict[str, Window] = {}
    for window in windows:
        name = f"{window.file}@{window.start_s}"
        if name in windows_by_name:
            raise ValueError(f"duplicate scenario name: {name}")
        rates = load_window(traces_dir, window)
        windows_by_name[name] = window
        scenarios.append(
            Scenario(
                name=name,
                rates_mbps=rates,
                segments=segments,
                start_s=SLICE_START_S,
                capacity_s=capacity,
            )
        )

    comparison = compare_baselines(scenarios)
    return {
        "rows": [format_row(row, windows_by_name[row.scenario]) for row in comparison.rows],
        "summaries": [format_summary(summary) for summary in comparison.summaries],
        "matched_names": list(comparison.matched_names),
    }


def run_benchmark(
    manifest_path: str | Path,
    traces_dir: str | Path,
    *,
    expected_sha256: str = SPLITS_V1_SHA256,
    window_s: int = WINDOW_S,
    capacity_s: int = BUFFER_CAPACITY_S,
    segment_count: int = SEGMENT_COUNT,
    segment_duration_s: int = SEGMENT_DURATION_S,
) -> dict[str, object]:
    """Verify the split manifest and benchmark train and validation separately."""
    manifest, manifest_sha256 = load_verified_manifest(
        manifest_path,
        expected_sha256=expected_sha256,
    )
    capacity = _require_int(capacity_s, "capacity_s", minimum=1)
    window_duration_s = _require_int(window_s, "window_s", minimum=1)
    segments = cbr_video_segments(
        segment_count=segment_count,
        segment_duration_s=segment_duration_s,
    )
    sizes_bytes, seg_duration_s = segments[0]

    train = benchmark_split(
        manifest,
        traces_dir,
        "train",
        window_s=window_duration_s,
        capacity_s=capacity,
        segment_count=segment_count,
        segment_duration_s=seg_duration_s,
    )
    validation = benchmark_split(
        manifest,
        traces_dir,
        "validation",
        window_s=window_duration_s,
        capacity_s=capacity,
        segment_count=segment_count,
        segment_duration_s=seg_duration_s,
    )

    config = {
        "version": BENCHMARK_VERSION,
        "manifest_sha256": manifest_sha256,
        "video": {
            "kind": "synthetic_cbr",
            "segment_count": len(segments),
            "segment_duration_s": seg_duration_s,
            "total_duration_s": len(segments) * seg_duration_s,
            "segment_sizes_bytes": list(sizes_bytes),
        },
        "ladder_kbps": list(BITRATES_KBPS),
        "buffer_capacity_s": capacity,
        "window_s": window_duration_s,
        "start_s": SLICE_START_S,
        "weighting": WEIGHTING,
    }
    return {
        "config": config,
        "train": train,
        "validation": validation,
    }


def serialize_benchmark(report: dict[str, object]) -> str:
    """Serialize a benchmark report to deterministic, strict UTF-8 JSON."""
    return json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
