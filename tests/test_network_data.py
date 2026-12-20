"""Independent specification tests for raw network dataset acquisition."""

import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock
import zipfile

from scripts import network_data


_REPO_ROOT = Path(__file__).resolve().parents[1]
_MANIFEST_PATH = _REPO_ROOT / "datasets" / "sources.sha256"

_GHENT_NAME = "ghent/logs_all.zip"
_IRELAND_NAME = "ireland/LTE_Dataset.zip"
_GHENT_URL = "https://users.ugent.be/~jvdrhoof/dataset-4g/logs/logs_all.zip"
_IRELAND_URL = "https://cs1dev.ucc.ie/misl/4G_Dataset/LTE_Dataset.zip"
_NORWAY_BASE = "https://skulddata.cs.umass.edu/traces/mmsys/2013/pathbandwidth/"
_SAMPLE_NORWAY = "norway/bus.ljansbakken-oslo/report.2010-09-29_1823CEST.log"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_manifest_lines() -> list[str]:
    """Build a synthetic valid 88-entry manifest (86 Norway + 2 fixed ZIPs)."""
    lines = [
        f"{'0' * 64}  {_GHENT_NAME}",
        f"{'1' * 64}  {_IRELAND_NAME}",
    ]
    for idx in range(86):
        digest = hashlib.sha256(f"norway-{idx}".encode("ascii")).hexdigest()
        tz = "CET" if idx % 2 == 0 else "CEST"
        name = f"norway/bus.route-a/report.2011-01-{(idx % 28) + 1:02d}_{idx:04d}{tz}.log"
        lines.append(f"{digest}  {name}")
    return lines


def _sidecar_path(target: Path) -> Path:
    return target.with_name(target.name + ".json")


