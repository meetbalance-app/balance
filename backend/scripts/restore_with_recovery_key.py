"""scripts/restore_with_recovery_key.py — a copy back onto a new machine, with the recovery key (#2081).

    sudo systemctl stop balance.service
    ( cd /opt/balance/backend && sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.restore_with_recovery_key <copy> )
    sudo systemctl start balance.service

The recovery key is typed or pasted at the prompt (or piped in), never given as an argument, which
would stay in the shell's history. The copy is one from the old machine's `backups/` or the off-site
copy, fetched through its rclone crypt remote first; the old `.env` is not needed. It is opened into
a 0600 file beside the database, a copy from an older version is migrated, its encrypted columns
(the authenticator, the notification channels) move from the old machine's `SECRET_KEY`, which the
recovery slot carries, onto this machine's, as a rotation moves them; then it takes the database's
place, the database before it kept as an encrypted copy in `backups/`. The copy's own sign-in comes
with it: the old machine's account, password, authenticator and recovery codes; the key typed
becomes the installation's, whatever older key the copy's database named. What the copy does
not hold (the bank link's key, attachments) stays as `backup-and-recovery.md` says. A wrong key, or
none, a running backend, a copy of a newer version or one whose tables, triggers or views are not
this installation's (the checks of the restore under Settings), or a disk without room for the
copy of the database before it (#2326), change nothing: exit 3.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import secrets
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.config import BASE_DIR
from app.services import backup_cipher, backup_recovery_key, database_backup, restore_checks
from scripts.backup_copy import installation_database, installation_secret_key


class Refused(Exception):
    """The restore stops here; nothing was changed."""


def _backend_running() -> bool:
    """The backend holds the database open, and what it writes after the swap would be lost."""
    try:
        check = subprocess.run(  # noqa: S603 — list-form, no shell, a fixed command
            ["systemctl", "is-active", "--quiet", "balance.service"],  # noqa: S607 — systemctl from PATH
            check=False,
            capture_output=True,
        )
    except OSError:
        return False
    return check.returncode == 0


def _read_key() -> str:
    if sys.stdin.isatty():
        return getpass.getpass("Recovery key: ").strip()
    return sys.stdin.readline().strip()


def _revisions() -> tuple[set[str], str | None]:
    config = Config(str(BASE_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BASE_DIR / "alembic"))
    script = ScriptDirectory.from_config(config)
    return {rev.revision for rev in script.walk_revisions()}, script.get_current_head()


def _migrate(database: Path) -> bool:
    """`database` brought to this code's schema, as the backend's start brings its own."""
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{database}"}
    return subprocess.run(  # noqa: S603 — list-form, no shell, this interpreter
        [sys.executable, "-m", "scripts.init_db"], cwd=BASE_DIR, env=env, check=False
    ).returncode == 0


def _check(plain: Path, database: Path) -> None:
    """What the restore under Settings checks (#2163): integrity, a version this code knows (an older
    one migrated), the tables every ledger holds and the installation's triggers and views, as the
    database it replaces holds them. The recovery key proves nothing about where a copy came from:
    its public half is in every copy's header."""
    con = sqlite3.connect(plain)
    try:
        if str(con.execute("PRAGMA integrity_check").fetchone()[0]).lower() != "ok":
            raise Refused("The copy opened, but its database does not pass the integrity check.")
        row = con.execute("SELECT version_num FROM alembic_version").fetchone()
    except sqlite3.Error as exc:
        raise Refused("The copy opened, but it is not a Balance database.") from exc
    finally:
        con.close()
    known, head = _revisions()
    version = str(row[0]) if row else None
    if version not in known:
        raise Refused("The copy was made by a newer version of Balance: update this installation first.")
    if version != head and not _migrate(plain):
        raise Refused("The copy is from an older version, and bringing it up to this one failed.")
    if missing := restore_checks.missing_tables(plain):
        raise Refused(f"The copy lacks tables every Balance database holds: {', '.join(sorted(missing))}.")
    if difference := restore_checks.schema_difference(plain, database):
        raise Refused(f"The copy {difference}.")


def restore(copy: Path, database: Path, recovery_key: str, secret_key: str) -> tuple[Path | None, tuple[str, ...]]:
    """Put `copy` in `database`'s place; returns the encrypted copy of what was there, if anything,
    and the secrets of the copy that did not open under its key and were cleared (#2163)."""
    if not recovery_key:
        raise Refused("No recovery key was given.")
    if not secret_key:
        raise Refused("This installation has no SECRET_KEY in its .env yet: run install.sh first.")
    if not database.exists():
        raise Refused("This installation has no database to check the copy against yet: run install.sh first.")
    backups = database.parent / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    plain = backups / f".{database.name}.{secrets.token_hex(4)}.plain"
    try:
        try:
            made_under = backup_cipher.decrypt_file(copy, plain, recovery_key=recovery_key)
        except (backup_cipher.CopyRefused, OSError) as exc:
            raise Refused(str(exc)) from exc
        _check(plain, database)
        cleared: tuple[str, ...] = ()
        if made_under != secret_key:
            try:
                cleared = asyncio.run(backup_recovery_key.rekey(plain, made_under, secret_key))
            except ValueError as exc:
                raise Refused("The copy's secrets do not open under the key its recovery slot names.") from exc
        backup_recovery_key.adopt(plain, recovery_key)
        before = None
        if database.exists():
            # The room for the copy aside is counted with the opened copy already on the disk (#2326).
            try:
                database_backup.require_room(database)
            except database_backup.NoRoomForCopy as exc:
                raise Refused(str(exc)) from exc
            before = backups / f"pre-restore-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}.db"
            backup_cipher.snapshot(database, before, secret_key=secret_key)
        os.replace(plain, database)
        os.chmod(database, 0o600)
        for side in ("-wal", "-shm"):
            Path(f"{database}{side}").unlink(missing_ok=True)
        return before, cleared
    finally:
        for left in (plain, Path(f"{plain}-wal"), Path(f"{plain}-shm")):
            left.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Restore a database copy onto this machine with the recovery key.")
    parser.add_argument("copy", type=Path, help="the copy: from backups/ of the old machine, or the off-site copy")
    args = parser.parse_args(argv)
    database = installation_database()
    try:
        if _backend_running():
            raise Refused("The backend is running: stop it first (sudo systemctl stop balance.service).")
        before, cleared = restore(args.copy, database, _read_key(), installation_secret_key())
    except Refused as exc:
        print(f"Refused, nothing changed: {exc}", file=sys.stderr)
        return 3
    print(f"Restored {args.copy.name} onto {database}; its secrets now open under this machine's key.")
    if cleared:
        print(f"Cleared, as they did not open under the key the copy names; set them up again: {'; '.join(cleared)}.")
    if before is not None:
        print(f"The database before it is kept, encrypted, at {before}.")
    print("Start the backend: sudo systemctl start balance.service")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
