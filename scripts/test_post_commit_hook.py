#!/usr/bin/env python3
"""A commit that lands on main and stays on this machine says so; anything else stays quiet.

WHAT THIS PINS (#592). `main` accepts no direct push — required checks, an empty bypass list —
so work has to reach the repository through a branch and a pull request. An apply script ends with
`git commit`, and nothing said that. Measured three times in one day (2026-08-30): two scripts left
local main two commits ahead and it surfaced only when something else needed pushing; a third
reached the remote solely as a side effect of a later branch being based on it, where the
rebase-merge rewrote it and left a stale duplicate to clean up.

THE OTHER HALF IS THE NOISE, and it is why the branch case is here. A notice that fires on every
commit is one that gets ignored, and ordinary work in this repository happens on branches — only
apply scripts commit straight onto main. If this ever warns on a branch, the notice is worthless.

Driven in a throwaway repository with its own bare origin, so nothing here depends on what
/opt/balance happens to be holding, and no commit is made in the real tree to test it.

    python3 scripts/test_post_commit_hook.py
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "scripts" / "hooks" / "post-commit"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60
    )


def _seed(tmp: Path) -> Path:
    """A work tree on `main`, one commit deep, whose origin already has that commit."""
    origin = tmp / "origin.git"
    work = tmp / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True, timeout=60)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True, timeout=60)
    _git(work, "config", "user.email", "test@example.invalid")
    _git(work, "config", "user.name", "Test")
    _git(work, "remote", "add", "origin", str(origin))

    (work / "a.txt").write_text("one\n", encoding="utf-8")
    _git(work, "add", "a.txt")
    _git(work, "commit", "-qm", "first")
    _git(work, "push", "-q", "origin", "main")

    installed = work / ".git" / "hooks" / "post-commit"
    installed.write_text(HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    installed.chmod(0o755)
    return work


def _commit(work: Path, name: str, message: str) -> subprocess.CompletedProcess[str]:
    (work / name).write_text(name, encoding="utf-8")
    _git(work, "add", name)
    return _git(work, "commit", "-m", message)


def _ahead_count(output: str) -> int | None:
    match = re.search(r"main is (\d+) commit", output)
    return int(match.group(1)) if match else None


def main() -> int:
    failures: list[str] = []

    if not HOOK.exists():
        print(f"FAIL — {HOOK} is missing", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory() as raw:
        work = _seed(Path(raw))

        first = _commit(work, "b.txt", "on main, unpushed")
        combined = first.stdout + first.stderr
        if _ahead_count(combined) != 1:
            failures.append("a commit on main that origin does not have said nothing")
        if "branch and a pull request" not in combined:
            failures.append("the notice does not name the route the work has to take")
        if first.returncode != 0:
            failures.append("the hook made an ordinary commit look like a failure")

        second = _commit(work, "c.txt", "second")
        if _ahead_count(second.stdout + second.stderr) != 2:
            failures.append("the count does not follow how far ahead main actually is")

        _git(work, "switch", "-qc", "feature/x")
        branch = _commit(work, "d.txt", "on a branch")
        if _ahead_count(branch.stdout + branch.stderr) is not None:
            failures.append("it warned on a branch, which is the correct route and must stay quiet")

    for line in failures:
        print(f"FAIL — {line}", file=sys.stderr)
    if failures:
        return 1
    print(
        "OK — a commit on main that has not left the machine says so and names the route, "
        "the count follows, a branch stays quiet, and the commit never looks failed."
    )
    return 0


def test_post_commit_hook() -> None:
    """pytest entry point."""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
