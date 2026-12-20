"""Fetch or verify the pinned raw network traces without extracting archives."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

DATA = Path(__file__).resolve().parents[1] / "datasets"
NORWAY = "https://skulddata.cs.umass.edu/traces/mmsys/2013/pathbandwidth/"
ARCHIVES = {
    "ghent/logs_all.zip": "https://users.ugent.be/~jvdrhoof/dataset-4g/logs/logs_all.zip",
    "ireland/LTE_Dataset.zip": "https://cs1dev.ucc.ie/misl/4G_Dataset/LTE_Dataset.zip",
}


def source_url(name):
    if name in ARCHIVES:
        return ARCHIVES[name]
    if re.fullmatch(r"norway/[a-z]+(?:[.-][a-z]+)+/report[.][0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4}CES?T[.]log", name):
        return NORWAY + name.removeprefix("norway/")
    raise ValueError(f"unknown trace path: {name}")


def read_manifest(path):
    entries = {}
    for line in path.read_text(encoding="ascii").splitlines():
        digest, _, name = line.partition("  ")
        source_url(name)
        if not re.fullmatch("[0-9a-f]{64}", digest) or name in entries:
            raise ValueError(f"invalid checksum or duplicate name: {name}")
        entries[name] = digest
    if len(entries) != 88 or not ARCHIVES.keys() <= entries.keys():
        raise ValueError("expected 86 Norway logs and both archives")
    return entries


def download(url, target):
    subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https", "--retry", "2",
                    "--max-time", "60", "--max-filesize", "16777216",
                    "--output", str(target), url], check=True)


def verify_file(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"SHA-256 mismatch: {path}")


def acquire(root, name, digest, fetch=False):
    url = source_url(name)
    path = root / name
    if root.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"path outside raw directory: {name}")
    receipt = path.with_suffix(path.suffix + ".json")
    if receipt.is_symlink() or path.is_symlink():
        raise ValueError(f"unexpected link: {name}")
    if fetch and not path.exists():
        if receipt.exists():
            raise ValueError(f"orphan receipt: {name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as tmp:
            candidate = Path(tmp) / "download"
            download(url, candidate)
            verify_file(candidate, digest)
            # Publish only verified files. A concurrent writer wins without overwrite.
            os.link(candidate, path)
        metadata = dict(url=url, sha256=digest, size=path.stat().st_size,
                        retrieved_utc=datetime.now(timezone.utc).isoformat())
        with receipt.open("x", encoding="utf-8") as stream:
            json.dump(metadata, stream)
    verify_file(path, digest)
    meta = json.loads(receipt.read_text(encoding="utf-8"))
    if (not isinstance(meta, dict) or meta.get("url") != url
            or meta.get("sha256") != digest or type(meta.get("size")) is not int
            or meta["size"] != path.stat().st_size
            or not isinstance(meta.get("retrieved_utc"), str)
            or datetime.fromisoformat(meta["retrieved_utc"]).tzinfo != timezone.utc):
        raise ValueError(f"invalid receipt: {name}")
    return path.stat().st_size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("fetch", "verify"))
    args = parser.parse_args()
    entries = read_manifest(DATA / "sources.sha256")
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(acquire, DATA / "raw", name, digest, args.action == "fetch")
                for name, digest in entries.items()]
        size = sum(job.result() for job in jobs)
    print(f"Verified {len(entries)} raw files and receipts ({size} bytes)")


if __name__ == "__main__":
    main()
