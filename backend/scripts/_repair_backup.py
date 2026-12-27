"""Where a repair script puts the copy it takes before it changes anything.

WHY THIS EXISTS AT ALL. Two scripts took a backup and both wrote it BESIDE the database, as
``<db>.<what>.<stamp>.bak``. On 13 August one of them ran with ``--apply`` and the 42 MB copy it
left in ``backend/data/`` went into a commit: ``.gitignore`` listed the extensions it knew about —
``*.db``, ``*.db-shm``, ``*.db-wal``, ``eb_session*.json``, ``*.pkl`` — and ``.bak`` was not one of
them. A full copy of somebody's finances reached a repository that is going public, and nothing
between the two noticed.

The ignore rule is now an allowlist rather than an extension list, so the same file would be
refused today. This function is the second layer: the copy does not land in the directory git
walks in the first place. ``backends/auto`` is where the daily snapshot job writes
(``backup_health.auto_backup_dir``); this is its sibling for the copies a person's own repair
takes, so the two kinds stay apart and neither is mistaken for the other.

Third layer, for the same defect: ``scripts/check_public_tree.py`` refuses a tracked file that
begins with the SQLite magic, whatever it is called and wherever it sits.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.services import backup_cipher, database_backup
from app.services.database_backup import prune_copies


def repair_backup_dir(database_url: str) -> Path | None:
    """``backend/data/backups/manual`` — created on demand, ``None`` if the DB is not a file."""
    database = make_url(database_url).database
    if not database:
        return None
    return Path(database).parent / "backups" / "manual"


def take_repair_backup(database_url: str, tag: str) -> Path | None:
    """Copy the database aside before a repair. Returns the copy's path, or ``None``.

    ``tag`` names the repair, so a directory of these says what each one was taken for.
    `database_backup.NoRoomForCopy` when the disk does not hold the copy, before anything is
    written (#2326), as the app's own copies aside refuse (#2324).
    """
    database = make_url(database_url).database
    if not database or not Path(database).exists():
        return None
    target_dir = repair_backup_dir(database_url)
    if target_dir is None:
        return None
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = target_dir / f"{Path(database).name}.{tag}.{stamp}.bak"
    # ENCRYPTED, AND 0600 WHATEVER THE UMASK OF THE SHELL A REPAIR RUNS FROM (#2081, #1596). THROUGH
    # SQLITE, NOT A FILE COPY: since #847 this runs inside the live app too, in WAL mode, and a raw
    # copy misses every page still in the log. A file that is no SQLite database (a test's
    # placeholder) has its bytes encrypted. A DATABASE IT CANNOT COPY WHOLE IS REFUSED (#1984),
    # busy or unreadable: nothing is left that could pass for a backup, and the error reaches the caller.
    secret_key = get_settings().SECRET_KEY
    # One copy aside at a time, the room counted first, as `database_backup.copy_database_aside`.
    with database_backup._COPYING:
        database_backup.require_room(Path(database))
        target_dir.mkdir(parents=True, exist_ok=True)
        try:
            backup_cipher.snapshot(Path(database), target, secret_key=secret_key)
        except sqlite3.DatabaseError:
            with open(database, "rb") as handle:
                if handle.read(16) == backup_cipher.SQLITE_MAGIC:
                    raise
            backup_cipher.encrypt_file(Path(database), target, secret_key=secret_key, recovery_public=None)
    # The folder is pruned as the app's copies prune it (#1998); this copy is the newest of its tag.
    prune_copies(target_dir, Path(database).name, get_settings().AUTO_BACKUP_RETAIN_DAYS)
    # Under `BALANCE_DEPLOYMENT=cloud`, the older copies of this tag go too (#2326).
    database_backup.keep_only(target, Path(database))
    return target
