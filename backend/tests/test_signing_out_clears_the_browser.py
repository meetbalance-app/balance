"""Every sign-out that ends this browser's session asks the browser to clear its copies (#1778).

`POST /auth/logout` answers with `Clear-Site-Data: "cache", "storage"` since #1763. Three ways out
did not: signing out everywhere, which ends this device's session too; signing this device out
from the list of devices, which deleted its cookie, so the sign-out after it carried none; and
signing out with a session that has already ended — revoked from another device, or expired —
which the gate answered 401 before the route was reached. All three now answer with the same
header; signing another device out from the list does not clear this one. What does not change: a
refused step-up and a live session without its CSRF token end nothing and ask for no clearing, and
a request that carries no session cookie at all — one another site can send — gets no header either.
"""
from __future__ import annotations

from datetime import timedelta

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SECURE_SESSION_COOKIE_NAME, SESSION_COOKIE_NAME
from app.api.v1.endpoints import auth as auth_endpoints
from app.models.auth import AuthSession
from app.services import auth_service
from tests.test_auth_flow import PASSWORD, _complete_setup
from tests.test_devices_and_sessions import PHONE_UA, _second_sign_in

pytestmark = pytest.mark.asyncio

CLEAR_SITE_DATA = '"cache", "storage"'


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}


async def _live_sessions(db: AsyncSession) -> int:
    now = auth_service._utcnow()
    rows = (await db.execute(select(AuthSession))).scalars().all()
    return sum(1 for r in rows if r.revoked_at is None and r.expires_at > now and r.idle_expires_at > now)


async def test_signing_out_everywhere_clears_this_browser(client: AsyncClient) -> None:
    secret, _ = await _complete_setup(client)
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post("/api/v1/auth/logout-all", json=body, headers=await _csrf(client))
    assert resp.status_code == 204, resp.text
    assert resp.headers.get("clear-site-data") == CLEAR_SITE_DATA


async def test_a_refused_sign_out_everywhere_clears_nothing(client: AsyncClient) -> None:
    await _complete_setup(client)
    body = {"current_password": PASSWORD, "totp_code": "000000"}
    resp = await client.post("/api/v1/auth/logout-all", json=body, headers=await _csrf(client))
    assert resp.status_code == 401, resp.text
    assert "clear-site-data" not in resp.headers


@pytest.mark.parametrize(
    "ended",
    [
        {"revoked_at": auth_service._utcnow() - timedelta(minutes=1)},
        {"idle_expires_at": auth_service._utcnow() - timedelta(minutes=1)},
        {"expires_at": auth_service._utcnow() - timedelta(minutes=1)},
    ],
    ids=["revoked", "idle", "expired"],
)
async def test_signing_out_with_an_ended_session_clears_this_browser(
    client: AsyncClient, db_session: AsyncSession, ended: dict[str, object]
) -> None:
    await _complete_setup(client)
    csrf = await _csrf(client)
    await db_session.execute(update(AuthSession).values(**ended))
    await db_session.commit()
    assert (await client.get("/api/v1/auth/me")).status_code == 401

    # The screen that is still open sends what it holds: the cookie and the CSRF token it read.
    resp = await client.post("/api/v1/auth/logout", headers=csrf)

    assert resp.status_code == 204, resp.text
    assert resp.headers.get("clear-site-data") == CLEAR_SITE_DATA
    assert SESSION_COOKIE_NAME not in client.cookies


async def test_a_live_session_without_its_csrf_token_is_not_ended(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _complete_setup(client)
    resp = await client.post("/api/v1/auth/logout")
    assert resp.status_code == 403, resp.text
    assert "clear-site-data" not in resp.headers
    assert await _live_sessions(db_session) == 1
    assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_a_request_without_a_session_cookie_is_asked_to_clear_nothing(
    client: AsyncClient,
) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/logout")
    assert resp.status_code == 204, resp.text
    assert "clear-site-data" not in resp.headers


async def test_signing_this_device_out_from_the_list_clears_this_browser(client: AsyncClient) -> None:
    _, recovery = await _complete_setup(client)
    await _second_sign_in(client, recovery[0], PHONE_UA)
    csrf = await _csrf(client)
    rows = (await client.get("/api/v1/auth/sessions")).json()
    this_one = next(row["id"] for row in rows if row["current"])

    resp = await client.delete(f"/api/v1/auth/sessions/{this_one}", headers=csrf)

    assert resp.status_code == 204, resp.text
    assert resp.headers.get("clear-site-data") == CLEAR_SITE_DATA
    # The jar holds the cookie `_second_sign_in` put back, without a domain; the answer deletes it
    # under both names, the `__Host-` one with the `Secure` its deletion needs (SEC-AUTH-3).
    deleted = resp.headers.get_list("set-cookie")
    assert [c for c in deleted if c.startswith(f'{SESSION_COOKIE_NAME}=""; ')], deleted
    host = [c for c in deleted if c.startswith(f'{SECURE_SESSION_COOKIE_NAME}=""; ')]
    assert host and "Secure" in host[0] and "Path=/" in host[0] and "Domain" not in host[0], deleted
    assert "Max-Age=0" in resp.headers["set-cookie"]


async def test_signing_another_device_out_from_the_list_clears_nothing_here(
    client: AsyncClient,
) -> None:
    _, recovery = await _complete_setup(client)
    await _second_sign_in(client, recovery[0], PHONE_UA)
    csrf = await _csrf(client)
    rows = (await client.get("/api/v1/auth/sessions")).json()
    phone = next(row["id"] for row in rows if not row["current"])

    resp = await client.delete(f"/api/v1/auth/sessions/{phone}", headers=csrf)

    assert resp.status_code == 204, resp.text
    assert "clear-site-data" not in resp.headers
    assert (await client.get("/api/v1/auth/me")).status_code == 200
