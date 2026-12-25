"""Non-overlapping network trace windows for episodic ABR evaluation and training.

Each window specifies a contiguous slice of network trace duration in seconds
from a single normalized CSV file. A window of ``duration_s`` network seconds
does not guarantee that a video of the same duration will finish playing,
because startup delay, outages, or low throughput can exhaust the trace early.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from ml.environments.trace_csv import load_trace_csv


@dataclass(frozen=True)
class Window:
    source: str
    group: str
    split: str
    file: str
    sha256: str
    start_s: int
    duration_s: int


def _require_int(value: object, name: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an int >= {minimum}")
    return value


def _require_str(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a str")
    return value


def iter_windows(manifest: dict, window_s: int = 192) -> Iterator[Window]:
    """Yield non-overlapping windows of ``window_s`` network seconds per CSV.

    Windows are yielded in manifest order: log, file, then offset starting at 0.
    Each CSV is sliced independently with short trailing tails dropped. Logs
    marked ``split == "excluded"`` are skipped; all other splits are kept
    without throughput filtering.
    """
    duration_s = _require_int(window_s, "window_s", minimum=1)
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a dict")
    logs = manifest.get("logs")
    if not isinstance(logs, (list, tuple)):
        raise ValueError("manifest['logs'] must be a list or tuple")

    validated: list[tuple[str, str, str, str, str, int]] = []
    for log in logs:
        if not isinstance(log, dict):
            raise ValueError("each log entry must be a dict")
        for key in ("source", "group", "split", "files"):
            if key not in log:
                raise ValueError(f"missing log key: {key}")
        source = _require_str(log["source"], "source")
        group = _require_str(log["group"], "group")
        split = _require_str(log["split"], "split")
        files = log["files"]
        if not isinstance(files, (list, tuple)):
            raise ValueError("log['files'] must be a list or tuple")
        for entry in files:
            if not isinstance(entry, dict):
                raise ValueError("each file entry must be a dict")
            for key in ("file", "seconds", "sha256"):
                if key not in entry:
                    raise ValueError(f"missing file key: {key}")
            file_name = _require_str(entry["file"], "file")
            seconds = _require_int(entry["seconds"], "seconds", minimum=0)
            digest = _require_str(entry["sha256"], "sha256")
            if split != "excluded":
                validated.append((source, group, split, file_name, digest, seconds))

    for source, group, split, file_name, digest, seconds in validated:
        for start_s in range(0, seconds - duration_s + 1, duration_s):
            yield Window(
                source=source,
                group=group,
                split=split,
                file=file_name,
                sha256=digest,
                start_s=start_s,
                duration_s=duration_s,
            )


def load_window(folder: str | Path, window: Window) -> tuple[int | float, ...]:
    """Verify SHA-256 and return the exact ``[start_s, start_s + duration_s)`` slice.

    Reads a single normalized CSV under ``folder`` from a trusted snapshot via
    :func:`load_trace_csv`, preserving explicit zero-throughput seconds. Never
    concatenates or loops traces.
    """
    if not isinstance(folder, (str, Path)):
        raise ValueError("folder must be a str or pathlib.Path")
    if not isinstance(window, Window):
        raise ValueError("window must be a Window")
    start_s = _require_int(window.start_s, "start_s", minimum=0)
    duration_s = _require_int(window.duration_s, "duration_s", minimum=1)
    file_name = _require_str(window.file, "file")
    expected_sha256 = _require_str(window.sha256, "sha256")

    rel = Path(file_name)
    if (
        not file_name
        or rel.is_absolute()
        or rel.drive
        or rel.root
        or ".." in rel.parts
        or not rel.parts
    ):
        raise ValueError(f"invalid trace file path: {file_name!r}")

    path = Path(folder) / rel
    actual_sha256 = sha256(path.read_bytes()).hexdigest()
    if actual_sha256 != expected_sha256:
        raise ValueError(f"sha256 mismatch for {file_name}")

    rates = load_trace_csv(path)
    end_s = start_s + duration_s
    if end_s > len(rates):
        raise ValueError(
            f"window [{start_s}, {end_s}) exceeds trace length {len(rates)}"
        )
    return rates[start_s:end_s]
