"""Compare the working tree and index with the S04 brief's Git snapshot."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
BRIEF = "docs/sessions/S04.md"
REPORTS = {"docs/reports/" + name + ".md" for name in ("CODEX", "OPENCODE", "ANTIGRAVITY")}
NEW_FILES = {"ml/environments/abr.py", "tests/test_abr.py"}
HANDOFF = {
    BRIEF, "docs/sessions/S04_PROMPTS.md", "scripts/check_s04.py",
    "scripts/check_s04_scope.py", "tests/fixtures/s04_abr.json",
}
START = "2d1087119bc30e419f7ba5ef0ac0d1a21f36fa48"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def paths(*args):
    return set(git(*args).decode("utf8").split("\0")) - {""}


def check(base, allowed_files):
    working = paths("diff", "--no-renames", "--name-only", "-z", base, "--")
    working |= paths("ls-files", "-z", "--others", "--exclude-standard")
    staged = paths("diff", "--cached", "--no-renames", "--name-only", "-z", base, "--")
    failures = []
    for name in sorted(working | staged):
        path = ROOT / name
        allowed = name in REPORTS | allowed_files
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
    print("S04 scope OK. Ignored files and authorship are not checked.")
    return 0


if __name__ == "__main__":
    base = git("log", "-1", "--format=%H", "--diff-filter=A", "--", BRIEF).decode().strip()
    allowed_files = NEW_FILES
    if not base:
        # The local handoff can be verified before the owner authorizes a commit.
        base = START
        allowed_files = NEW_FILES | HANDOFF
        print("Uncommitted S04 handoff: checking paths only for new files.")
    print("S04 baseline", base)
    raise SystemExit(check(base, allowed_files))
