"""The waitlist's own key (#2080, answer 1a), sealed under `SECRET_KEY`, re-sealed by a rotation and
kept by the erase script. Each use is an HMAC-SHA256 with its own prefix.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets

from cryptography.fernet import Fernet
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import derive_fernet
from app.models.app_setting import AppSetting

KEY_SETTING = "waitlist.fingerprint_key"
KEY_HKDF_INFO = b"balance-waitlist-fingerprint-v1"

_TOKEN = re.compile(r"([0-9]{1,18})\.([0-9a-f]{32})")


def _sealer() -> Fernet:
    return derive_fernet(get_settings().SECRET_KEY, KEY_HKDF_INFO)


async def load_key(db: AsyncSession) -> bytes | None:
    """The key, or None while none was made (and nothing can match yet)."""
    row = await db.get(AppSetting, KEY_SETTING)
    if row is None:
        return None
    return base64.urlsafe_b64decode(_sealer().decrypt(row.value.encode()))


async def ensure_key(db: AsyncSession) -> bytes:
    """Made and committed before any use: a link mailed under a rolled-back key never opens."""
    key = await load_key(db)
    if key is not None:
        return key
    fresh = base64.urlsafe_b64encode(secrets.token_bytes(32))
    await db.execute(
        insert(AppSetting)
        .values(key=KEY_SETTING, value=_sealer().encrypt(fresh).decode())
        .on_conflict_do_nothing(index_elements=["key"])
    )
    await db.commit()
    stored = await load_key(db)
    assert stored is not None  # inserted above, or by the request that won the race
    return stored


def _mac(key: bytes, message: str) -> str:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest()


def fingerprint(key: bytes, email: str) -> str:
    """64 hex characters for a normalised address."""
    return _mac(key, f"waitlist-fingerprint:{email}")


def token(key: bytes, purpose: str, signup_id: int, email: str) -> str:
    """`<id>.<mac>` per row and purpose; the address is in the MAC, so a reused id opens no old link."""
    return f"{signup_id}.{_mac(key, f'waitlist-{purpose}:{signup_id}:{email}')[:32]}"


def token_id(raw: str) -> int | None:
    """The id a well-formed token names (ASCII digits, as long as a row id can be: #1379), or None."""
    found = _TOKEN.fullmatch(raw.strip())
    return int(found.group(1)) if found else None


def token_matches(key: bytes, purpose: str, raw: str, signup_id: int, email: str) -> bool:
    """Compared in constant time."""
    expected = token(key, purpose, signup_id, email)
    return hmac.compare_digest(raw.strip().encode("utf-8", "surrogatepass"), expected.encode())
