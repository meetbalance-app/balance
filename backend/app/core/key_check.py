"""The key-check file: proof that a SECRET_KEY opens this data, without reading a row (MA-015).

`key_check.json` beside the database holds a random nonce and an HMAC over it under a key derived
from SECRET_KEY, nothing else:

    {"v": 1, "nonce": "<base64 of 32 random bytes>", "mac": "<hex HMAC-SHA256>"}

    key = HKDF-SHA256(SECRET_KEY, salt=None, info=b"balance-key-check-v1", length=32)
    mac = HMAC-SHA256(key, b"balance-key-check-v1" + nonce)

A restore drill checks a key against the file (`python -m app.cli.key_check verify <file>`) and so
proves the key opens a copy of the data without opening the database. The file holds no key and no
derivative of one but the MAC.

WHO WRITES IT. The app at start when the file is missing, or is not a well-formed v1 file (an older
format), and only when the running key is proven against the data first (`stored_values_open`):
every Fernet value the database holds under a SECRET_KEY-derived key opens under it, or the
database holds none, so no key opens more of it than another (#2708). A key that leaves one of them
shut writes no file: a server started with the wrong key, or a rotation that committed the database
and then failed to write both this file and `.env`, would otherwise write a file that "proves" the
key the data no longer opens under. A v1 file whose MAC does NOT verify under the running key is
left as it is: it is the evidence a drill needs that the key and the data parted, and overwriting it
would hide that. The rotation (`scripts/rotate_secret.py`) removes it just before its commit and
writes it again under the new key once the re-encrypted columns are committed, so the file follows
the data, not `.env`.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import hmac
import json
import logging
import os
import secrets
import stat
import tempfile
from collections.abc import Awaitable, Callable
from enum import Enum
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import beside_database
from app.core.security import derive_fernet_key

KEY_CHECK_INFO = b"balance-key-check-v1"
FILE_NAME = "key_check.json"
_NONCE_BYTES = 32
_MAX_BYTES = 4096  # a v1 file is about 150 bytes

logger = logging.getLogger(__name__)


class KeyCheck(Enum):
    """What a key-check file says about a key."""

    OK = "ok"
    WRONG_KEY = "wrong key"
    MISSING = "missing"
    UNREADABLE = "unreadable"  # the file is there but cannot be read
    MALFORMED = "malformed"  # read, but not a well-formed v1 file (an older format, or damaged)


def path_for(database_url: str) -> Path | None:
    """The key-check file of the SQLite database behind `database_url`; None when it is not a file."""
    try:
        url = make_url(database_url)
    except Exception:
        # Never the URL itself: it can hold a database password.
        logger.warning("The database URL cannot be parsed; no key-check file is used.")
        return None
    database = url.database
    if not url.get_backend_name().startswith("sqlite") or not database or database == ":memory:":
        return None
    path = Path(database)
    if not path.is_absolute():
        path = Path.cwd() / path
    return beside_database(path, FILE_NAME)


def _mac(secret_key: str, nonce: bytes) -> bytes:
    key = derive_fernet_key(secret_key, KEY_CHECK_INFO)
    return hmac.new(key, KEY_CHECK_INFO + nonce, hashlib.sha256).digest()


def _parse(raw: bytes) -> tuple[bytes, bytes] | None:
    """The nonce and MAC of a well-formed v1 file, or None."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError, MemoryError):
        return None
    if not isinstance(doc, dict) or set(doc) != {"v", "nonce", "mac"}:
        return None
    version, nonce_text, mac_text = doc["v"], doc["nonce"], doc["mac"]
    if (
        type(version) is not int
        or version != 1
        or not isinstance(nonce_text, str)
        or not isinstance(mac_text, str)
    ):
        return None
    try:
        nonce = base64.b64decode(nonce_text, validate=True)
        mac = bytes.fromhex(mac_text)
    except (binascii.Error, ValueError):
        return None
    if len(nonce) != _NONCE_BYTES or len(mac) != hashlib.sha256().digest_size:
        return None
    return nonce, mac


def _read(path: Path) -> tuple[bytes, bytes] | KeyCheck:
    # A regular file only, read without blocking and with a bound: a FIFO, a device or a symlink
    # to one is UNREADABLE, never a hang or an exhausted memory.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return KeyCheck.MISSING
    except OSError:
        return KeyCheck.UNREADABLE
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return KeyCheck.UNREADABLE
        raw = os.read(fd, _MAX_BYTES + 1)
    except OSError:
        return KeyCheck.UNREADABLE
    finally:
        os.close(fd)
    if len(raw) > _MAX_BYTES:
        return KeyCheck.MALFORMED
    return _parse(raw) or KeyCheck.MALFORMED


def file_fault(path: Path) -> KeyCheck | None:
    """MISSING, UNREADABLE or MALFORMED when the file cannot be checked against any key; else None."""
    read = _read(path)
    return read if isinstance(read, KeyCheck) else None


