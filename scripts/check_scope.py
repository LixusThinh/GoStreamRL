"""Compare S01 against the handoff manifest, including non-ignored untracked files."""

import hashlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "docs/sessions/S01_BASELINE.sha256"
ALLOWED = {
    "ml/environments/trace_clock.py",
    "tests/test_trace_clock.py",
    "docs/reports/OPENCODE.md",
    "docs/reports/ANTIGRAVITY.md",
    "docs/reports/CODEX.md",
}


def snapshot():
    raw = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
    )
    result = {}
    for name in raw.decode("utf-8").split("\0"):
        if not name or name == MANIFEST:
            continue
        path = ROOT / name
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            raise ValueError(f"Unexpected linked path: {name}")
        if path.is_file():
            result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def main():
    expected = {}
    for line in (ROOT / MANIFEST).read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        expected[name] = digest
    actual = snapshot()
    issues = []
    for name in sorted(expected.keys() | actual.keys()):
        if expected.get(name) == actual.get(name):
            continue
        if name in ALLOWED and name in actual:
            print("IN SCOPE", name)
        else:
            issues.append(name)
            print("REVIEW", name)
    if issues:
        raise SystemExit(1)
    print("No changes outside S01 scope among compared files.")


if __name__ == "__main__":
    main()
