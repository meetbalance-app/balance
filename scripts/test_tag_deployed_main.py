#!/usr/bin/env python3
"""#1320 — tag_deployed_main.py tags a deployed commit once, and only pushes when asked.

Driven in a throwaway repository with its own bare origin, so nothing here depends on what
/opt/balance happens to be holding, and with the machine's git config shut out, so nothing depends
on that either (#2661). The one setting that broke it, `tag.gpgsign=true`, is set on purpose.

    python3 scripts/test_tag_deployed_main.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tag_deployed_main import PREFIX, _tags_at, tag_deployed_main


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60, check=True
    )


def _seed(tmp: Path) -> tuple[Path, Path]:
    origin = tmp / "origin.git"
    work = tmp / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True, timeout=60)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True, timeout=60)
    _git(work, "config", "user.email", "test@example.invalid")
    _git(work, "config", "user.name", "Test")
    _git(work, "config", "tag.gpgsign", "true")
    _git(work, "remote", "add", "origin", str(origin))
    (work / "a.txt").write_text("one\n", encoding="utf-8")
    _git(work, "add", "a.txt")
    _git(work, "commit", "-qm", "first")
    _git(work, "push", "-q", "-u", "origin", "main")
    return origin, work


def _checks() -> list[str]:
    failures: list[str] = []

    with tempfile.TemporaryDirectory() as raw:
        origin, work = _seed(Path(raw))
        sha = _git(work, "rev-parse", "HEAD").stdout.strip()

        first_tag = tag_deployed_main(push=False, root=work)
        if first_tag is None or not first_tag.startswith(PREFIX):
            failures.append(f"the first call on a fresh commit should tag it, got {first_tag!r}")
        if first_tag and first_tag not in _tags_at(sha, root=work):
            failures.append("the created tag does not point at HEAD")
        if first_tag and _git(work, "cat-file", "-t", first_tag).stdout.strip() != "commit":
            failures.append("under tag.gpgsign=true the tag must stay lightweight, not signed")

        second_tag = tag_deployed_main(push=False, root=work)
        if second_tag is not None:
            failures.append("a second call on the SAME commit should be a no-op, not a new tag")
        if len(_tags_at(sha, root=work)) != 1:
            failures.append("a redeploy of the same commit must not pile up a second tag")

        (work / "b.txt").write_text("two\n", encoding="utf-8")
        _git(work, "add", "b.txt")
        _git(work, "commit", "-qm", "second")
        third_tag = tag_deployed_main(push=False, root=work)
        if third_tag is None:
            failures.append("a NEW commit should get its own tag")

        pushed_before = subprocess.run(
            ["git", "-C", str(origin), "tag", "-l"], capture_output=True, text=True, check=True
        ).stdout.split()
        if pushed_before:
            failures.append("push=False must never reach origin")

        pushed = tag_deployed_main(push=True, root=work)
        # Nothing new to tag (already tagged above) — push=True with nothing new is a no-op too.
        if pushed is not None:
            failures.append("push=True on an already-tagged commit should still be a no-op")

    return failures


def main() -> int:
    # No global or system config reaches a git call here, the script's own included, and an editor
    # a signed tag would open fails instead of waiting on the terminal.
    isolated = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_EDITOR": "false"}
    with mock.patch.dict(os.environ, isolated):
        failures = _checks()

    for line in failures:
        print(f"FAIL — {line}", file=sys.stderr)
    if failures:
        return 1
    print(
        "OK — a fresh commit is tagged once, a redeploy of the same commit adds no tag, a new "
        "commit gets its own, and nothing reaches origin without --push."
    )
    return 0


def test_tag_deployed_main() -> None:
    """pytest entry point."""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
