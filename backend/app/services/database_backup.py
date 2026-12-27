"""A copy of the database before a step that deletes rows (#1289, #1706).

The copy lands in ``backups/manual`` beside the database, where ``scripts/_repair_backup.py`` puts
the copies a person's own repair takes, named ``<db>.<tag>.<stamp>.bak``, through SQLite (a raw file
copy misses the write-ahead log) and encrypted (#2081). Two steps take one: starting the filing
over (``categorization_reset``) and resetting one bank account (``sync_service``). Each new copy
prunes the folder as the daily snapshots are pruned (#1998), keeping the newest of every tag.

Every copy aside asks for its room first (#2324): twice the database, its log included (the
`VACUUM INTO` copy and its encrypted copy beside it while it is written), and a floor that stays
free for the live database's own writes. Without it the step is refused before anything is written,
because a copy that fills the disk makes the live database's writes fail while it lasts. Under
`BALANCE_DEPLOYMENT=cloud` a new copy aside, this one or the one before a restore, removes the older
copies of its own kind once it is written: the hosting side keeps its own copies off the machine, so
one way back per kind of step is kept, and a copy of one kind never removes another kind's.
"""
from __future__ import annotations

import logging
import re
import shutil
import threading
from pathlib import Path

from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.core.timezone import now_local
from app.services import backup_cipher

logger = logging.getLogger(__name__)

#: Where the copy goes, relative to the database.
BACKUP_SUBDIR = ("backups", "manual")
#: Room a copy aside asks beside the database, as a multiple of the database (its log included).
COPY_ROOM = 2
#: And on top of the copy, what stays free for the live database's own writes meanwhile.
COPY_FLOOR = 64 * 1_048_576
_MIB = 1_048_576
#: The copy a restore takes first, in `backups/` (`system._apply_restore`).
PRE_RESTORE = re.compile(r"pre-restore-\d{8}-\d{6}\.db")


#: One copy aside at a time, so two cannot both count on the same free space.
_COPYING = threading.Lock()


class NoRoomForCopy(OSError):
    """The disk does not hold a copy of the database and the floor beside it; nothing was written."""


def database_file(database_url: str | None = None) -> Path | None:
    """The SQLite file behind the URL, or ``None`` when the database is not a file."""
    url = database_url or get_settings().DATABASE_URL
    database = make_url(url).database
    if not database or database == ":memory:":
        return None
    path = Path(database)
    return path if path.exists() else None


def require_room(source: Path) -> None:
    """`NoRoomForCopy` unless the disk under `source` holds a copy of it and the floor beside it."""
    size = 0
    for path in (source, source.with_name(source.name + "-wal")):
        try:
            size += path.stat().st_size
        except FileNotFoundError:  # no log, or a checkpoint took it
            continue
    needed = COPY_ROOM * size + COPY_FLOOR
    free = shutil.disk_usage(source.parent).free
    if free < needed:
        raise NoRoomForCopy(
            f"Not enough free disk space to copy the database aside first: it needs about "
            f"{-(-needed // _MIB)} MiB beside the database, and {free // _MIB} MiB are free. Nothing was changed."
        )


def keep_only(copy: Path, source: Path) -> list[Path]:
    """Under `BALANCE_DEPLOYMENT=cloud`, the older copies aside of `source` of the same kind as `copy`
    go once it is written: the same tag in `backups/manual`, or the older `pre-restore-*.db` for a
    restore's copy. A copy of another kind stays, so a scheduled copy (the month catch-up) never
    takes the way back from a restore or a reset. Elsewhere nothing goes. Never raises: the copy is
    written and the step goes on; what could not be listed or removed is logged and stays."""
    removed: list[Path] = []
    try:
        if get_settings().BALANCE_DEPLOYMENT != "cloud":
            return removed
        if PRE_RESTORE.fullmatch(copy.name):
            same_kind = PRE_RESTORE
        else:
            found = _named(source.name).fullmatch(copy.name)
            if found is None:
                return removed
            same_kind = re.compile(
                rf"{re.escape(source.name)}\.{re.escape(found['tag'])}\.\d{{8}}_\d{{6}}\.bak"
            )
        for path in sorted(copy.parent.iterdir()):
            if path == copy or not same_kind.fullmatch(path.name) or not path.is_file():
                continue
            try:
                path.unlink()
            except OSError:
                logger.warning("Could not prune the copy aside %s.", path.name, exc_info=True)
                continue
            logger.info("Copy aside pruned: %s", path.name)
            removed.append(path)
    except Exception:  # noqa: BLE001 -- the copy is written; a prune that fails must not undo the step
        logger.warning("Could not prune the copies aside beside %s.", copy.name, exc_info=True)
    return removed


def _named(database_name: str) -> re.Pattern[str]:
    return re.compile(rf"{re.escape(database_name)}\.(?P<tag>[^.]+)\.(?P<stamp>\d{{8}}_\d{{6}})\.bak")


def copy_database_aside(tag: str, database_url: str | None = None) -> Path | None:
    """Copy the database aside; the copy's path, or ``None`` when there is nothing to copy.
    `NoRoomForCopy` when the disk does not hold it, before anything is written."""
    source = database_file(database_url)
    if source is None:
        return None
    with _COPYING:
        require_room(source)
        target_dir = source.parent.joinpath(*BACKUP_SUBDIR)
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = now_local().strftime("%Y%m%d_%H%M%S")  # the installation's clock (#1799)
        target = target_dir / f"{source.name}.{tag}.{stamp}.bak"
        backup_cipher.snapshot(source, target, secret_key=get_settings().SECRET_KEY)
    prune_copies(target_dir, source.name, get_settings().AUTO_BACKUP_RETAIN_DAYS)
    keep_only(target, source)
    return target


def prune_copies(folder: Path, database_name: str, keep: int) -> list[Path]:
    """Remove this database's copies in `folder` past the newest `keep` (`AUTO_BACKUP_RETAIN_DAYS`;
    0 keeps every one, as for the daily snapshots), never the newest of a tag: that one is the way
    back from its step. Returns what went; a copy that cannot be removed is logged and stays."""
    named = _named(database_name)
    copies = sorted(
        ((found["stamp"], found["tag"], path) for path in folder.iterdir() if (found := named.fullmatch(path.name))),
        reverse=True,
    )
    tags: set[str] = set()
    removed: list[Path] = []
    for rank, (_stamp, tag, path) in enumerate(copies):
        if keep <= 0 or rank < keep or tag not in tags:
            tags.add(tag)
            continue
        try:
            path.unlink()
        except OSError:
            logger.warning("Could not prune the backup copy %s.", path.name, exc_info=True)
            continue
        logger.info("Backup copy pruned: %s", path.name)
        removed.append(path)
    return removed
