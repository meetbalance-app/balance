#!/usr/bin/env python3
"""scripts/tag_deployed_main.py — a fixed anchor point for a rolled-out `main` (#1320).

A contraction migration (dropping a table, a column) cannot safely land "one release after X":
without a release cadence to count, an install can jump from before X straight past the
contraction in one `git pull`, skipping the version that still needed the old shape. Tagging every
DEPLOYED `main` gives such a migration something concrete to check instead: "has this install
passed the tag for the release that carried X" (a `git merge-base --is-ancestor` question).

This is the tag MECHANISM ONLY — the owner's decision on #1320 (27 September 2026): build it as
its own small piece, separate from any one contraction migration. The `rule_suggestion_dismissals`
drop #1320 itself started from anchors on the database's own revision instead (`upgrade_floor`,
read by backend/alembic/env.py), which every route leaves, the installer and a hand-run `alembic`
included; these tags stay the box's record of what it ran.

WHAT IT DOES: tags the CURRENT commit `deploy-<UTC timestamp>-<short sha>` (lightweight, not
annotated — nothing here needs a message or a signature, only a name `git merge-base
--is-ancestor` can resolve). Idempotent: a tag with that prefix already ON this exact commit means
nothing to do. Never pushes on its own — `--push` does, through the ordinary `git push`, which
still goes through this repo's push gate like any other push.

WHERE IT RUNS FROM: on the deploy target. `apply_update.sh` calls it after every healthy update
(the owner's yes of 28 September 2026), through the venv's python and without `--push`: the
service user cannot push, so the tag is a record on the box. Called by hand, it tags whatever
`main` is currently checked out to, which is exactly what `apply_update.sh` calls it against.

Usage:
    python3 scripts/tag_deployed_main.py            # tag HEAD
    python3 scripts/tag_deployed_main.py --push      # tag HEAD and push the tag
"""
from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PREFIX = "deploy-"


def _git(*args: str, root: Path = REPO_ROOT) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=True
    ).stdout.strip()


def _tags_at(sha: str, *, root: Path) -> list[str]:
    return [
        line for line in _git("tag", "--points-at", sha, root=root).splitlines() if line
    ]


def tag_deployed_main(*, push: bool, root: Path = REPO_ROOT) -> str | None:
    """Tag HEAD `deploy-<timestamp>-<shortsha>`; return the tag name, or None if one already
    names this exact commit (a redeploy of the same `main`, nothing new to anchor)."""
    sha = _git("rev-parse", "HEAD", root=root)
    short = _git("rev-parse", "--short", "HEAD", root=root)
    existing = [t for t in _tags_at(sha, root=root) if t.startswith(PREFIX)]
    if existing:
        print(f"[tag_deployed_main] {sha} already carries {existing[0]} — nothing to do.")
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%SZ")
    tag = f"{PREFIX}{stamp}-{short}"
    # `tag.gpgsign=true` turns a plain `git tag` into a signed tag that wants a message: with none
    # it opens an editor, and with no editor it exits 128 (#2661). This tag stays lightweight.
    _git("tag", "--no-sign", tag, sha, root=root)
    print(f"[tag_deployed_main] tagged {sha} as {tag}.")
    if push:
        _git("push", "origin", tag, root=root)
        print(f"[tag_deployed_main] pushed {tag}.")
    return tag


def main(argv: list[str]) -> int:
    tag_deployed_main(push="--push" in argv)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
