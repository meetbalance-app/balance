"""After a new second factor, the offer signs out the other devices only (#2123, ASVS V7.4.3).

The owner's decision of 5 October 2026, on #2028: a separate act, "Sign out other devices". The
screens that add a passkey or a new authenticator offered "Sign out everywhere" (`POST /logout-all`)
under their note, and that act also signed this device out, deleted every passkey (the one just
added among them) and switched every API key off, so taking the offer undid what the reader had
just done. `POST /auth/logout-others` ends every session but the one that asks and leaves the
passkeys and the API keys alone. It asks no step-up: it changes no way in, and a session could
already sign each other device out by its id (`DELETE /sessions/{id}`).
"""
from __future__ import annotations

from typing import Any

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.models.api_key import ApiKey
from app.models.auth import AuthSession, AuthUser, AuthWebAuthnCredential
from app.schemas.api_key import ApiKeyCreate
from app.services.api_key_service import authenticate_named_key, create_api_key
from tests.test_auth_flow import PASSWORD, _complete_setup
from tests.test_devices_and_sessions import PHONE_UA, _second_sign_in, _use_cookie

pytestmark = pytest.mark.asyncio

NEW_PASSKEY = "cred-2123-new"


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _csrf(client: AsyncClient) -> dict[str, str]:
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200, me.text
    return {"X-CSRF-Token": me.json()["csrf_token"]}


async def _add_a_passkey(
    client: AsyncClient, secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the routes the screen uses: the step-up, then the verify that stores the row. Only
    the browser's ceremony is stood in for, which a test cannot hold."""

    async def _begin(db: AsyncSession, *, user: AuthUser, rp_id: str, origin: str) -> dict[str, object]:
        return {"challenge_id": "reg-2123", "options": {"challenge": "abc"}}

    async def _finish(
        db: AsyncSession, *, user: AuthUser, challenge_id: str, credential: dict[str, Any]
    ) -> dict[str, object]:
        db.add(
            AuthWebAuthnCredential(
                user_id=user.id, credential_id=credential["id"], credential_public_key=b"\x01"
            )
        )
        await db.flush()
        return {"verified": True, "credential_id": credential["id"]}

    monkeypatch.setattr(auth_endpoints.webauthn_service, "begin_registration", _begin)
    monkeypatch.setattr(auth_endpoints.webauthn_service, "finish_registration", _finish)
    csrf = await _csrf(client)
    resp = await client.post(
        "/api/v1/auth/webauthn/register/options",
        json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
        headers=csrf,
    )
    assert resp.status_code == 200, resp.text
    # The step-up re-issued this session (#1767): one device, one cookie, the new one.
    fresh = resp.cookies.get("balance_session")
    assert fresh
    _use_cookie(client, fresh)
    resp = await client.post(
        "/api/v1/auth/webauthn/register/verify",
        json={"challenge_id": "reg-2123", "credential": {"id": NEW_PASSKEY}},
        headers=csrf,
    )
    assert resp.status_code == 200, resp.text


async def _passkeys(db: AsyncSession) -> list[str]:
    return list((await db.execute(select(AuthWebAuthnCredential.credential_id))).scalars().all())


async def _live_sessions(db: AsyncSession) -> int:
    rows = (await db.execute(select(AuthSession).where(AuthSession.revoked_at.is_(None)))).scalars()
    return len(rows.all())


async def test_the_offer_after_a_new_passkey_keeps_this_device_the_passkey_and_the_keys(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret, recovery = await _complete_setup(client)
    phone = await _second_sign_in(client, recovery[0], PHONE_UA)
    await _add_a_passkey(client, secret, monkeypatch)
    _key, api_key = await create_api_key(db_session, ApiKeyCreate(name="home-assistant", scopes=["read"]))
    await db_session.commit()
    laptop = client.cookies.get("balance_session")
    assert laptop

    resp = await client.post("/api/v1/auth/logout-others", headers=await _csrf(client))
    assert resp.status_code == 204, resp.text

    # This session goes on, and keeps its cookie: nothing asks this browser to clear anything.
    assert "set-cookie" not in resp.headers
    assert "clear-site-data" not in resp.headers
    assert (await client.get("/api/v1/auth/me")).status_code == 200
    # The other session ended.
    _use_cookie(client, phone)
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    _use_cookie(client, laptop)
    assert await _live_sessions(db_session) == 1
    # The passkey just added and the API key are still there and still work.
    db_session.expire_all()
    assert await _passkeys(db_session) == [NEW_PASSKEY]
    assert await authenticate_named_key(db_session, api_key) is not None
    assert [key.is_active for key in (await db_session.execute(select(ApiKey))).scalars()] == [True]


async def test_it_asks_no_step_up_but_a_session_and_its_csrf_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, recovery = await _complete_setup(client)
    await _second_sign_in(client, recovery[0], PHONE_UA)
    laptop = client.cookies.get("balance_session")
    assert laptop

    # Without the CSRF token the gate refuses it, as every write.
    resp = await client.post("/api/v1/auth/logout-others")
    assert resp.status_code == 403, resp.text
    # Without a session there is no "this device" to keep: refused, nothing ended.
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/logout-others")
    assert resp.status_code == 401, resp.text
    assert await _live_sessions(db_session) == 2

    _use_cookie(client, laptop)
    resp = await client.post("/api/v1/auth/logout-others", headers=await _csrf(client))
    assert resp.status_code == 204, resp.text
    assert await _live_sessions(db_session) == 1


async def test_an_api_key_alone_ends_nothing(client: AsyncClient, db_session: AsyncSession) -> None:
    """A named key passes the gate without a cookie, and the route then has no session to keep:
    it must not read that as "keep none" and end every session."""
    _, recovery = await _complete_setup(client)
    await _second_sign_in(client, recovery[0], PHONE_UA)
    _key, api_key = await create_api_key(
        db_session, ApiKeyCreate(name="script", scopes=["read", "write"])
    )
    await db_session.commit()
    client.cookies.clear()

    resp = await client.post("/api/v1/auth/logout-others", headers={"X-API-Key": api_key})
    assert resp.status_code == 401, resp.text
    assert await _live_sessions(db_session) == 2
