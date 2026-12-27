"""The sidecar copies beside `.env` are a ring, not a heap (#1115).

Three writers leave a full copy of `.env` beside the file — `heal_env_defaults.py`
(`.env.bak-<stamp>`), `rotate_secret.py` (`.env.bak.<stamp>` and the `.env.newkey.<stamp>` stash)
and `install.sh` (`.env.bak.<stamp>`) — and nothing removed one. Each copy carries `SECRET_KEY`,
`API_TOKEN`, the VAPID private key and the Enable Banking app-id in clear text, so a box that has
been healed, rotated and updated a few times holds the key in a dozen files. After a SUCCESSFUL
run the newest `KEEP` per family stay; a failed run prunes nothing, because the copy it just made
is exactly what recovery needs.

`install.sh` prunes its own family in bash with the same rule; this module is the Python half.

SINCE 19 SEPTEMBER 2026 THE COPIES HAVE ONE HOME: `backend/.env-backups/`, beside the file and
outside `data/` (`ring_dir`), so a copy of the data is not a copy of the keys — the app's own ring
(`system.py`) lives there too. Copies made beside `.env` before the move are still pruned by the
same rule, one family across both places.

THE APP'S OWN COPIES FROM BEFORE THAT DATE lie in `data/env-backups/`, so a copy of the data still
carried them. `move_legacy_ring` moves them into the ring (#2046) — only into a ring that already
exists, because `install.sh` makes it together with the unit that may write it.
"""

from __future__ import annotations

import errno
import os
import shutil
import stat
from dataclasses import dataclass, field
from pathlib import Path

#: One per family: the stamp in the name sorts, so the name does.
SIDECAR_FAMILIES = (".env.bak-*", ".env.bak.*", ".env.newkey.*")
KEEP = 2
#: The app's own ring, `.env.<stamp>` (`ENV_BACKUP_KEEP` in `system.py`). Mirrored, not imported:
#: this module is stdlib-only; `test_env_legacy_ring_move.py` holds the two together.
APP_RING_KEEP = 10
#: Where the app kept its copies before #1115, beside `.env` (`_ENV_BACKUP_FALLBACK_DIR` in
#: `system.py`, which a box on an older unit still writes).
LEGACY_RING_DIR = Path("data") / "env-backups"


def _refusal(env_file: Path, ring: Path) -> str | None:
    """Why no copy of `.env` may be written into, moved into or pruned from `ring`; None when it may.

    ROOT RUNS THE WRITERS (#2093): `install.sh`, and `apply_update.sh` on an install not yet hardened,
    in a tree whose `backend/` the service user may write. A link at `.env-backups` had root copy every
    key into, and prune in, a folder that user chose; a link inside it had root write through it. So
    `.env`'s folder and the ring are folders, not links, that no group and no other user may write
    (the group bits also show an ACL's mask), and the ring belongs to the owner of `.env`'s folder or
    to this process's user and holds no link. Checked, not locked: only those two can change either
    after the check. A ring not there yet is no reason; `ring_dir` makes it. Nor is `.env` a link
    (#2162): the writers copied the file it named into the ring, and the heal wrote through it.
    """
    parent = env_file.parent
    try:
        if parent.is_symlink():
            return f"{parent} is a symbolic link"
        folder = parent.stat()
        if folder.st_mode & 0o022:
            return f"{parent} can be written by other users than its owner (chmod go-w)"
        if env_file.is_symlink():
            return f"{env_file} is a symbolic link"
        info = ring.lstat()
        if stat.S_ISLNK(info.st_mode):
            return f"{ring} is a symbolic link"
        if not stat.S_ISDIR(info.st_mode):
            return f"{ring} is not a directory"
        if info.st_uid not in {os.geteuid(), folder.st_uid}:
            return f"{ring} belongs to another user"
        if info.st_mode & 0o022:
            return f"{ring} can be written by other users than its owner (chmod go-w)"
        with os.scandir(ring) as entries:
            if any(entry.is_symlink() for entry in entries):
                return f"{ring} holds a symbolic link"
    except FileNotFoundError:
        return None
    except OSError as exc:
        return f"{ring} could not be read ({_why(exc)})"
    return None


def ring_dir(env_file: Path) -> Path:
    """Where every copy of `.env` lives since #1115: `backend/.env-backups/`, beside the file and
    outside `data/`, so a copy of the data is not a copy of the keys. Created on demand at 0700, as
    the hardening leaves it, so no umask makes a ring the next run refuses; refused, before anything
    is written, where `_refusal` names a reason."""
    ring = env_file.parent / ".env-backups"
    if (why := _refusal(env_file, ring)) is not None:
        raise SystemExit(
            f"Refusing to write a copy of .env: {why}. Nothing was written. Only the install's owner "
            "should be able to put that there: remove it (or give the folder back) and run again."
        )
    ring.mkdir(mode=0o700, parents=True, exist_ok=True)
    return ring


def prune_env_sidecars(env_file: Path, keep: int = KEEP) -> list[Path]:
    """Remove every sidecar beyond the newest `keep` per family — in the ring, and beside `env_file`
    where the copies of before #1115 still lie; returns what left. Refused, before anything is
    removed, where `_refusal` names a reason."""
    removed: list[Path] = []
    if (why := _refusal(env_file, env_file.parent / ".env-backups")) is not None:
        raise SystemExit(f"Refusing to prune copies of .env: {why}. Nothing was removed.")
    folders = [f for f in (env_file.parent / ".env-backups", env_file.parent) if f.is_dir()]
    for pattern in SIDECAR_FAMILIES:
        # ONE FAMILY ACROSS BOTH PLACES: during the move the older copies lie beside `.env` and the
        # newer ones in the ring, and the rule is "the newest `keep` of the family", not per folder.
        found = sorted(
            (p for folder in folders for p in folder.glob(pattern) if p.is_file()),
            key=lambda p: p.name,
        )
        for old in found[: max(0, len(found) - keep)]:
            old.unlink()
            removed.append(old)
    return removed


