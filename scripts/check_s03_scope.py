"""Compare the working tree and index with the S03 brief's Git snapshot."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
BRIEF = "docs/sessions/S03.md"
REPORTS = {"docs/reports/" + name + ".md" for name in ("CODEX", "OPENCODE", "ANTIGRAVITY")}
NEW_FILES = {"ml/evaluation/qoe.py", "ml/training/reward.py", "tests/test_qoe.py", "tests/test_reward.py"}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def paths(*args):
    return set(git(*args).decode("utf8").split("\0")) - {""}


def check(base):
    working = paths("diff", "--no-renames", "--name-only", "-z", base, "--")
    working |= paths("ls-files", "-z", "--others", "--exclude-standard")
    staged = paths("diff", "--cached", "--no-renames", "--name-only", "-z", base, "--")
    failures = []
    for name in sorted(working | staged):
        path = ROOT / name
        allowed = name in REPORTS | NEW_FILES
        if not allowed or path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(ROOT):
            failures.append(name)
            continue
        if name in REPORTS:
            original = git("show", f"{base}:{name}")
            content = path.read_bytes().replace(b"\r\n", b"\n")
            if not content.startswith(original):
                failures.append(name)
                continue
            if name in staged:
                indexed = subprocess.run(["git", "show", ":" + name], cwd=ROOT,
                                         capture_output=True, check=False)
                if indexed.returncode or not indexed.stdout.startswith(original):
                    failures.append(name)
                    continue
        print("IN SCOPE", name)
    if failures:
        for name in failures:
            print("REVIEW", name)
        return 1
    print("S03 scope OK. Ignored files and authorship are not checked.")
    return 0


if __name__ == "__main__":
    base = git("log", "-1", "--format=%H", "--diff-filter=A", "--", BRIEF).decode().strip()
    if not base:
        raise SystemExit("Missing S03 handoff commit")
    print("S03 baseline", base)
    raise SystemExit(check(base))
