"""Passkeys go with "sign out everywhere" and a new password; step-ups are braked and audited (#1353).

The owner's decision of 23 September 2026: a passkey signs in on its own, so ending every session or
changing the password must not leave one standing. And change-password answered "Current password
is incorrect" to a session holder as often as asked, unaudited — a password oracle; the step-up
endpoints accepted the same authenticator code twice inside its window.
"""
from __future__ import annotations

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.models.auth import AuthUser, AuthWebAuthnCredential, LoginAudit
from tests.test_auth_flow import _confirm_setup

USERNAME = "beheerder"
PASSWORD = "supersecret-pass-123"

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_login_rate() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _setup(client: AsyncClient, db: AsyncSession) -> str:
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    secret = resp.json()["secret"]
    resp = await _confirm_setup(client, secret)
    assert resp.status_code == 200, resp.text
    user = (await db.execute(select(AuthUser).where(AuthUser.username == USERNAME))).scalar_one()
    db.add(AuthWebAuthnCredential(user_id=user.id, credential_id="cred_1353", credential_public_key=b"\x01", sign_count=1))
    await db.commit()
    return secret


async def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}


async def _passkeys(db: AsyncSession) -> int:
    return len((await db.execute(select(AuthWebAuthnCredential))).scalars().all())


async def _events(db: AsyncSession) -> list[tuple[str, bool]]:
    return [(row.event, row.success) for row in (await db.execute(select(LoginAudit))).scalars().all()]


async def test_signing_out_everywhere_takes_the_passkeys_and_is_written_down(client: AsyncClient, db_session: AsyncSession) -> None:
    secret = await _setup(client, db_session)
    assert await _passkeys(db_session) == 1
    # Behind the step-up since #1759.
    step_up = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post("/api/v1/auth/logout-all", json=step_up, headers=await _csrf(client))
    assert resp.status_code == 204, resp.text
    assert await _passkeys(db_session) == 0
    assert ("logout_all", True) in await _events(db_session)


async def test_a_new_password_takes_the_passkeys(client: AsyncClient, db_session: AsyncSession) -> None:
    secret = await _setup(client, db_session)
    resp = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now(), "new_password": "another-pass-456789"},
        headers=await _csrf(client),
    )
    assert resp.status_code == 204, resp.text
    assert await _passkeys(db_session) == 0


async def test_a_wrong_current_password_is_audited_and_braked(client: AsyncClient, db_session: AsyncSession) -> None:
    await _setup(client, db_session)
    headers = await _csrf(client)
    statuses = []
    for _ in range(auth_endpoints._LOGIN_RATE_LIMIT + 1):
        resp = await client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "wrong-password-000", "totp_code": "000000", "new_password": "another-pass-456789"},
            headers=headers,
        )
        statuses.append(resp.status_code)
    assert statuses[0] == 401
    assert statuses[-1] == 429
    assert ("change_password", False) in await _events(db_session)


async def test_a_step_up_code_works_once(client: AsyncClient, db_session: AsyncSession) -> None:
    secret = await _setup(client, db_session)
    code = pyotp.TOTP(secret).now()
    headers = await _csrf(client)
    first = await client.post("/api/v1/auth/recovery-codes/regenerate", json={"current_password": PASSWORD, "totp_code": code}, headers=headers)
    assert first.status_code == 200, first.text
    again = await client.post("/api/v1/auth/recovery-codes/regenerate", json={"current_password": PASSWORD, "totp_code": code}, headers=headers)
    assert again.status_code == 401


async def _passkey_options(client: AsyncClient, body: dict[str, str]) -> int:
    return (
        await client.post("/api/v1/auth/webauthn/register/options", json=body, headers=await _csrf(client))
    ).status_code


async def test_adding_a_passkey_asks_for_the_password_and_a_code(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A passkey signs in on its own, so adding one is a step-up like a new authenticator (#1353).

    An open session alone used to be enough: whoever sat at an unlocked screen could add their own
    key and come back whenever they liked, past the password and the authenticator both.
    """
    secret = await _setup(client, db_session)

    async def _begin_registration(db: object, *, user: object, rp_id: str, origin: str) -> dict[str, object]:
        return {"challenge_id": "reg-1353", "options": {"challenge": "abc"}}

    monkeypatch.setattr(auth_endpoints.webauthn_service, "begin_registration", _begin_registration)
    code = pyotp.TOTP(secret).now()

    assert await _passkey_options(client, {"current_password": "wrong-password-000", "totp_code": code}) == 401
    assert await _passkey_options(client, {"current_password": PASSWORD, "totp_code": "000000"}) == 401
    assert ("passkey_add_refused", False) in await _events(db_session)
    assert await _passkey_options(client, {"current_password": PASSWORD, "totp_code": code}) == 200
    # The same code a second time: spent.
    assert await _passkey_options(client, {"current_password": PASSWORD, "totp_code": code}) == 401


async def test_adding_a_passkey_without_a_step_up_is_not_heard(client: AsyncClient, db_session: AsyncSession) -> None:
    await _setup(client, db_session)
    resp = await client.post("/api/v1/auth/webauthn/register/options", headers=await _csrf(client))
    assert resp.status_code == 422
