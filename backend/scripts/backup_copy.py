"""scripts/backup_copy.py — the encrypted database copies, for the shell scripts (#2081).

The updater's restore, the installer and the off-site copy are shell, and none of them does crypto:
each calls this, as the owner of the data, from backend/.

    python -m scripts.backup_copy encrypt <file> <copy> [--keys-of <database>]
    python -m scripts.backup_copy decrypt <copy> <file>    # with this server's key, into a new 0600 file
                                                           # (a copy from before #2081: as it is)
    python -m scripts.backup_copy offsite <copy> <file>    # the copy with its recovery slot only
    python -m scripts.backup_copy seal                     # leftovers go, plain copies are encrypted

The key is this installation's SECRET_KEY, from the environment or `.env` read as a file, as the app
reads it but without its check: a placeholder key still makes a copy, and the rotation that heals it
wraps the copies again. The recovery slot is the one the database the app reads asks for, or the one
`--keys-of` names. A copy made under an older key (before a rotation, which wraps its slot again) has
its secrets moved onto this one as it is opened, as a restore under Settings moves them; what does not
open under the key the copy names is cleared and named (#2171). Exit 3: the copy does not open, has no
slot for that use, or its secrets cannot be moved.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sqlite3
import sys
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import BASE_DIR, data_dir, env_file_path
from app.services import backup_cipher, backup_recovery_key


def _setting(name: str) -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    path = env_file_path()
    if not path.is_file():
        return None
    # As the app's settings read the file (#2221): the name in any case, `export ` lines included.
    values = {key.lower(): value for key, value in dotenv_values(path, encoding="utf-8", interpolate=False).items()}
    return values.get(name.lower())


def installation_secret_key() -> str:
    """This installation's SECRET_KEY, without the app's check (see the module's docstring)."""
    return _setting("SECRET_KEY") or ""


def installation_database() -> Path:
    """The SQLite file the app reads: DATABASE_URL (a relative path from backend/), else balance.db
    in the data directory, as the updater's `database_path.sh` finds it."""
    return BASE_DIR / (make_url(_setting("DATABASE_URL") or f"sqlite:///{data_dir()}/balance.db").database or "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Encrypt, decrypt and send the database's copies.")
    commands = parser.add_subparsers(dest="command", required=True)
    encrypt = commands.add_parser("encrypt")
    encrypt.add_argument("source", type=Path)
    encrypt.add_argument("target", type=Path)
    encrypt.add_argument("--keys-of", type=Path, default=None)
    for name in ("decrypt", "offsite"):
        command = commands.add_parser(name)
        command.add_argument("source", type=Path)
        command.add_argument("target", type=Path)
    commands.add_parser("seal")
    args = parser.parse_args(argv)

    try:
        if args.command == "encrypt":
            backup_cipher.encrypt_file(
                args.source, args.target, secret_key=installation_secret_key(),
                recovery_public=backup_cipher.recovery_public_key(args.keys_of or installation_database()),
            )
        elif args.command == "decrypt" and not backup_cipher.is_encrypted(args.source):
            with args.source.open("rb") as plain:  # a copy from before #2081, as it is
                if plain.read(len(backup_cipher.SQLITE_MAGIC)) != backup_cipher.SQLITE_MAGIC:
                    raise backup_cipher.CopyRefused("This file is neither an encrypted copy nor a database.")
                plain.seek(0)
                with os.fdopen(os.open(args.target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                    shutil.copyfileobj(plain, out)
        elif args.command == "decrypt":
            secret_key = installation_secret_key()
            made_under = backup_cipher.decrypt_file(args.source, args.target, secret_key=secret_key)
            if made_under != secret_key:
                try:
                    cleared = asyncio.run(backup_recovery_key.rekey(args.target, made_under, secret_key))
                except (ValueError, SQLAlchemyError, sqlite3.Error) as exc:
                    for left in (args.target, Path(f"{args.target}-wal"), Path(f"{args.target}-shm")):
                        left.unlink(missing_ok=True)
                    reason = getattr(exc, "orig", None) or exc
                    raise backup_cipher.CopyRefused(
                        f"The copy opened, but its secrets could not be moved onto this server's key: {reason}"
                    ) from exc
                if cleared:
                    print(f"Cleared, as they did not open under the key the copy names; set them up again: {'; '.join(cleared)}.")
        elif args.command == "offsite":
            backup_cipher.offsite_copy(args.source, args.target)
        else:
            database = installation_database()
            sealed = []
            for folder in backup_cipher.backup_folders(database.parent):
                for gone in backup_cipher.wipe_unfinished(folder):
                    print(f"Removed what an interrupted copy left: {gone.name}")
                sealed += backup_cipher.seal_plain_copies(
                    folder, secret_key=installation_secret_key(),
                    recovery_public=backup_cipher.recovery_public_key(database),
                )
            print(f"Encrypted {len(sealed)} database copies that were plain SQLite.")
    except backup_cipher.CopyRefused as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