@dataclass
class LegacyMove:
    """What `move_legacy_ring` did, or would do: file NAMES, never a line of their content."""

    moved: list[str] = field(default_factory=list)
    #: The ring already holds a copy of that name; the one in `data/` stays.
    kept: list[str] = field(default_factory=list)
    #: There is no ring yet, so nothing moved.
    left_in_place: list[str] = field(default_factory=list)
    pruned: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    removed_dir: bool = False


def _is_regular(path: Path) -> bool:
    return stat.S_ISREG(path.lstat().st_mode)


def _why(exc: OSError) -> str:
    return exc.strerror or type(exc).__name__


def _legacy_refusal(env_file: Path) -> str | None:
    """Why the copies under `data/env-backups/` stay where they are; None when they may move or there
    are none. `data/` is the service's own folder: a link at it or in it had root carry the `.env.*`
    of any folder into the ring (#2093, #2162). Both must be folders of the owner of `.env`'s folder
    or of this process's user."""
    folder = env_file.parent
    try:
        owners = {os.geteuid(), folder.stat().st_uid}
        for part in LEGACY_RING_DIR.parts:
            folder = folder / part
            info = folder.lstat()
            if stat.S_ISLNK(info.st_mode):
                return f"{folder.relative_to(env_file.parent)}/ is a symbolic link"
            if info.st_uid not in owners:
                return f"{folder.relative_to(env_file.parent)}/ belongs to another user"
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        return f"it could not be read ({_why(exc)})"
    return None


def _move_copy(path: Path, target: Path) -> None:
    """Move one copy by its content, never through a link (#2162): by the time it moves, a listed copy
    in the service's `data/` may be a link to any file. A rename carried that link into the ring and
    the chmod after it changed the file it named; across file systems `shutil.move` copied that file.
    Read without following a link, written to a new 0600 file, then removed from `data/`."""
    try:
        src = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise OSError(exc.errno, "it is a symbolic link now") from exc
        raise
    with os.fdopen(src, "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise OSError(errno.EINVAL, "it is not a regular file now")
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as copy:
                os.fchmod(copy.fileno(), 0o600)
                shutil.copyfileobj(source, copy)
            path.unlink()
        except BaseException:
            target.unlink()
            raise


def move_legacy_ring(env_file: Path, *, apply: bool) -> LegacyMove:
    """Move the app's `.env.<stamp>` copies of before #1115 from `data/env-backups/` into the ring.

    NEVER CREATES THE RING. A box whose unit predates #1115 cannot write `.env-backups/`, and until
    #2102 the app fell back to `data/` only when creating the ring failed: a ring made here let that
    succeed and the copy itself fail, so every save there went without a safety copy. Such a box
    keeps its copies until `install.sh` runs as root and makes the ring with the unit.

    Never overwrites a copy of the same name, keeps the newest `APP_RING_KEEP` of the app's family
    after a move (the sidecar families are `prune_env_sidecars`'), removes the folder only when it
    is empty, and leaves any other file in it alone. Every failure is reported, never raised.
    """
    report = LegacyMove()
    legacy = env_file.parent / LEGACY_RING_DIR
    ring = env_file.parent / ".env-backups"
    if (why := _legacy_refusal(env_file)) is not None:
        report.failed.append(f"left {LEGACY_RING_DIR}/ alone: {why}")
        return report
    if not legacy.is_dir():
        return report
    copies: list[Path] = []
    try:
        for path in sorted(legacy.iterdir()):
            try:
                if path.name.startswith(".env.") and _is_regular(path):
                    copies.append(path)
            except OSError as exc:
                report.failed.append(f"could not read {path.name}: {_why(exc)}")
    except OSError as exc:
        report.failed.append(f"could not read {LEGACY_RING_DIR}/: {_why(exc)}")
        return report
    if not copies:
        return report
    if (why := _refusal(env_file, ring)) is not None:
        report.failed.append(f"moved nothing into .env-backups/: {why}")
        return report
    if not ring.is_dir():
        report.left_in_place = [path.name for path in copies]
        return report

    for path in copies:
        target = ring / path.name
        if os.path.lexists(target):
            report.kept.append(path.name)
            continue
        if not apply:
            report.moved.append(path.name)
            continue
        try:
            _move_copy(path, target)
        except OSError as exc:
            report.failed.append(f"could not move {path.name}: {_why(exc)}")
            continue
        report.moved.append(path.name)
    if not apply or not report.moved:
        return report

    family: list[Path] = []
    try:
        for path in sorted(ring.iterdir()):
            try:
                if path.name.startswith(".env.") and path.name[5:6].isdigit() and _is_regular(path):
                    family.append(path)
            except OSError as exc:
                report.failed.append(f"could not read {path.name}: {_why(exc)}")
    except OSError as exc:
        report.failed.append(f"could not read .env-backups/: {_why(exc)}")
    for old in family[: max(0, len(family) - APP_RING_KEEP)]:
        try:
            old.unlink()
            report.pruned.append(old.name)
        except OSError as exc:
            report.failed.append(f"could not prune {old.name}: {_why(exc)}")

    try:
        if not any(legacy.iterdir()):
            legacy.rmdir()
            report.removed_dir = True
    except OSError as exc:
        report.failed.append(f"could not remove {LEGACY_RING_DIR}/: {_why(exc)}")
    return report
