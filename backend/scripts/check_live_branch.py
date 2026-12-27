"""
scripts/check_live_branch.py — the live service does not start from a development branch (#1362).

The backend unit migrates the database on every start (`scripts.init_db`), from whatever the tree
under the unit holds. A development session that switched that tree to a feature branch and then
restarted the service moved the LIVE ledger to the branch's schema — a migration nobody approved
for it, and one `main` may never carry.

This step runs before `init_db` in `balance.service` and reads the repository's own files itself —
no git binary, no `safe.directory`, nothing the sandbox could refuse — with ONE exception, the
ancestry question under `main_diverges_from_origin`, which fails open like everything else here:

- on the branch `main`, clean, at the commit `origin/main` names: start;
- on any other named branch: refuse, and name the branch and the way back;
- a DETACHED HEAD (a release tag, a checkout of one commit): refuse (#1362, the owner's decision
  of 27 September 2026) — a migration still runs on whatever schema that commit holds, and nothing
  here can tell the operator "and switch back to WHAT";
- on `main`, but the WORKING TREE HOLDS UNCOMMITTED CHANGES: refuse — a stray edit (a half-applied
  patch, a migration written but not committed) is not the schema `main`'s own commit promises,
  and would migrate the live ledger to a state no commit records;
- on `main`, but holding a commit `origin/main` does not (not an ancestor of it): refuse — the live
  ledger would migrate to a schema that never went through review. A `main` merely BEHIND
  `origin/main` (fetched, not yet pulled) is an older reviewed commit and starts;
- no `.git`, or any of the checks above finding something it cannot read (no `origin` remote
  configured, an index format it does not recognise, …): start. A brake that cannot see the tree
  must not take the app down; each check exists for the one case it CAN name, and says on stderr
  which check it could not run (#1984), so a start it did not judge never reads as one it passed.

Only the unit runs it. `init_db` stays unbraked, so a development clone migrates its own database
on any branch, dirty or not.

Usage:
    python -m scripts.check_live_branch
"""
from __future__ import annotations

import hashlib
import os
import pwd
import stat
import struct
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
_BRANCH_REF = "ref: refs/heads/"
_SHA_CHARS = set("0123456789abcdef")


def _git_dir(repo: Path) -> Path | None:
    """The repository's git directory — `repo/.git`, or a worktree's own dir if `.git` is a file."""
    git_dir = repo / ".git"
    try:
        if git_dir.is_file():
            line = git_dir.read_text(encoding="utf-8").strip()
            if not line.startswith("gitdir:"):
                return None
            git_dir = Path(line.split(":", 1)[1].strip())
            if not git_dir.is_absolute():
                git_dir = repo / git_dir
        if not git_dir.is_dir():
            return None
    except OSError:
        return None
    return git_dir


