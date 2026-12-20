"""Build a local, versioned CSV snapshot from verified Norway and Ghent logs."""

from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.environments.trace_csv import load_trace_csv
from ml.environments.trace_preprocess import MAX_JITTER_MS, convert_log, csv_bytes
from scripts.network_data import DATA, acquire, read_manifest


def logs():
    raw = DATA / "raw"
    for name, digest in sorted(read_manifest(DATA / "sources.sha256").items()):
        if name.startswith("ireland/"):
            continue
        acquire(raw, name, digest)
        if name.startswith("norway/"):
            yield name, digest, (raw / name).read_bytes()
        else:
            with ZipFile(raw / name) as archive:
                members = sorted(archive.namelist())
                if len(set(members)) != 40 or len(members) != 40:
                    raise ValueError("expected 40 distinct Ghent logs")
                for member in members:
                    if not member.endswith(".log"):
                        raise ValueError("unexpected archive member")
                    yield f"{name}!{member}", digest, archive.read(member)


def write_log(directory, index, name, digest, data):
    record = dict(source=name, raw_sha256=digest, log_sha256=sha256(data).hexdigest())
    try:
        reverse, parts = convert_log(data)
    except ValueError as error:
        return dict(record, status="quarantined", reason=str(error), parts=[])
    record.update(status="converted", reversed=reverse, parts=[])
    for j, part in enumerate(parts):
        info = dict(start_ms=part.start_ms, duration_ms=part.duration_ms,
                    gap_before_ms=part.gap_before_ms, adjusted_ms=part.adjusted_ms,
                    input_bytes=part.input_bytes, seconds=len(part.seconds),
                    tail_ms=part.duration_ms % 1000, tail_bytes=part.tail_bytes)
        record["parts"].append(info)
        if not part.seconds:
            continue
        path = directory / f"trace_{index:03}_{j:03}.csv"
        payload = csv_bytes(part)
        with path.open("xb") as stream:
            stream.write(payload)
        recovered = tuple(Fraction(str(rate)) * 125000 for rate in load_trace_csv(path))
        if recovered != part.seconds:
            raise ValueError(f"byte mismatch: {path.name}")
        info.update(file=path.name, sha256=sha256(payload).hexdigest())
    return record


def main():
    dest = DATA / "processed" / "network-v1"
    if dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "snapshot"
        stage.mkdir()
        records = [write_log(stage, i, *entry) for i, entry in enumerate(logs())]
        manifest = dict(version=1, max_jitter_ms=MAX_JITTER_MS, logs=records)
        (stage / "index.json").write_text(json.dumps(manifest, indent=2) + "\n",
                                          encoding="utf-8", newline="\n")
        stage.rename(dest)
    print(f"{len(records)} logs, {len(list(dest.glob('*.csv')))} CSVs, "
          f"{sum(r['status'] == 'quarantined' for r in records)} quarantined")


if __name__ == "__main__":
    main()
