"""tests/test_secret_key_rotation.py — re-encrypting rotation core + the login decrypt guard."""
from __future__ import annotations

import pyotp
import pytest
from cryptography.fernet import InvalidToken
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.key_rotation import rotate
from app.core.security import (
    NOTIFICATION_CHANNEL_HKDF_INFO,
    TOTP_SECRET_HKDF_INFO,
    derive_fernet,
    hash_password,
    verify_totp_step,
)
from app.models.auth import AuthUser
from app.models.notification_channel import NotificationChannel

OLD_KEY = "0f1e2d3c4b5a69788796a5b4c3d2e1f0aabbccddeeff0011"
NEW_KEY = "9c1f4a7e2d5b8036f1a4c7e0b3d6598a2f5c8e1b4d7a0396"
TOTP_PLAINTEXT = "JBSWY3DPEHPK3PXP"  # a valid base32 TOTP secret
CHANNEL_PLAINTEXT = "discord://123456789/abc-webhook-token"

USERNAME = "beheerder"
PASSWORD = "supersecret-pass-123"


@pytest.fixture(autouse=True)
def _reset_login_rate() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


def _enc(key: str, info: bytes, plaintext: str) -> str:
    return derive_fernet(key, info).encrypt(plaintext.encode("utf-8")).decode("utf-8")


# ── rotate() core ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_rotate_preserves_totp_and_channel(db_session: AsyncSession) -> None:
    db_session.add(
        AuthUser(
            username="operator",
            password_hash=hash_password("pw"),
            totp_enabled=True,
            totp_secret=_enc(OLD_KEY, TOTP_SECRET_HKDF_INFO, TOTP_PLAINTEXT),
        )
    )
    db_session.add(
        NotificationChannel(
            name="ops",
            target_encrypted=_enc(OLD_KEY, NOTIFICATION_CHANNEL_HKDF_INFO, CHANNEL_PLAINTEXT),
        )
    )
    await db_session.commit()

    result = await rotate(db_session, OLD_KEY, NEW_KEY)
    await db_session.commit()

    assert result.totp_rows == 1
    assert result.channel_rows == 1

    user = (await db_session.execute(select(AuthUser))).scalars().one()
    secret = derive_fernet(NEW_KEY, TOTP_SECRET_HKDF_INFO).decrypt(
        user.totp_secret.encode("utf-8")
    ).decode("utf-8")
    assert secret == TOTP_PLAINTEXT
    # End-to-end: a live authenticator code still verifies against the re-encrypted secret.
    assert verify_totp_step(secret, pyotp.TOTP(secret).now()) is not None
    # The OLD key can no longer read it.
    with pytest.raises(InvalidToken):
        derive_fernet(OLD_KEY, TOTP_SECRET_HKDF_INFO).decrypt(user.totp_secret.encode("utf-8"))

    channel = (await db_session.execute(select(NotificationChannel))).scalars().one()
    assert derive_fernet(NEW_KEY, NOTIFICATION_CHANNEL_HKDF_INFO).decrypt(
        channel.target_encrypted.encode("utf-8")
    ).decode("utf-8") == CHANNEL_PLAINTEXT


@pytest.mark.asyncio
async def test_rotate_raises_on_wrong_old_key(db_session: AsyncSession) -> None:
    db_session.add(
        AuthUser(
            username="operator",
            password_hash=hash_password("pw"),
            totp_enabled=True,
            totp_secret=_enc(OLD_KEY, TOTP_SECRET_HKDF_INFO, TOTP_PLAINTEXT),
        )
    )
    await db_session.commit()
    with pytest.raises(ValueError):
        await rotate(db_session, "a-totally-different-old-key-000000000000", NEW_KEY)


@pytest.mark.asyncio
async def test_rotate_no_rows_is_a_noop(db_session: AsyncSession) -> None:
    result = await rotate(db_session, OLD_KEY, NEW_KEY)
    assert result.totp_rows == 0
    assert result.channel_rows == 0


# ── login decrypt guard (auth.py) ─────────────────────────────────────────────


