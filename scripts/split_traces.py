"""Build a reproducible split manifest for the verified network-v1 snapshot."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "datasets" / "processed"
INDEX = "3bc7b39b1389e2b7b7d30e54aaa04400b1ba587877848583fb607e2f46417d8b"
DEST = ROOT / "splits-v1.json"


def assignment(source):
    if source.startswith("ghent/logs_all.zip!"):
        return "ghent", "external_test"
    country, route, _ = source.split("/")
    mode, endpoints = route.split(".")
    a, b = sorted(endpoints.split("-"))
    if country != "norway" or mode not in {"bus", "car", "tram", "ferry", "train", "metro"}:
        raise ValueError(source)
    split = {"train": "validation", "metro": "test"}.get(mode, "train")
    return f"{mode}.{a}-{b}", split


def build(folder):
    data = (folder / "index.json").read_bytes()
    if sha256(data).hexdigest() != INDEX:
        raise ValueError("unexpected network-v1 index")
    records = []
    hashes = set()
    for log in json.loads(data)["logs"]:
        group, split = assignment(log["source"])
        if log["status"] == "quarantined":
            split = "excluded"
        files = []
        for part in log["parts"]:
            if "file" not in part:
                continue
            digest = sha256((folder / part["file"]).read_bytes()).hexdigest()
            if digest != part["sha256"] or digest in hashes:
                raise ValueError(part["file"])
            hashes.add(digest)
            files.append({k: part[k] for k in ("file", "seconds", "sha256")})
        if log["log_sha256"] in hashes:
            raise ValueError(log["source"])
        hashes.add(log["log_sha256"])
        records.append(dict(source=log["source"], group=group, split=split, files=files))
    return dict(version=1, index_sha256=INDEX, logs=records)


def serialize(manifest):
    return (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()


if __name__ == "__main__":
    manifest = build(ROOT / "network-v1")
    payload = serialize(manifest)
    with DEST.open("xb") as out:
        out.write(payload)
    seconds = Counter()
    for log in manifest["logs"]:
        seconds[log["split"]] += sum(f["seconds"] for f in log["files"])
    print(seconds)
