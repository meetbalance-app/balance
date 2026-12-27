"""Named API keys go with the sessions, and a new one is a step-up in a signed-in session (#1584).

The owner's decision of 26 September 2026 ("build your advice"): a named key signs in on its own —
no password, no code — and it outlived "sign out everywhere" and a new password, which took the
sessions and the passkeys (#1353) and left every key working. An open session alone could make one,
so could the machine token and an admin key, and nothing was written down. Now both switch every
key off, a key is made only in a signed-in session and after the password and the current code, as
a passkey is, and making, refusing and deleting a key are audited.
"""
from __future__ import annotations

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from app.models.api_key import ApiKey
from app.models.auth import LoginAudit
from app.schemas.api_key import ApiKeyCreate
from app.services.api_key_service import authenticate_named_key, create_api_key
from tests.test_auth_flow import _confirm_setup

USERNAME = "beheerder"
PASSWORD = "supersecret-pass-123"
MACHINE_TOKEN = "m" * 40


@pytest.fixture(autouse=True)
def _reset_login_rate() -> None:
    auth_endpoints._login_history.clear()


async def _setup(client: AsyncClient) -> str:
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    secret = resp.json()["secret"]
    resp = await _confirm_setup(client, secret)
    assert resp.status_code == 200, resp.text
    return secret


async def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}


async def _events(db: AsyncSession) -> list[tuple[str, bool]]:
    return [(row.event, row.success) for row in (await db.execute(select(LoginAudit))).scalars().all()]


async def _working_key(db: AsyncSession) -> str:
    _key, plaintext = await create_api_key(db, ApiKeyCreate(name="home-assistant", scopes=["read"]))
    assert await authenticate_named_key(db, plaintext) is not None
    return plaintext


async def _key_states(db: AsyncSession) -> list[bool]:
    return [key.is_active for key in (await db.execute(select(ApiKey))).scalars().all()]


async def _create(client: AsyncClient, step_up: dict[str, str]) -> int:
    body = {"name": "home-assistant", "scopes": ["read"], **step_up}
    return (await client.post("/api/v1/apikeys", json=body, headers=await _csrf(client))).status_code


async def test_signing_out_everywhere_switches_every_api_key_off(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret = await _setup(client)
    plaintext = await _working_key(db_session)
    # Behind the step-up since #1759.
    step_up = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post("/api/v1/auth/logout-all", json=step_up, headers=await _csrf(client))
    assert resp.status_code == 204, resp.text
    assert await authenticate_named_key(db_session, plaintext) is None
    # Switched off, not deleted: the list keeps the row under its Revoked pill.
    assert await _key_states(db_session) == [False]


async def test_a_new_password_switches_every_api_key_off(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret = await _setup(client)
    plaintext = await _working_key(db_session)
    resp = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now(), "new_password": "another-pass-456789"},
        headers=await _csrf(client),
    )
    assert resp.status_code == 204, resp.text
    assert await authenticate_named_key(db_session, plaintext) is None
    assert await _key_states(db_session) == [False]


async def test_making_a_key_asks_for_the_password_and_a_code(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An open session alone used to be enough: whoever sat at an unlocked screen could make a key
    and come back through it whenever they liked, past the password and the authenticator both.

    403, not 401: the frontend reads a 401 on this route as an ended session and signs out.
    """
    secret = await _setup(client)
    code = pyotp.TOTP(secret).now()

    assert await _create(client, {}) == 403
    assert await _create(client, {"current_password": "wrong-password-000", "totp_code": code}) == 403
    assert await _create(client, {"current_password": PASSWORD, "totp_code": "000000"}) == 403
    assert ("api_key_create_refused", False) in await _events(db_session)
    assert await _key_states(db_session) == []

    assert await _create(client, {"current_password": PASSWORD, "totp_code": code}) == 201
    assert ("api_key_created", True) in await _events(db_session)
    # The same code a second time: spent, and refused before the name is even looked at.
    assert await _create(client, {"current_password": PASSWORD, "totp_code": code}) == 403


async def test_the_machine_token_makes_no_key(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The machine API_TOKEN cannot answer a step-up, so it makes no key — before setup too, where
    a production install lets nothing else through (the owner's advice on #1584, point 4)."""
    monkeypatch.setattr(get_settings(), "API_TOKEN", MACHINE_TOKEN)
    resp = await client.post(
        "/api/v1/apikeys",
        json={"name": "home-assistant", "scopes": ["read"]},
        headers={"Authorization": f"Bearer {MACHINE_TOKEN}"},
    )
    assert resp.status_code == 403, resp.text
    assert await _key_states(db_session) == []


async def test_a_named_key_makes_no_key(client: AsyncClient, db_session: AsyncSession) -> None:
    """Only a signed-in session makes a key: an admin key cannot, not even with the password and
    the code in the body."""
    secret = await _setup(client)
    _key, admin_key = await create_api_key(
        db_session, ApiKeyCreate(name="admin-script", scopes=["admin"])
    )
    client.cookies.clear()
    body = {
        "name": "second-script",
        "scopes": ["read"],
        "current_password": PASSWORD,
        "totp_code": pyotp.TOTP(secret).now(),
    }
    resp = await client.post("/api/v1/apikeys", json=body, headers={"X-API-Key": admin_key})
    assert resp.status_code == 403, resp.text
    assert await _key_states(db_session) == [True]


async def test_deleting_a_key_is_written_down(client: AsyncClient, db_session: AsyncSession) -> None:
    await _setup(client)
    await _working_key(db_session)
    key_id = (await db_session.execute(select(ApiKey.id))).scalar_one()
    resp = await client.delete(f"/api/v1/apikeys/{key_id}", headers=await _csrf(client))
    assert resp.status_code == 204, resp.text
    assert ("api_key_deleted", True) in await _events(db_session)


async def test_before_setup_there_is_no_one_to_ask_and_the_key_is_still_written_down(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    resp = await client.post("/api/v1/apikeys", json={"name": "home-assistant", "scopes": ["read"]})
    assert resp.status_code == 201, resp.text
    assert ("api_key_created", True) in await _events(db_session)
