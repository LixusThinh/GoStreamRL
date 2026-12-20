"""Offline checks for the raw network data workflow."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import network_data as data


def expect_error(error, call):
    try:
        call()
    except error:
        return
    raise AssertionError(f"expected {error.__name__}")


def main():
    entries = data.read_manifest(data.DATA / "sources.sha256")
    if len(entries) != 88:
        raise AssertionError("incomplete inventory")
    for name in ("../outside", "norway/../a.log", "ghent/logs_all.zip?x"):
        expect_error(ValueError, lambda: data.source_url(name))
    name = "ghent/logs_all.zip"
    sample = b"synthetic test bytes"
    digest = hashlib.sha256(sample).hexdigest()
    with TemporaryDirectory() as tmp, patch.object(data, "download") as download:
        root = Path(tmp)
        path = root / name
        download.side_effect = lambda url, dst: dst.write_bytes(sample)
        expect_error(FileNotFoundError, lambda: data.acquire(root, name, digest))
        download.assert_not_called()
        expect_error(ValueError, lambda: data.acquire(root, name, "0" * 64, True))
        if path.exists():
            raise AssertionError("published a bad download")
        data.acquire(root, name, digest, True)
        download.reset_mock()
        data.acquire(root, name, digest)
        data.acquire(root, name, digest, True)
        path.write_bytes(b"changed")
        expect_error(ValueError, lambda: data.acquire(root, name, digest, True))
        download.assert_not_called()
        if path.read_bytes() != b"changed":
            raise AssertionError("overwrote existing file")
    print("PASS inventory, paths, offline verification, checksum and no overwrite")


if __name__ == "__main__":
    main()
