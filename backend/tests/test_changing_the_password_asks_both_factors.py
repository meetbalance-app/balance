"""A new password asks the step-up, replaces this session's token and counts its failures (#2014).

Changing the password signs every other device out, removes every passkey, switches every API key
off and replaces the password, and it asked for the password alone, where signing out everywhere
asks the password and the current authenticator code. The session it ran in kept its token, so a
copied cookie of this device went on working after the change, and a wrong current password counted
toward the per-address brake only, never toward the account's lock. Now it asks the two factors
(`_require_step_up`), issues a new session token (`_reissue_session`) and counts every refusal on
the login's counter; a locked account is refused before anything is checked.

And it wrote the new password before it read the session, whose touch commits (#1961, part 3): a
revocation that failed after that left the password changed and the request answered as failed.
The session is read first now, and the password, the revocations, the new token and the audit row
are one commit.
"""
from __future__ import annotations

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SESSION_COOKIE_NAME
from app.api.v1.endpoints import auth as auth_endpoints
from app.core import security
from app.core.config import get_settings
from app.models.api_key import ApiKey
from app.models.auth import AuthSession, AuthUser, AuthWebAuthnCredential, LoginAudit
from app.schemas.api_key import ApiKeyCreate
from app.services import auth_service
from app.services.api_key_service import create_api_key
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

pytestmark = pytest.mark.asyncio

NEW_PASSWORD = "brand-new-pass-2014"
WRONG_PASSWORD = "wrong-password-000"


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}


def _token(client: AsyncClient) -> str:
    token = client.cookies.get(SESSION_COOKIE_NAME)
    assert token
    return str(token)


async def _user(db: AsyncSession) -> AuthUser:
    user = (await db.execute(select(AuthUser))).scalar_one()
    await db.refresh(user)
    return user


async def _session(db: AsyncSession, token: str) -> AuthSession:
    row = (
        await db.execute(
            select(AuthSession).where(AuthSession.token_hash == security.hash_session_token(token))
        )
    ).scalar_one()
    await db.refresh(row)
    return row


async def _events(db: AsyncSession) -> list[tuple[str, bool]]:
    return [(row.event, row.success) for row in (await db.execute(select(LoginAudit))).scalars().all()]


async def _what_a_change_takes(db: AsyncSession) -> AuthSession:
    """A passkey, a working API key and a second signed-in device: all three go with a new password."""
    user = await _user(db)
    db.add(AuthWebAuthnCredential(user_id=user.id, credential_id="cred_2014", credential_public_key=b"\x01"))
    await create_api_key(db, ApiKeyCreate(name="home-assistant", scopes=["read"]))
    _raw, other = await auth_service.create_session(db, user, "192.0.2.7", "phone/1.0")
    await db.commit()
    return other


