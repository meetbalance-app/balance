from __future__ import annotations

"""Service layer for named API keys (H2)."""

import hashlib
import secrets
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.api_key import ApiKey
from app.schemas.api_key import VALID_SCOPES, ApiKeyCreate

_KEY_BYTES = 32  # at least 32 bytes (256-bit)


def _hash_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode()).hexdigest()


def _generate_key() -> tuple[str, str, str]:
    """Returns (plaintext, prefix, hash)."""
    raw = secrets.token_urlsafe(_KEY_BYTES)
    prefix = raw[:12]
    return raw, prefix, _hash_key(raw)


async def create_api_key(db: AsyncSession, data: ApiKeyCreate) -> tuple[ApiKey, str]:
    """Create a new API key; returns (model, plaintext_key). The caller commits it with its audit
    row and the session's renewal, so a renewal's 401 leaves no key behind (#2166)."""
    invalid = set(data.scopes) - VALID_SCOPES
    if invalid:
        from fastapi import HTTPException, status
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid scopes: {', '.join(sorted(invalid))}. "
                   f"Valid: {', '.join(sorted(VALID_SCOPES))}.",
        )

    expires_at = data.expires_at
    if expires_at is not None and expires_at.tzinfo is not None:
        # Naive UTC, as `authenticate_named_key` compares it: an offset's wall time is not (#2018).
        expires_at = expires_at.astimezone(UTC).replace(tzinfo=None)

    plaintext, prefix, key_hash = _generate_key()
    key = ApiKey(
        name=data.name,
        key_prefix=prefix,
        key_hash=key_hash,
        scopes=data.scopes,
        is_active=True,
        expires_at=expires_at,
    )
    db.add(key)
    await db.flush()
    await db.refresh(key)
    return key, plaintext


async def list_api_keys(db: AsyncSession) -> list[ApiKey]:
    result = await db.execute(select(ApiKey).order_by(ApiKey.created_at.desc()))
    return list(result.scalars().all())


async def get_api_key_by_id(db: AsyncSession, key_id: int) -> ApiKey | None:
    result = await db.execute(select(ApiKey).where(ApiKey.id == key_id))
    return result.scalar_one_or_none()


async def delete_api_key(db: AsyncSession, key_id: int) -> bool:
    key = await get_api_key_by_id(db, key_id)
    if key is None:
        return False
    await db.delete(key)
    await db.commit()
    return True


async def revoke_all_api_keys(db: AsyncSession) -> int:
    """Switch every named key off; the caller commits (#1584, the owner's decision).

    A key signs in on its own, without the password or a code, so "sign out everywhere", a new
    password and the host's 2FA reset take the keys with them, as they take the passkeys (#1353).
    Switched off rather than deleted: the row stays in the list under its Revoked pill, so a script
    that still sends the key can be traced to it. Returns how many were still on.
    """
    result = await db.execute(select(ApiKey).where(ApiKey.is_active.is_(True)))
    keys = list(result.scalars().all())
    for key in keys:
        key.is_active = False
    await db.flush()
    return len(keys)


async def authenticate_named_key(
    db: AsyncSession, raw_key: str
) -> ApiKey | None:
    """Look up an active, non-expired ApiKey based on the plaintext key.

    Not constant-time: a lookup on the key's SHA-256, whose timing says nothing about the key.
    """
    key_hash = _hash_key(raw_key)
    result = await db.execute(
        select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.is_active.is_(True))
    )
    key = result.scalar_one_or_none()
    if key is None:
        return None
    if key.expires_at is not None:
        now = datetime.now(UTC).replace(tzinfo=None)
        if key.expires_at < now:
            return None
    # Update last_used_at without blocking an extra commit.
    key.last_used_at = datetime.now(UTC).replace(tzinfo=None)
    await db.commit()
    return key
