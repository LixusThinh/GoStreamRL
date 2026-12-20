"""Build an offline Ireland LTE audit and a ZIP of S08-compatible CSVs."""

from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.environments.ireland_lte import overlap_groups, parse_lte
from scripts.network_data import DATA, acquire, read_manifest

SOURCE = "ireland/LTE_Dataset.zip"


def verified_source():
    digest = read_manifest(DATA / "sources.sha256")[SOURCE]
    acquire(DATA / "raw", SOURCE, digest)
    return DATA / "raw" / SOURCE, digest


def build(source, digest, dest):
    if dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "snapshot"
        stage.mkdir()
        records = []
        with ZipFile(source) as raw, ZipFile(stage / "traces.zip", "x") as output:
            names = sorted(n for n in raw.namelist() if not n.endswith("/"))
            if (len(names) != 135 or len(set(names)) != len(names)
                    or not all(name.endswith(".csv") for name in names)):
                raise ValueError("expected 135 distinct CSVs")
            for i, name in enumerate(names):
                data = raw.read(name)
                stats, runs = parse_lte(data)
                status = "quarantined" if stats["backwards"] else ("converted" if runs else "empty")
                record = dict(source=name, sha256=sha256(data).hexdigest(), **stats,
                              status=status, parts=[])
                records.append(record)
                for j, run in enumerate(runs):
                    member = f"trace_{i:03}_{j:05}.csv"
                    payload = run.csv_bytes()
                    output.writestr(ZipInfo(member), payload, compress_type=ZIP_DEFLATED)
                    record["parts"].append(dict(file=member, start=run.start.isoformat(),
                                                seconds=len(run.kbps),
                                                sha256=sha256(payload).hexdigest()))
        groups = overlap_groups(records)
        for record in records:
            record["group"] = groups[record["source"]]
        manifest = dict(version=1, source=SOURCE, raw_sha256=digest, logs=records)
        (stage / "index.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                          encoding="utf-8", newline="\n")
        stage.rename(dest)


if __name__ == "__main__":
    build(*verified_source(), DATA / "processed" / "ireland-v1")