async def _nothing_changed(db: AsyncSession, client: AsyncClient, token: str, other: AuthSession) -> None:
    assert security.verify_password((await _user(db)).password_hash, PASSWORD)
    assert _token(client) == token
    assert (await _session(db, token)).revoked_at is None
    await db.refresh(other)
    assert other.revoked_at is None
    assert len((await db.execute(select(AuthWebAuthnCredential))).scalars().all()) == 1
    assert [key.is_active for key in (await db.execute(select(ApiKey))).scalars().all()] == [True]
    assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_without_the_code_the_change_is_refused_and_nothing_changes(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _ = await _complete_setup(client)
    other = await _what_a_change_takes(db_session)
    csrf = await _csrf(client)
    token = _token(client)
    refusals = [
        {"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        {"current_password": PASSWORD, "new_password": NEW_PASSWORD, "totp_code": "000000"},
        {"current_password": WRONG_PASSWORD, "new_password": NEW_PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    ]
    for body in refusals:
        resp = await client.post("/api/v1/auth/change-password", json=body, headers=csrf)
        assert resp.status_code in (401, 422), resp.text
        assert SESSION_COOKIE_NAME not in resp.cookies
    await _nothing_changed(db_session, client, token, other)
    assert ("change_password", True) not in await _events(db_session)
    assert ("change_password", False) in await _events(db_session)


async def test_after_the_change_the_old_cookie_no_longer_works(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _ = await _complete_setup(client)
    other = await _what_a_change_takes(db_session)
    csrf = await _csrf(client)
    before = _token(client)
    body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post("/api/v1/auth/change-password", json=body, headers=csrf)
    assert resp.status_code == 204, resp.text

    after = _token(client)
    assert after != before
    assert (await _session(db_session, before)).revoked_at is not None
    assert (await _session(db_session, after)).revoked_at is None
    await db_session.refresh(other)
    assert other.revoked_at is not None
    # The new cookie works and carries the screen's CSRF token; the copy of the old one does not.
    assert await _csrf(client) == csrf
    client.cookies.set(SESSION_COOKIE_NAME, before)
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert security.verify_password((await _user(db_session)).password_hash, NEW_PASSWORD)
    assert ("change_password", True) in await _events(db_session)


async def test_five_wrong_current_passwords_lock_the_account(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    limit = get_settings().LOGIN_MAX_FAILED_ATTEMPTS
    assert limit == 5
    for _ in range(limit):
        body = {"current_password": WRONG_PASSWORD, "new_password": NEW_PASSWORD, "totp_code": "000000"}
        resp = await client.post("/api/v1/auth/change-password", json=body, headers=csrf)
        assert resp.status_code == 401, resp.text
    user = await _user(db_session)
    assert user.failed_attempts == limit
    assert auth_service.is_locked(user)

    # Locked: the right password and the right code are refused as well, and the password stays.
    body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post("/api/v1/auth/change-password", json=body, headers=csrf)
    assert resp.status_code == 423, resp.text
    assert security.verify_password((await _user(db_session)).password_hash, PASSWORD)
    # The lock is the login's own.
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 423, resp.text


async def test_a_wrong_code_counts_toward_the_lock_too(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _complete_setup(client)
    body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD, "totp_code": "000000"}
    resp = await client.post("/api/v1/auth/change-password", json=body, headers=await _csrf(client))
    assert resp.status_code == 401, resp.text
    assert (await _user(db_session)).failed_attempts == 1


async def test_a_failed_revocation_leaves_the_old_password(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1961, part 3: nothing of the change is written unless all of it is."""
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    token = _token(client)

    async def _fails(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("revocation failed")

    monkeypatch.setattr(auth_service, "revoke_all_sessions", _fails)
    body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    with pytest.raises(RuntimeError, match="revocation failed"):
        await client.post("/api/v1/auth/change-password", json=body, headers=csrf)
    # What the request's own database dependency does with an error: roll back what it had not committed.
    await db_session.rollback()

    assert security.verify_password((await _user(db_session)).password_hash, PASSWORD)
    assert not security.verify_password((await _user(db_session)).password_hash, NEW_PASSWORD)
    assert (await _session(db_session, token)).revoked_at is None
    assert ("change_password", True) not in await _events(db_session)


async def test_a_passed_change_clears_the_wrong_attempts_before_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#2114, item 2: the typos before a password change that passes do not stay on the count, as
    the ones before a sign-in that passes do not, or they lock the next sign-in sooner."""
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    for _ in range(2):
        body = {"current_password": WRONG_PASSWORD, "new_password": NEW_PASSWORD, "totp_code": "000000"}
        resp = await client.post("/api/v1/auth/change-password", json=body, headers=csrf)
        assert resp.status_code == 401, resp.text
    assert (await _user(db_session)).failed_attempts == 2

    body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post("/api/v1/auth/change-password", json=body, headers=csrf)
    assert resp.status_code == 204, resp.text
    user = await _user(db_session)
    assert user.failed_attempts == 0
    assert user.locked_until is None
