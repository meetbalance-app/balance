from __future__ import annotations

"""Re-encrypt every SECRET_KEY-derived at-rest column from an old key to a new one.

A ``SECRET_KEY`` rotation replaces a *known* key (still present in ``.env``), so nothing is
lost: each ciphertext is decrypted with the old key and re-encrypted with the new one. Two DB
columns and two settings rows are Fernet-encrypted with a SECRET_KEY-derived key (verified
exhaustively):

* ``auth_users.totp_secret``            (HKDF info ``balance-totp-secret-v1``)
* ``notification_channels.target_encrypted`` (HKDF info ``balance-notification-channel-v1``)
* the ``app_settings`` row ``simplefin.access_url`` (#1795) (HKDF info ``balance-simplefin-access-v1``
  since #1998; a row written before, under the TOTP secret's, leaves the rotation under its own)
* the ``app_settings`` row ``waitlist.fingerprint_key`` (#2080) (HKDF info
  ``balance-waitlist-fingerprint-v1``): the waitlist's own key, the same key after the rotation, so
  an address that unsubscribed stays known by its fingerprint

Everything else survives a rotation untouched: sessions (keyless SHA-256), passwords/recovery
codes (Argon2), WebAuthn public keys, VAPID, Enable Banking cert. Exported ``.bkp`` backups are
encrypted with a *third* SECRET_KEY-derived key but live off-box, so they cannot be re-encrypted
here — take a fresh backup after rotating (see ``scripts/rotate_secret.py``). The key-check file
beside the database (``app.core.key_check``, MA-015) is written under the new key by the caller once
it has committed: before the commit the data still opens under the old key.

The keys are passed in explicitly (never read from ``get_settings()``) so a still-placeholder
``.env`` never blocks the rotation, and so the old and new keys can be held side by side.
``rotate`` writes into the caller's transaction and flushes but does NOT commit — the caller
controls the commit so it can order commit-then-write-.env for crash safety.
"""

from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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

# The SimpleFIN Bridge access URL's settings row (`simplefin_sync.ACCESS_KEY`), named here rather
# than imported so the rotation tool does not load the sync.
SIMPLEFIN_ACCESS_KEY = "simplefin.access_url"
AUTHENTICATOR_LABEL = "the authenticator's secret"


@dataclass(frozen=True)
class RotationResult:
    """How many rows each domain re-encrypted."""

    totp_rows: int
    channel_rows: int
    simplefin_rows: int = 0
    waitlist_rows: int = 0
    cleared: tuple[str, ...] = ()


async def rotate(db: AsyncSession, old_key: str, new_key: str, *, clear_unopened: bool = False) -> RotationResult:
    """Re-encrypt the SECRET_KEY-derived columns and rows from ``old_key`` to ``new_key``.

    Decrypts each stored value with ``old_key`` and re-encrypts it with ``new_key`` in the caller's
    transaction. A value ``old_key`` does not open (wrong old key, or the DB already rotated) raises
    :class:`ValueError` so the caller aborts before committing, or under a restore's ``clear_unopened``
    is cleared and named (#2163). Does not touch ``.env`` or any external ``.bkp`` file.
    """
    old_totp = derive_fernet(old_key, TOTP_SECRET_HKDF_INFO)
    new_totp = derive_fernet(new_key, TOTP_SECRET_HKDF_INFO)
    old_channel = derive_fernet(old_key, NOTIFICATION_CHANNEL_HKDF_INFO)
    new_channel = derive_fernet(new_key, NOTIFICATION_CHANNEL_HKDF_INFO)
    cleared: list[str] = []

    def moved(label: str, named: str, ciphertext: str, old_fernet: Fernet, new_fernet: Fernet) -> str | None:
        try:
            return _reencrypt(label, ciphertext, old_fernet, new_fernet)
        except ValueError:
            if not clear_unopened:
                raise
            cleared.append(named)
            return None

    totp_rows = 0
    users = await db.execute(select(AuthUser).where(AuthUser.totp_secret.is_not(None)))
    for user in users.scalars():
        assert user.totp_secret is not None  # narrowed by the WHERE above
        user.totp_secret = moved("TOTP secret", AUTHENTICATOR_LABEL, user.totp_secret, old_totp, new_totp)
        totp_rows += user.totp_secret is not None

    channel_rows = 0
    channels = await db.execute(select(NotificationChannel))
    for channel in channels.scalars():
        if not channel.target_encrypted:
            continue
        target = moved(
            "notification channel target", f"the target of notification channel {channel.id}",
            channel.target_encrypted, old_channel, new_channel,
        )
        if target is None:
            channel.target_encrypted, channel.is_active = "", False
        else:
            channel.target_encrypted = target
            channel_rows += 1

    simplefin_rows = 0
    access = await db.get(AppSetting, SIMPLEFIN_ACCESS_KEY)
    if access is not None:
        new_access = derive_fernet(new_key, SIMPLEFIN_ACCESS_HKDF_INFO)
        try:
            old_access = derive_fernet(old_key, SIMPLEFIN_ACCESS_HKDF_INFO)
            value = _reencrypt("SimpleFIN access", access.value, old_access, new_access)
        except ValueError:
            value = moved("SimpleFIN access", "the SimpleFIN access", access.value, old_totp, new_access)
        if value is None:
            await db.delete(access)
        else:
            access.value, simplefin_rows = value, 1

    waitlist_rows = 0
    sealed = await db.get(AppSetting, WAITLIST_KEY_SETTING)
    if sealed is not None:
        value = moved(
            "waitlist key",
            "the waitlist's key",
            sealed.value,
            derive_fernet(old_key, WAITLIST_KEY_HKDF_INFO),
            derive_fernet(new_key, WAITLIST_KEY_HKDF_INFO),
        )
        if value is None:
            await db.delete(sealed)
        else:
            sealed.value, waitlist_rows = value, 1

    await db.flush()
    return RotationResult(
        totp_rows=totp_rows,
        channel_rows=channel_rows,
        simplefin_rows=simplefin_rows,
        waitlist_rows=waitlist_rows,
        cleared=tuple(cleared),
    )


def _reencrypt(label, ciphertext, old_fernet, new_fernet):
    """Decrypt with the old key and re-encrypt with the new; raise a clear error on mismatch."""
    try:
        plaintext = old_fernet.decrypt(ciphertext.encode("utf-8"))
    except (InvalidToken, ValueError) as exc:
        raise ValueError(
            f"Could not decrypt a {label} with the old SECRET_KEY. The DB may already be "
            "rotated (recover by restoring the new key into .env, not by re-running rotation)."
        ) from exc
    return new_fernet.encrypt(plaintext).decode("utf-8")
