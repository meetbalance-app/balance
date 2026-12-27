#!/usr/bin/env python3
"""Every file under backend/data/, every file git tracks and what git writes in .git/ belong to
whoever owns backend/.env — the service user.

WHAT WAS FOUND, 14 September 2026, on the development box. A 54-byte file owned by root in
`backend/data/env-backups/` — the copy `_keep_a_copy` makes before rewriting `.env`, and its
content was a test fixture (`SECRET_KEY=existing`): `test_system_endpoints.py` moves `ENV_FILE` to
tmp and did not move `ENV_BACKUP_DIR`, and the Stop hook runs the whole backend suite as the
session's user, root. Looking for its siblings turned up twenty root-owned PDFs in
`data/report_archives/` from the same runs and the E2E harness (neither isolated
`REPORT_ARCHIVE_DIR`), and then the one that mattered: `data/logs/balance.jsonl` owned by root,
written by a review backend started as root from the same tree — the LIVE service could no longer
open its own log. Each was invisible until someone looked: the ring's prune only warns on a file
it cannot delete, the archive rows live in the test database, and a logging handler that cannot
open its file says so on stderr and nowhere else.

THE RULE IS OWNERSHIP, NOT WRITERS. Naming the processes that may write here would miss the next
one, the way the ring's own comment missed the test suite. What every legitimate writer has in
common is the user it runs as: the service user, which is also the owner of `backend/.env`. A file
under `data/` with any other owner is a file the service may be unable to prune, rotate, or
overwrite — whoever put it there.

THE CHECKOUT TOO (#1953). The update runs as the service user (`git pull --ff-only`, and
`git reset --hard` when it rolls back), and a git command or a session run as root from the tree
leaves root's entries behind. Which of them stop that update was measured on 4 October 2026, one
entry at a time given to another user: git replaces `index`, `HEAD`, `config`, `packed-refs` and
the refs by renaming a lock file over them, so another owner's copy stops nothing; but it appends
to the reflogs, rewrites `FETCH_HEAD` in place and creates files in the directories under
`objects/`, `refs/` and `logs/`, and another owner there stops the update. So in `.git/` those are
held: the directory itself, every directory under those three, every file under `logs/`, and
`FETCH_HEAD`. The rest is left out: it stops no update, and a gate run as root puts root's files
there on every run — its own `git status` rewrites `index`, it writes `preflight.lock` and its
stamps — as a session harness leaves its marker files. The files git lists, with the directories
that hold them, are held too. Untracked files outside `data/` (a build's output, the virtualenv)
are not.

On a box with no service user (a contributor's laptop, CI, a container) everything is one user and
the rule holds trivially. Missing `data/` or missing `.env`: nothing to measure, pass, and say so.

Runs standalone (stdlib only): python3 scripts/check_data_dir_owner.py
"""

from __future__ import annotations

import os
import pwd
import subprocess
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / "backend" / ".env"
# `BALANCE_DATA_DIR` is the one resolver the backend uses for this directory (#1155, `config.data_dir()`);
# this check reads the same variable so a relocated data dir is measured where it actually is.
DATA = Path(os.environ.get("BALANCE_DATA_DIR") or ROOT / "backend" / "data")
SHOW = 20


def _name(uid: int) -> str:
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def _walk(top: Path) -> Iterator[Path]:
    for dirpath, dirnames, filenames in os.walk(top):
        for name in [*dirnames, *filenames]:
            yield Path(dirpath) / name


def _git_writes(git: Path) -> Iterator[Path]:
    """What in `.git/` the service user must own for its git to update the checkout (THE CHECKOUT TOO)."""
    yield from (git, git / "FETCH_HEAD")
    for top in ("objects", "refs", "logs"):
        yield git / top
        for dirpath, dirnames, filenames in os.walk(git / top):
            for name in [*dirnames, *(filenames if top == "logs" else ())]:
                yield Path(dirpath) / name


def _tracked(root: Path) -> set[Path] | None:
    """The files git tracks in `root` and the directories that hold them; None when git cannot say.

    Git's own refusal stands: root is not made to trust a tree another user owns (`safe.directory`),
    because that tree's config would then run as root."""
    try:
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True, timeout=120
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    paths: set[Path] = set()
    for name in filter(None, listed.decode("utf-8", "surrogateescape").split("\0")):
        paths.add(root / name)
        paths.update(root / parent for parent in Path(name).parents)
    return paths


def findings(env: Path, data: Path, root: Path) -> tuple[list[tuple[Path, int]], int, int, bool]:
    """(entries with another owner, entries measured, the owner uid, whether git listed the tracked
    files) — or -1 as the uid when nothing can be measured."""
    if not env.is_file() or not data.is_dir():
        return [], 0, -1, False
    owner = env.stat().st_uid
    tracked = _tracked(root)
    bad: list[tuple[Path, int]] = []
    measured = 0
    for path in sorted({*_walk(data), *_git_writes(root / ".git"), *(tracked or ())}):
        try:
            uid = path.lstat().st_uid
        except OSError:
            continue
        measured += 1
        if uid != owner:
            bad.append((path, uid))
    return bad, measured, owner, tracked is not None


def main() -> int:
    bad, measured, owner, listed = findings(ENV, DATA, ROOT)
    if owner == -1:
        print(f"[data-owner] nothing to measure — {ENV} or {DATA} is absent (a checkout without an install)")
        return 0
    where = "backend/data, .git and the tracked files" if listed else "backend/data and .git"
    if bad:
        print(
            f"[data-owner] FAIL — {len(bad)} of {measured} entries under {where} are not owned by "
            f"{_name(owner)}, the owner of backend/.env. The service may be unable to prune, rotate "
            f"or overwrite them, or to update the checkout:"
        )
        for path, uid in bad[:SHOW]:
            # A data dir outside the checkout (`BALANCE_DATA_DIR`) is named by its full path (#2111).
            shown = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
            print(f"  - {shown}  owner {_name(uid)}")
        if len(bad) > SHOW:
            print(f"  … and {len(bad) - SHOW} more")
        print(
            "Fix: `chown` them to the service user, and find the writer — a test session, a harness, "
            "a git command or a review process running as another user from this tree. "
            "`backend/tests/conftest.py` points every test session at a sandbox for exactly this reason."
        )
        return 1
    print(f"[data-owner] OK — {measured} entries under {where}, all owned by {_name(owner)}")
    print(
        "[data-owner] NOT measured: files the service cannot READ (mode, not owner), untracked "
        "files outside backend/data, and in .git the files git replaces by renaming over them "
        "(index, HEAD, config, refs) or that are not git's (the gate's lock and stamps) — "
        "backend/.env itself is the reference, not a subject."
        + ("" if listed else " Nor the tracked files: git could not list them.")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