def verify(path: Path, secret_key: str) -> KeyCheck:
    """Whether `secret_key` is the key the file was written under. Reads the file only."""
    read = _read(path)
    if isinstance(read, KeyCheck):
        return read
    nonce, mac = read
    return KeyCheck.OK if hmac.compare_digest(_mac(secret_key, nonce), mac) else KeyCheck.WRONG_KEY


def write(path: Path, secret_key: str) -> None:
    """Write the file for `secret_key` under a fresh nonce: 0600, whole or not at all."""
    nonce = secrets.token_bytes(_NONCE_BYTES)
    body = json.dumps(
        {
            "v": 1,
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "mac": _mac(secret_key, nonce).hex(),
        }
    ).encode("ascii")
    fd, temp = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )  # mode 0600
    try:
        with os.fdopen(fd, "wb") as out:
            if (
                os.geteuid() == 0
            ):  # root (the installer's rotation): the file stays the service's to read
                owner = path.parent.stat()
                os.fchown(out.fileno(), owner.st_uid, owner.st_gid)
            out.write(body)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


async def stored_values_open(db: AsyncSession, secret_key: str) -> bool | None:
    """Whether the database's SECRET_KEY-derived Fernet values open under `secret_key`.

    True when it holds at least one and every one opens, False when one does not, None when it
    holds none. The values are the ones the rotation re-encrypts (`app.core.key_rotation`), each
    under its own HKDF label; a SimpleFIN access written before #1998 under the TOTP label counts
    as opening under either. Reads; decrypts in memory; logs and returns no value.
    """
    from cryptography.fernet import InvalidToken

    from app.core.key_rotation import SIMPLEFIN_ACCESS_KEY
    from app.core.security import (
        NOTIFICATION_CHANNEL_HKDF_INFO,
        SIMPLEFIN_ACCESS_HKDF_INFO,
        TOTP_SECRET_HKDF_INFO,
        derive_fernet,
    )
    from app.models.app_setting import AppSetting
    from app.models.auth import AuthUser
    from app.models.notification_channel import NotificationChannel
    from app.services.waitlist_key import KEY_HKDF_INFO as WAITLIST_KEY_HKDF_INFO
    from app.services.waitlist_key import KEY_SETTING as WAITLIST_KEY_SETTING

    def opens(token: str, *infos: bytes) -> bool:
        for info in infos:
            try:
                derive_fernet(secret_key, info).decrypt(token.encode("utf-8"))
            except (InvalidToken, ValueError, TypeError):
                continue
            return True
        return False

    stored: list[tuple[str, tuple[bytes, ...]]] = []
    totp = await db.scalars(select(AuthUser.totp_secret).where(AuthUser.totp_secret.is_not(None)))
    stored += [(token, (TOTP_SECRET_HKDF_INFO,)) for token in totp if token is not None]
    targets = await db.scalars(select(NotificationChannel.target_encrypted))
    stored += [(token, (NOTIFICATION_CHANNEL_HKDF_INFO,)) for token in targets if token]
    for key, infos in (
        (SIMPLEFIN_ACCESS_KEY, (SIMPLEFIN_ACCESS_HKDF_INFO, TOTP_SECRET_HKDF_INFO)),
        (WAITLIST_KEY_SETTING, (WAITLIST_KEY_HKDF_INFO,)),
    ):
        value = await db.scalar(select(AppSetting.value).where(AppSetting.key == key))
        if value is not None:
            stored.append((value, infos))
    if not stored:
        return None
    return all(opens(token, *infos) for token, infos in stored)


async def ensure_at_start(
    path: Path, secret_key: str, opens_data: Callable[[], Awaitable[bool | None]]
) -> KeyCheck:
    """At start: write the file when it is missing or not a well-formed v1 file, and only when
    `opens_data()` (`stored_values_open` against the database) does not say False; never over a
    mismatch. A probe that raises writes nothing either.

    Returns what the file said before. Logs no value and no path.
    """
    state = verify(path, secret_key)
    if state is KeyCheck.WRONG_KEY:
        logger.warning(
            "The key-check file does not match the server's current key; it is left as it is, as the "
            "evidence a restore drill reads."
        )
    elif state is KeyCheck.UNREADABLE:
        logger.warning("The key-check file cannot be read; it is left as it is.")
    elif state in (KeyCheck.MISSING, KeyCheck.MALFORMED):
        try:
            proven = await opens_data()
        except Exception as exc:  # no traceback: it could carry a path or a row
            logger.warning(
                "The key-check file is not written: the key could not be checked against the data (%s).",
                type(exc).__name__,
            )
            return state
        if proven is False:
            logger.warning(
                "The key-check file is not written: a value the database holds does not open under the "
                "server's current key."
            )
            return state
        try:
            write(path, secret_key)
        except OSError:
            logger.warning("The key-check file could not be written (non-fatal).")
    return state