def _read_head(git_dir: Path) -> str | None:
    try:
        return (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return None


def head_branch(repo: Path) -> str | None:
    """The branch HEAD names, or None for a detached HEAD or a tree it cannot read."""
    git_dir = _git_dir(repo)
    if git_dir is None:
        return None
    head = _read_head(git_dir)
    if head is None:
        return None
    return head[len(_BRANCH_REF):] if head.startswith(_BRANCH_REF) else None


def head_is_detached(repo: Path) -> bool:
    """True when HEAD names a raw commit, not a branch — a checked-out tag or a bare commit.

    A short-circuit on shape only: 40 lowercase hex characters, HEAD's own format for a detached
    checkout. Anything else (a branch ref, an empty or unreadable file) is not this case."""
    git_dir = _git_dir(repo)
    if git_dir is None:
        return False
    head = _read_head(git_dir)
    if head is None or head.startswith(_BRANCH_REF):
        return False
    return len(head) == 40 and set(head) <= _SHA_CHARS


def _resolve_ref(git_dir: Path, ref: str) -> str | None:
    """A ref's commit sha — from the loose file under `refs/`, falling back to `packed-refs`."""
    try:
        loose = (git_dir / ref).read_text(encoding="utf-8").strip()
        if loose:
            return loose
    except OSError:
        pass
    try:
        packed = (git_dir / "packed-refs").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in packed.splitlines():
        if not line or line[0] in "#^":
            continue
        sha, _, name = line.partition(" ")
        if name == ref:
            return sha
    return None


def main_diverges_from_origin(repo: Path) -> bool | None:
    """True when local `main` holds a commit `origin/main` does not — it is not an ancestor of it.

    BEHIND IS NOT DIVERGED. Every `git fetch` in the live tree moves `origin/main` ahead of a `main`
    that has not been pulled yet, and that `main` is an older, reviewed commit; refusing it would
    keep the service down after the next crash for nothing. What #1362 guards against is a local
    commit that never went through review, i.e. `main` not being an ancestor of `origin/main`.

    THE ONE GIT CALL IN THIS SCRIPT. Ancestry needs the commit graph, and reading pack files by hand
    is not worth it for a brake. It runs with `safe.directory` set for this tree only and a short
    timeout, and any failure — no git binary, a refusal, a timeout, an unknown object — is None:
    not this check's to judge, and the service starts, as for every other unreadable case here.
    Equal refs never reach it."""
    git_dir = _git_dir(repo)
    if git_dir is None:
        return None
    local = _resolve_ref(git_dir, "refs/heads/main")
    remote = _resolve_ref(git_dir, "refs/remotes/origin/main")
    if local is None or remote is None:
        return None
    if local == remote:
        return False
    try:
        proc = subprocess.run(  # noqa: S603 — list-form, no shell; both shas come from the refs
            ["git", "-c", f"safe.directory={repo}", "-C", str(repo),  # noqa: S607 — git from PATH
             "merge-base", "--is-ancestor", local, remote],
            capture_output=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode == 0:
        return False
    if proc.returncode == 1:
        return True
    return None


# The index entry fields this check reads, struct format matching git's on-disk order (big-endian):
# ctime sec/ns, mtime sec/ns, dev, ino, mode, uid, gid, size, sha1(20), flags(2).
_ENTRY_FIXED = struct.Struct(">10I20sH")


def _blob_sha1(path: Path, st: os.stat_result) -> bytes:
    """The git blob id of what is on disk now: a symlink's target text, else the file's bytes."""
    data = os.readlink(path).encode() if stat.S_ISLNK(st.st_mode) else path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).digest()


def _index_is_dirty(git_dir: Path) -> bool | None:
    """Pure-Python read of a v2/v3 git index: does any tracked file differ from what the index
    recorded? Git's own order: a matching (size, mtime) is trusted, a different size is a change,
    and a different mtime alone is settled by re-hashing the bytes against the index's blob id —
    so a build that rewrites a tracked file with the same content, or a touch, is not a change.

    Untracked files are invisible to the index and so to this check, matching what "on main,
    nothing runs from readable files" is asking: an untracked scratch file next to a clean commit
    is not a schema a migration reads from.

    None (cannot determine — the index is missing, a version this reader does not parse, or a
    stat that fails) is the fail-open case, same as everywhere else in this script.
    """
    try:
        data = (git_dir / "index").read_bytes()
    except OSError:
        return None
    if len(data) < 12 or data[:4] != b"DIRC":
        return None
    version, count = struct.unpack(">II", data[4:12])
    if version not in (2, 3):
        return None  # v4 path-compresses names; not worth the extra parser for a fail-open check.
    offset = 12
    try:
        for _ in range(count):
            entry_start = offset
            if offset + _ENTRY_FIXED.size > len(data):
                return None
            (
                _ctime_s, _ctime_ns, mtime_s, _mtime_ns, _dev, _ino, mode, _uid, _gid, size,
                sha1, flags,
            ) = _ENTRY_FIXED.unpack_from(data, offset)
            offset += _ENTRY_FIXED.size
            if flags & 0x4000:  # extended flag (v3): one more 16-bit field, unused here.
                offset += 2
            name_len = flags & 0x0FFF
            if name_len == 0x0FFF:
                nul = data.index(b"\x00", offset)
                name = data[offset:nul].decode("utf-8", errors="surrogateescape")
                name_bytes = nul - offset
            else:
                name = data[offset:offset + name_len].decode("utf-8", errors="surrogateescape")
                name_bytes = name_len
            # NUL-padded to a multiple of 8 bytes counted from the ENTRY's start, with at least
            # one NUL always present — so an entry that already lands on a multiple takes a full
            # 8 bytes of padding, not zero (git's read-cache.c ce_size, reimplemented here).
            raw_len = (offset + name_bytes) - entry_start
            offset = entry_start + ((raw_len // 8) + 1) * 8
            if flags & 0x8000 or (mode & 0o170000) == 0o160000:
                continue  # assume-valid, or a submodule's gitlink: git does not stat these either
            path = git_dir.parent / name
            try:
                # lstat, NOT stat: a symlink's own index entry records the LINK's size (its
                # target text's length) and mtime, not the target it points at. `stat` follows
                # the link and compares against the wrong file entirely — measured on this
                # repo's own `landing/public/install.sh` (a 16-byte symlink, dereferenced to a
                # 40 KB script), which made a clean checkout read as dirty on every boot.
                st = path.lstat()
            except OSError:
                return True  # Indexed but missing on disk is itself a dirty tree (a deletion).
            if int(st.st_size) != size:
                return True
            if int(st.st_mtime) != mtime_s and _blob_sha1(path, st) != sha1:
                # A different mtime alone is not a change: a build that rewrites a tracked file
                # with the same bytes, or a plain touch, moves it. Git re-hashes before it calls
                # the file modified, and so does this, or every such restart would refuse.
                return True
    except (struct.error, IndexError, ValueError, UnicodeDecodeError):
        return None
    return False


def is_dirty(repo: Path) -> bool | None:
    git_dir = _git_dir(repo)
    if git_dir is None:
        return None
    return _index_is_dirty(git_dir)


def _owners_git(repo: Path) -> str:
    """The git a hint names: the service user's on its own tree, which root's git refuses as of
    dubious ownership (#2238), as install.sh's hints say; the plain one on anyone else's."""
    try:
        owner = pwd.getpwuid(repo.stat().st_uid).pw_name
    except (OSError, KeyError):
        return "git"
    return "sudo setsid -w runuser -u balance -- git" if owner == "balance" else "git"


def main(repo: Path = REPO_ROOT) -> int:
    if head_is_detached(repo):
        print(
            f"[check_live_branch] {repo} has a detached HEAD, not the branch main. Starting would "
            f"migrate the live database to whatever that commit holds. Put the tree back on main "
            f"({_owners_git(repo)} -C {repo} switch main) and start it again; develop in a clone of "
            "its own.",
            file=sys.stderr,
        )
        return 1
    branch = head_branch(repo)
    if branch is None:
        _not_checked(repo, "cannot read which branch HEAD names (no .git, or a HEAD it does not "
                     "read). Starting without the branch check")
        return 0
    if branch != "main":
        print(
            f"[check_live_branch] {repo} is on the branch '{branch}', not main. Starting would migrate "
            "the live database to that branch's schema, so the service does not start. Put the tree "
            f"back on main ({_owners_git(repo)} -C {repo} switch main) and start it again; develop in "
            "a clone of its own.",
            file=sys.stderr,
        )
        return 1
    dirty = is_dirty(repo)
    if dirty:
        print(
            f"[check_live_branch] {repo} is on main but its working tree holds uncommitted changes. "
            "Starting would migrate the live database to a state no commit records. Commit or "
            f"discard the changes ({_owners_git(repo)} -C {repo} status) and start it again; develop "
            "in a clone of its own.",
            file=sys.stderr,
        )
        return 1
    if dirty is None:
        _not_checked(repo, "cannot read the index (missing, or a version it does not parse). "
                     "Starting without the check for uncommitted changes")
    diverges = main_diverges_from_origin(repo)
    if diverges:
        print(
            f"[check_live_branch] {repo}'s main holds commits origin/main does not. Starting would "
            "migrate the live database to a schema that never went through review. See them with "
            f"{_owners_git(repo)} -C {repo} log origin/main..main, move them to a branch of their "
            "own, and start it again on main as origin/main has it.",
            file=sys.stderr,
        )
        return 1
    if diverges is None:
        _not_checked(repo, "cannot tell whether main holds commits origin/main does not (no origin "
                     "remote, no git, or a commit it does not know). Starting without that check")
    return 0


def _not_checked(repo: Path, why: str) -> None:
    print(f"[check_live_branch] {repo}: {why}.", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