def _write_valid_pair(
    root: Path,
    name: str,
    payload: bytes,
    *,
    retrieved_utc: str = "2026-12-20T08:00:00+00:00",
    url: str | None = None,
    sha256: str | None = None,
    size: int | None = None,
) -> tuple[Path, Path, str]:
    target = root / Path(*name.split("/"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    digest = _sha256(payload)
    meta = {
        "url": network_data.source_url(name) if url is None else url,
        "sha256": digest if sha256 is None else sha256,
        "size": len(payload) if size is None else size,
        "retrieved_utc": retrieved_utc,
    }
    meta_path = _sidecar_path(target)
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return target, meta_path, digest


class TestNetworkDataAcquisition(unittest.TestCase):
    def test_project_manifest_structure_and_source_urls(self) -> None:
        entries = network_data.read_manifest(_MANIFEST_PATH)
        self.assertIsInstance(entries, dict)
        self.assertEqual(len(entries), 88)

        names = list(entries.keys())
        self.assertEqual(len(set(names)), 88)

        norway_names = [n for n in names if n.startswith("norway/")]
        archive_names = [n for n in names if not n.startswith("norway/")]
        self.assertEqual(len(norway_names), 86)
        self.assertEqual(set(archive_names), {_GHENT_NAME, _IRELAND_NAME})

        routes = {n.split("/")[1] for n in norway_names}
        self.assertEqual(len(routes), 11)

        for name, digest in entries.items():
            self.assertEqual(len(digest), 64)
            self.assertEqual(digest, digest.lower())
            int(digest, 16)
            url = network_data.source_url(name)
            self.assertTrue(url.startswith("https://"))

        self.assertEqual(network_data.ARCHIVES[_GHENT_NAME], _GHENT_URL)
        self.assertEqual(network_data.ARCHIVES[_IRELAND_NAME], _IRELAND_URL)
        self.assertEqual(network_data.source_url(_GHENT_NAME), _GHENT_URL)
        self.assertEqual(network_data.source_url(_IRELAND_NAME), _IRELAND_URL)
        self.assertEqual(
            network_data.source_url(_SAMPLE_NORWAY),
            _NORWAY_BASE + "bus.ljansbakken-oslo/report.2010-09-29_1823CEST.log",
        )

    def test_source_url_accepts_valid_and_rejects_traversal_external_and_malformed(self) -> None:
        # Format-only date check: non-calendar date matching YYYY-MM-DD_HHMM(CET|CEST) is allowed.
        self.assertEqual(
            network_data.source_url("norway/ferry.a-b/report.2011-02-31_9999CET.log"),
            _NORWAY_BASE + "ferry.a-b/report.2011-02-31_9999CET.log",
        )
        self.assertEqual(
            network_data.source_url("norway/train.oslo-vestby/report.2010-09-29_1823CEST.log"),
            _NORWAY_BASE + "train.oslo-vestby/report.2010-09-29_1823CEST.log",
        )

        invalid_names = [
            "",
            " ",
            f" {_GHENT_NAME}",
            f"{_GHENT_NAME} ",
            f"{_GHENT_NAME}\n",
            f"/{_GHENT_NAME}",
            f"./{_GHENT_NAME}",
            f"../{_GHENT_NAME}",
            f"norway/../{_GHENT_NAME}",
            "norway/../report.2010-09-29_1823CET.log",
            "norway/bus.a-b/../../etc/passwd",
            "norway\\bus.a-b\\report.2010-09-29_1823CET.log",
            f"{_GHENT_NAME}?download=1",
            f"{_GHENT_NAME}#section",
            f"{_SAMPLE_NORWAY}?foo=bar",
            "https://skulddata.cs.umass.edu/traces/mmsys/2013/pathbandwidth/bus.a-b/report.2010-09-29_1823CET.log",
            "http://example.com/a.log",
            "ghent/other.zip",
            "ireland/other.zip",
            "norway/bus.a-b/report.2010-09-29_1823UTC.log",
            "norway/bus.a-b/report.2010-09-29_1823cet.log",
            "norway/bus.a-b/report.2010-09-29_1823CET.txt",
            "norway/bus.a-b/extra/report.2010-09-29_1823CET.log",
            "norway//report.2010-09-29_1823CET.log",
            "norway/bus.a-b/report.2010-9-29_1823CET.log",
            "norway/bus.a-b/report.2010-09-29_182CET.log",
            "norway/bus a-b/report.2010-09-29_1823CET.log",
            "unknown/file.log",
        ]
        for bad in invalid_names:
            with self.subTest(bad_name=bad):
                with self.assertRaises(ValueError):
                    network_data.source_url(bad)

    def test_read_manifest_validation_rejects_corrupt_formats_and_wrong_counts(self) -> None:
        base_lines = _make_manifest_lines()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Synthetic 88-line manifest parses cleanly.
            ok_path = root / "ok.sha256"
            ok_path.write_bytes(("\n".join(base_lines) + "\n").encode("ascii"))
            parsed = network_data.read_manifest(ok_path)
            self.assertEqual(len(parsed), 88)

            def _mutate(lines: list[str], idx: int, replacement: str) -> bytes:
                copy_lines = list(lines)
                copy_lines[idx] = replacement
                return ("\n".join(copy_lines) + "\n").encode("utf-8")

            invalid_manifests = [
                ("utf8_bom", b"\xef\xbb\xbf" + ("\n".join(base_lines) + "\n").encode("ascii")),
                ("non_ascii", _mutate(base_lines, 2, f"{'a' * 64}  norway/bus.osl\u00f8/report.2011-01-01_0000CET.log")),
                ("uppercase_hex", _mutate(base_lines, 0, f"{'A' * 64}  {_GHENT_NAME}")),
                ("short_hex_63", _mutate(base_lines, 0, f"{'0' * 63}  {_GHENT_NAME}")),
                ("long_hex_65", _mutate(base_lines, 0, f"{'0' * 65}  {_GHENT_NAME}")),
                ("non_hex_char", _mutate(base_lines, 0, f"{'g' * 64}  {_GHENT_NAME}")),
                ("single_space", _mutate(base_lines, 0, f"{'0' * 64} {_GHENT_NAME}")),
                ("three_spaces", _mutate(base_lines, 0, f"{'0' * 64}   {_GHENT_NAME}")),
                ("tab_separator", _mutate(base_lines, 0, f"{'0' * 64}\t{_GHENT_NAME}")),
                ("trailing_space", _mutate(base_lines, 0, f"{'0' * 64}  {_GHENT_NAME} ")),
                ("blank_line", ("\n".join(base_lines[:10] + [""] + base_lines[10:]) + "\n").encode("ascii")),
                ("comment_line", ("# comment\n" + "\n".join(base_lines) + "\n").encode("ascii")),
                ("only_87_lines", ("\n".join(base_lines[:-1]) + "\n").encode("ascii")),
                ("extra_89th_line", (
                    "\n".join(
                        base_lines
                        + [f"{'f' * 64}  norway/bus.route-a/report.2011-02-01_9999CET.log"]
                    )
                    + "\n"
                ).encode("ascii")),
                ("duplicate_name", _mutate(base_lines, 3, base_lines[2])),
                ("missing_ireland_zip_87_norway", _mutate(
                    base_lines,
                    1,
                    f"{'e' * 64}  norway/bus.route-a/report.2011-02-01_9998CET.log",
                )),
                ("traversal_path", _mutate(base_lines, 0, f"{'0' * 64}  ../{_GHENT_NAME}")),
                ("external_url", _mutate(base_lines, 0, f"{'0' * 64}  {_GHENT_URL}")),
            ]
            for label, payload in invalid_manifests:
                with self.subTest(case=label):
                    p = root / f"{label}.sha256"
                    p.write_bytes(payload)
                    with self.assertRaises(ValueError):
                        network_data.read_manifest(p)

    def test_acquire_offline_verify_valid_missing_and_corrupted_metadata(self) -> None:
        payload = b"synthetic-norway-log-bytes\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target, meta_path, digest = _write_valid_pair(root, _SAMPLE_NORWAY, payload)

            # Valid offline verify with Z and +00:00 UTC offsets must not call download.
            with mock.patch.object(network_data, "download", side_effect=AssertionError("no network")):
                size = network_data.acquire(root, _SAMPLE_NORWAY, digest, fetch=False)
                self.assertIs(type(size), int)
                self.assertEqual(size, len(payload))

                # Also accept trailing Z UTC offset.
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                meta["retrieved_utc"] = "2026-12-20T08:00:00Z"
                meta_path.write_text(json.dumps(meta), encoding="utf-8")
                self.assertEqual(
                    network_data.acquire(root, _SAMPLE_NORWAY, digest, fetch=False),
                    len(payload),
                )

            # Wrong expected digest -> ValueError.
            wrong_digest = ("0" if digest[0] != "0" else "1") + digest[1:]
            with self.assertRaises(ValueError):
                network_data.acquire(root, _SAMPLE_NORWAY, wrong_digest, fetch=False)

            # Invalid digest format -> ValueError.
            for bad_digest in ("", "abc", "A" * 64, "0" * 63, "0" * 65):
                with self.subTest(bad_digest=bad_digest):
                    with self.assertRaises(ValueError):
                        network_data.acquire(root, _SAMPLE_NORWAY, bad_digest, fetch=False)

            # Invalid name -> ValueError.
            with self.assertRaises(ValueError):
                network_data.acquire(root, f"../{_GHENT_NAME}", digest, fetch=False)

            # Corrupted data file -> ValueError.
            target.write_bytes(payload + b"tampered")
            with self.assertRaises(ValueError):
                network_data.acquire(root, _SAMPLE_NORWAY, digest, fetch=False)
            target.write_bytes(payload)

            # Corrupted metadata variants -> ValueError.
            bad_metas = [
                ("invalid_json", "{not-json"),
                ("json_list", "[]"),
                ("wrong_url", json.dumps({"url": _GHENT_URL, "sha256": digest, "size": len(payload), "retrieved_utc": "2026-12-20T08:00:00+00:00"})),
                ("wrong_sha256", json.dumps({"url": network_data.source_url(_SAMPLE_NORWAY), "sha256": wrong_digest, "size": len(payload), "retrieved_utc": "2026-12-20T08:00:00+00:00"})),
                ("wrong_size", json.dumps({"url": network_data.source_url(_SAMPLE_NORWAY), "sha256": digest, "size": len(payload) + 1, "retrieved_utc": "2026-12-20T08:00:00+00:00"})),
                ("bool_size", json.dumps({"url": network_data.source_url(_SAMPLE_NORWAY), "sha256": digest, "size": True, "retrieved_utc": "2026-12-20T08:00:00+00:00"})),
                ("naive_timestamp", json.dumps({"url": network_data.source_url(_SAMPLE_NORWAY), "sha256": digest, "size": len(payload), "retrieved_utc": "2026-12-20T08:00:00"})),
                ("non_utc_offset", json.dumps({"url": network_data.source_url(_SAMPLE_NORWAY), "sha256": digest, "size": len(payload), "retrieved_utc": "2026-12-20T15:00:00+07:00"})),
                ("bad_timestamp_str", json.dumps({"url": network_data.source_url(_SAMPLE_NORWAY), "sha256": digest, "size": len(payload), "retrieved_utc": "not-a-date"})),
                ("missing_field", json.dumps({"url": network_data.source_url(_SAMPLE_NORWAY), "sha256": digest, "size": len(payload)})),
            ]
            for label, raw_meta in bad_metas:
                with self.subTest(bad_meta=label):
                    meta_path.write_text(raw_meta, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        network_data.acquire(root, _SAMPLE_NORWAY, digest, fetch=False)

            # Missing metadata file -> FileNotFoundError.
            meta_path.unlink()
            with self.assertRaises(FileNotFoundError):
                network_data.acquire(root, _SAMPLE_NORWAY, digest, fetch=False)

            # Missing data file (with metadata present) -> FileNotFoundError.
            _write_valid_pair(root, _SAMPLE_NORWAY, payload)
            target.unlink()
            with self.assertRaises(FileNotFoundError):
                network_data.acquire(root, _SAMPLE_NORWAY, digest, fetch=False)

            # Both missing -> FileNotFoundError.
            meta_path.unlink()
            with self.assertRaises(FileNotFoundError):
                network_data.acquire(root, _SAMPLE_NORWAY, digest, fetch=False)

    def test_acquire_fetch_success_no_extract_and_rerun_does_not_overwrite(self) -> None:
        # Build a genuine in-memory ZIP to verify fetch keeps the archive unextracted.
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
            zf.writestr("inner_trace.log", "0 1 2 3 4 1000 1000\n")
        zip_payload = buf.getvalue()
        digest = _sha256(zip_payload)

        calls: list[tuple[str, Path]] = []

        def fake_download(url: str, target: Path) -> None:
            calls.append((url, target))
            target.write_bytes(zip_payload)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(network_data, "download", side_effect=fake_download):
                size = network_data.acquire(root, _GHENT_NAME, digest, fetch=True)

            self.assertEqual(size, len(zip_payload))
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], _GHENT_URL)

            dest = root / "ghent" / "logs_all.zip"
            meta_path = _sidecar_path(dest)
            # Only the ZIP and its .json sidecar exist (no leftover temp files, no extraction).
            files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
            self.assertEqual(files, ["ghent/logs_all.zip", "ghent/logs_all.zip.json"])
            self.assertEqual(dest.read_bytes(), zip_payload)

            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["url"], _GHENT_URL)
            self.assertEqual(meta["sha256"], digest)
            self.assertEqual(meta["size"], len(zip_payload))
            self.assertIsInstance(meta["retrieved_utc"], str)

            # Offline verify passes on the fetched pair.
            self.assertEqual(network_data.acquire(root, _GHENT_NAME, digest, fetch=False), len(zip_payload))

            # Second fetch=True must NOT call download or overwrite existing file/metadata.
            orig_meta_bytes = meta_path.read_bytes()
            orig_data_mtime = dest.stat().st_mtime_ns
            orig_meta_mtime = meta_path.stat().st_mtime_ns
            with mock.patch.object(network_data, "download", side_effect=AssertionError("must not re-download")):
                again = network_data.acquire(root, _GHENT_NAME, digest, fetch=True)
            self.assertEqual(again, len(zip_payload))
            self.assertEqual(meta_path.read_bytes(), orig_meta_bytes)
            self.assertEqual(dest.stat().st_mtime_ns, orig_data_mtime)
            self.assertEqual(meta_path.stat().st_mtime_ns, orig_meta_mtime)

    def test_acquire_fetch_cleans_temp_on_hash_mismatch_and_interrupted_download(self) -> None:
        expected_payload = b"expected-bytes"
        expected_digest = _sha256(expected_payload)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Case 1: Downloaded bytes fail SHA-256 -> ValueError, nothing published, temp cleaned.
            def wrong_bytes_download(url: str, target: Path) -> None:
                target.write_bytes(b"corrupted-bytes-from-mirror")

            with mock.patch.object(network_data, "download", side_effect=wrong_bytes_download):
                with self.assertRaises(ValueError):
                    network_data.acquire(root, _SAMPLE_NORWAY, expected_digest, fetch=True)

            leftovers = [p for p in root.rglob("*") if p.is_file()]
            self.assertEqual(leftovers, [])

            # Case 2: Download fails mid-transfer after writing partial temp file -> error propagates, temp cleaned.
            class DownloadInterrupted(RuntimeError):
                pass

            def failing_download(url: str, target: Path) -> None:
                target.write_bytes(b"partial-chunk")
                raise DownloadInterrupted("connection reset")

            with mock.patch.object(network_data, "download", side_effect=failing_download):
                with self.assertRaises(DownloadInterrupted):
                    network_data.acquire(root, _SAMPLE_NORWAY, expected_digest, fetch=True)

            leftovers = [p for p in root.rglob("*") if p.is_file()]
            self.assertEqual(leftovers, [])

    def test_acquire_fetch_refuses_partial_pair_and_corrupt_existing_without_overwrite(self) -> None:
        payload = b"original-data"
        digest = _sha256(payload)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target, meta_path, _ = _write_valid_pair(root, _SAMPLE_NORWAY, payload)

            # Case 1: Data file exists, metadata missing -> must NOT download or overwrite/delete data.
            meta_path.unlink()
            with mock.patch.object(network_data, "download", side_effect=AssertionError("must not download partial")):
                with self.assertRaises((FileNotFoundError, ValueError)):
                    network_data.acquire(root, _SAMPLE_NORWAY, digest, fetch=True)
            self.assertEqual(target.read_bytes(), payload)
            self.assertFalse(meta_path.exists())

            # Case 2: Metadata exists, data file missing -> must NOT download or overwrite/delete metadata.
            target, meta_path, _ = _write_valid_pair(root, _SAMPLE_NORWAY, payload)
            orig_meta = meta_path.read_bytes()
            target.unlink()
            with mock.patch.object(network_data, "download", side_effect=AssertionError("must not download partial")):
                with self.assertRaises((FileNotFoundError, ValueError)):
                    network_data.acquire(root, _SAMPLE_NORWAY, digest, fetch=True)
            self.assertEqual(meta_path.read_bytes(), orig_meta)
            self.assertFalse(target.exists())

            # Case 3: Both exist, data file corrupted -> ValueError, must NOT download or overwrite.
            target, meta_path, _ = _write_valid_pair(root, _SAMPLE_NORWAY, payload)
            corrupt = b"corrupted-local-copy"
            target.write_bytes(corrupt)
            orig_meta = meta_path.read_bytes()
            with mock.patch.object(network_data, "download", side_effect=AssertionError("must not overwrite corrupt")):
                with self.assertRaises(ValueError):
                    network_data.acquire(root, _SAMPLE_NORWAY, digest, fetch=True)
            self.assertEqual(target.read_bytes(), corrupt)
            self.assertEqual(meta_path.read_bytes(), orig_meta)

    def test_download_uses_https_only_curl_and_propagates_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out.bin"
            with mock.patch.object(network_data.subprocess, "run") as run_mock:
                network_data.download(_GHENT_URL, target)
            run_mock.assert_called_once()
            cmd = run_mock.call_args.args[0]
            self.assertEqual(cmd[0], "curl")
            self.assertIn("--proto", cmd)
            self.assertEqual(cmd[cmd.index("--proto") + 1], "=https")
            self.assertIn("--output", cmd)
            self.assertEqual(cmd[cmd.index("--output") + 1], str(target))
            self.assertEqual(cmd[-1], _GHENT_URL)
            self.assertTrue(run_mock.call_args.kwargs.get("check"))

            err = subprocess.CalledProcessError(22, cmd)
            with mock.patch.object(network_data.subprocess, "run", side_effect=err):
                with self.assertRaises(subprocess.CalledProcessError):
                    network_data.download(_GHENT_URL, target)


if __name__ == "__main__":
    unittest.main()
