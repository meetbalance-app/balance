"""The backups' recovery key (#2081), shown once; the server keeps its public half and date, never the secret one."""

from __future__ import annotations

import base64
import binascii
import json
import logging
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core import key_rotation
from app.models.app_setting import AppSetting
from app.services import backup_cipher

logger = logging.getLogger(__name__)
_one_seal_at_a_time = threading.Lock()


async def made_at(db: AsyncSession) -> datetime | None:
    """When the recovery key was made; None while there is none, or its row is unreadable."""
    row = await db.get(AppSetting, backup_cipher.RECOVERY_KEY_SETTING)
    if row is None:
        return None
    try:
        value = json.loads(row.value)
        if len(base64.b64decode(value["public"], validate=True)) != 32:
            return None
        return datetime.fromisoformat(value["since"])
    except (ValueError, KeyError, TypeError, binascii.Error):
        return None


async def make(db: AsyncSession) -> tuple[str, bytes, datetime]:
    """A new key: the public half stored (flushed; the caller commits), the key text returned."""
    text, public = backup_cipher.new_recovery_key()
    since = datetime.now(UTC)
    value = _row_value(public, since)
    row = await db.get(AppSetting, backup_cipher.RECOVERY_KEY_SETTING)
    if row is None:
        db.add(AppSetting(key=backup_cipher.RECOVERY_KEY_SETTING, value=value))
    else:
        row.value = value
    await db.flush()
    return text, public, since


def _row_value(public: bytes, since: datetime) -> str:
    return json.dumps({"public": base64.b64encode(public).decode("ascii"), "since": since.isoformat()})


def adopt(database: Path, recovery_key: str) -> bool:
    """The restored `database` names the key typed: a copy resealed later still names the older key."""
    public = backup_cipher.recovery_public(recovery_key)
    if backup_cipher.recovery_public_key(database) == public:
        return False
    con = sqlite3.connect(database)
    try:
        con.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)",
            (backup_cipher.RECOVERY_KEY_SETTING, _row_value(public, datetime.now(UTC))),
        )
        con.commit()
    finally:
        con.close()
    return True


def copies_on_server(database_dir: Path) -> int:
    """How many encrypted copies lie on this server: those a new key's seal goes on to reach. Never raises."""
    try:
        return sum(1 for folder in backup_cipher.backup_folders(database_dir) for _ in backup_cipher.encrypted_copies(folder))
    except Exception:
        logger.warning("Counting the backup copies failed.", exc_info=True)
        return 0


def seal_copies(database_dir: Path, secret_key: str, public: bytes, *, database: Path | None = None) -> int:
    """Every copy on this server sealed to `public`, one seal at a time and none once `database` names a
    newer key (#2163); how many changed. Never raises: the key is committed already."""
    sealed = 0
    with _one_seal_at_a_time:
        named = None if database is None else backup_cipher.recovery_public_key(database)
        if named not in (None, public):
            return 0
        try:
            for folder in backup_cipher.backup_folders(database_dir):
                with backup_cipher.held(folder):  # a daily copy being written is sealed once it is there (#2171)
                    for copy in backup_cipher.encrypted_copies(folder):
                        try:
                            sealed += backup_cipher.set_recovery_slot(copy, secret_key, public)
                        except (backup_cipher.CopyRefused, OSError):
                            logger.warning("The backup copy %s could not be sealed to the new key.", copy.name, exc_info=True)
        except Exception:
            logger.warning("Sealing the backup copies to the new key stopped after %d.", sealed, exc_info=True)
    return sealed


async def rekey(database: Path, made_under: str, secret_key: str) -> tuple[str, ...]:
    """A copy's columns onto `secret_key` by the rotation's step; what does not open, cleared and named (#2163)."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{database}")
    try:
        async with AsyncSession(engine) as db:
            result = await key_rotation.rotate(db, made_under, secret_key, clear_unopened=True)
            await db.commit()
            return result.cleared
    finally:
        await engine.dispose()