async def _setup(client: AsyncClient) -> list[str]:
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    secret = resp.json()["secret"]
    resp = await client.post(
        "/api/v1/auth/setup/confirm",
        json={"username": USERNAME, "password": PASSWORD, "code": pyotp.TOTP(secret).now()},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["recovery_codes"]


async def _corrupt_totp_secret(db_session: AsyncSession) -> None:
    """Simulate a SECRET_KEY rotated without re-encryption: store a value the active key can't read."""
    user = (await db_session.execute(select(AuthUser))).scalars().one()
    user.totp_secret = _enc("some-other-key-that-is-not-the-active-one-123456", TOTP_SECRET_HKDF_INFO, TOTP_PLAINTEXT)
    await db_session.commit()


@pytest.mark.asyncio
async def test_login_totp_undecryptable_secret_returns_clean_500(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _setup(client)
    client.cookies.clear()
    await _corrupt_totp_secret(db_session)

    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200
    challenge = resp.json()["challenge"]

    resp = await client.post(
        "/api/v1/auth/login/totp", json={"challenge": challenge, "code": "123456"}
    )
    assert resp.status_code == 500
    assert "temporarily unavailable" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_recovery_code_still_works_when_secret_undecryptable(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    recovery = await _setup(client)
    client.cookies.clear()
    await _corrupt_totp_secret(db_session)

    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    challenge = resp.json()["challenge"]
    # No `code` submitted → the decrypt is skipped entirely; the Argon2 recovery path still works.
    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": challenge, "recovery_code": recovery[0]},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["username"] == USERNAME


@pytest.mark.asyncio
@pytest.mark.parametrize("stored_under", ["its own key", "the TOTP secret's key"])
async def test_rotate_keeps_the_simplefin_access_readable(db_session: AsyncSession, stored_under: str) -> None:
    """The SimpleFIN access URL is a bank secret (#1795): a rotation that left it under the old key
    would lose the connection, and the setup token cannot be claimed twice. It has a key of its own
    since #1998; one stored before, under the TOTP secret's, comes out of the rotation under its own."""
    from app.core.key_rotation import SIMPLEFIN_ACCESS_KEY
    from app.core.security import SIMPLEFIN_ACCESS_HKDF_INFO
    from app.models.app_setting import AppSetting
    from app.services.simplefin_sync import ACCESS_KEY

    assert SIMPLEFIN_ACCESS_KEY == ACCESS_KEY
    access = "https://user:pass@bridge.example/simplefin"
    info = SIMPLEFIN_ACCESS_HKDF_INFO if stored_under == "its own key" else TOTP_SECRET_HKDF_INFO
    db_session.add(AppSetting(key=ACCESS_KEY, value=_enc(OLD_KEY, info, access)))
    await db_session.commit()

    result = await rotate(db_session, OLD_KEY, NEW_KEY)
    await db_session.commit()

    assert result.simplefin_rows == 1
    stored = await db_session.get(AppSetting, ACCESS_KEY)
    assert stored is not None
    assert derive_fernet(NEW_KEY, SIMPLEFIN_ACCESS_HKDF_INFO).decrypt(stored.value.encode()).decode() == access
    with pytest.raises(InvalidToken):
        derive_fernet(NEW_KEY, TOTP_SECRET_HKDF_INFO).decrypt(stored.value.encode())


@pytest.mark.asyncio
async def test_rotate_refuses_a_simplefin_access_the_old_key_cannot_read(db_session: AsyncSession) -> None:
    """Neither key the access may be under reads it: the rotation stops before its commit."""
    from app.core.security import SIMPLEFIN_ACCESS_HKDF_INFO
    from app.models.app_setting import AppSetting
    from app.services.simplefin_sync import ACCESS_KEY

    db_session.add(AppSetting(key=ACCESS_KEY, value=_enc(NEW_KEY, SIMPLEFIN_ACCESS_HKDF_INFO, "https://u:p@x/s")))
    await db_session.commit()
    with pytest.raises(ValueError, match="SimpleFIN access"):
        await rotate(db_session, OLD_KEY, NEW_KEY)


@pytest.mark.asyncio
async def test_rotate_keeps_the_waitlist_key_so_an_unsubscribed_address_stays_known(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2080, the owner's answer 1a: the waitlist's key lives sealed in the database. A rotation
    that left it under the old key would make every fingerprint unreadable, and an address that
    unsubscribed could be added again; it comes out of the rotation the same key, sealed anew."""
    from app.core.config import get_settings
    from app.models.app_setting import AppSetting
    from app.services import waitlist_key

    monkeypatch.setattr(get_settings(), "SECRET_KEY", OLD_KEY)
    key = await waitlist_key.ensure_key(db_session)
    before = waitlist_key.fingerprint(key, "left@example.com")

    result = await rotate(db_session, OLD_KEY, NEW_KEY)
    await db_session.commit()

    assert result.waitlist_rows == 1
    monkeypatch.setattr(get_settings(), "SECRET_KEY", NEW_KEY)
    db_session.expire_all()
    after = await waitlist_key.load_key(db_session)
    assert after == key and waitlist_key.fingerprint(after, "left@example.com") == before
    stored = await db_session.get(AppSetting, waitlist_key.KEY_SETTING)
    assert stored is not None
    with pytest.raises(InvalidToken):
        derive_fernet(OLD_KEY, waitlist_key.KEY_HKDF_INFO).decrypt(stored.value.encode())


@pytest.mark.asyncio
async def test_rotate_refuses_a_waitlist_key_the_old_key_cannot_read(db_session: AsyncSession) -> None:
    from app.models.app_setting import AppSetting
    from app.services import waitlist_key

    db_session.add(AppSetting(key=waitlist_key.KEY_SETTING, value=_enc(NEW_KEY, waitlist_key.KEY_HKDF_INFO, "x")))
    await db_session.commit()
    with pytest.raises(ValueError, match="waitlist key"):
        await rotate(db_session, OLD_KEY, NEW_KEY)


@pytest.mark.asyncio
async def test_a_restore_s_rotation_clears_and_names_what_does_not_open(db_session: AsyncSession) -> None:
    """#2163, item 6: a recovery restore moves a copy's secrets onto this server's key with this step,
    and one secret under a third key made it refuse the whole ledger. For a restore the step clears
    what does not open and names it; everything else moves as before. A rotation still refuses."""
    from app.core.key_rotation import SIMPLEFIN_ACCESS_KEY
    from app.core.security import SIMPLEFIN_ACCESS_HKDF_INFO
    from app.models.app_setting import AppSetting
    from app.services.waitlist_key import KEY_HKDF_INFO, KEY_SETTING

    third = "7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a7a"
    db_session.add(
        AuthUser(
            username="operator", password_hash=hash_password("pw"), totp_enabled=True,
            totp_secret=_enc(third, TOTP_SECRET_HKDF_INFO, TOTP_PLAINTEXT),
        )
    )
    kept = NotificationChannel(name="ops", target_encrypted=_enc(OLD_KEY, NOTIFICATION_CHANNEL_HKDF_INFO, CHANNEL_PLAINTEXT))
    stray = NotificationChannel(name="stray", target_encrypted=_enc(third, NOTIFICATION_CHANNEL_HKDF_INFO, CHANNEL_PLAINTEXT))
    db_session.add_all([kept, stray])
    db_session.add(AppSetting(key=SIMPLEFIN_ACCESS_KEY, value=_enc(third, SIMPLEFIN_ACCESS_HKDF_INFO, "https://u:p@x/s")))
    db_session.add(AppSetting(key=KEY_SETTING, value=_enc(third, KEY_HKDF_INFO, "a waitlist key")))
    await db_session.commit()

    with pytest.raises(ValueError):
        await rotate(db_session, OLD_KEY, NEW_KEY)
    await db_session.rollback()

    result = await rotate(db_session, OLD_KEY, NEW_KEY, clear_unopened=True)
    await db_session.commit()

    assert result.cleared == (
        "the authenticator's secret",
        f"the target of notification channel {stray.id}",
        "the SimpleFIN access",
        "the waitlist's key",
    )
    assert result.channel_rows == 1
    assert (await db_session.execute(select(AuthUser))).scalars().one().totp_secret is None
    await db_session.refresh(stray)
    await db_session.refresh(kept)
    assert (stray.target_encrypted, stray.is_active) == ("", False)
    assert derive_fernet(NEW_KEY, NOTIFICATION_CHANNEL_HKDF_INFO).decrypt(kept.target_encrypted.encode()).decode() == CHANNEL_PLAINTEXT
    assert await db_session.get(AppSetting, SIMPLEFIN_ACCESS_KEY) is None
    assert await db_session.get(AppSetting, KEY_SETTING) is None
