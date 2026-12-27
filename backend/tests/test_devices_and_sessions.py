"""Devices and sessions: which devices are signed in, sign one out, sign out everywhere (#1087).

WHAT THIS PINS. The app could end the current session and, on a password change, every other
one; the help promised "end all sessions at once" and no button did it, and no screen said which
devices were signed in. Her answer of 20 September 2026: a devices list gets a security panel in
the settings, "sign out everywhere" lives there with a confirmation that says "this device too",
and the account menu keeps a route to the panel. `AuthSession` already holds everything a row
needs -- created, last seen, address, user agent -- so nothing migrated.

THE ROUTES LIVE IN `endpoints/auth.py`, a STOP path, and landed by applyscript on the same
commit as this file; until then these tests carried a strict xfail under one name.
"""
from __future__ import annotations

from datetime import timedelta

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api.v1.endpoints import auth as auth_endpoints
from app.models.auth import AuthSession
from app.services.auth_service import _utcnow
from app.services.session_device import describe_user_agent
from tests.conftest import TestAsyncSessionLocal
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    """The rate limiter and the spent-challenge set are module-level, and outlive a test.
    `test_auth_flow` resets the same three; an import does not bring its fixture along."""
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()

# APPLY-1087 LANDED THE TWO ROUTES on this commit. Until then this name was a strict xfail and the
# tests below were the contract; now it passes them through and they are the permanent test.
until_applyscript_1087 = pytest.mark.asyncio

PHONE_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.0 Mobile/15E148 Safari/604.1"


def _use_cookie(client: AsyncClient, value: str) -> None:
    """Be one device: the jar holds one session cookie, this one. A `set` beside the one the server
    set leaves two cookies of one name in the jar, and httpx refuses to pick."""
    client.cookies.clear()
    client.cookies.set("balance_session", value)


async def _second_sign_in(client: AsyncClient, recovery_code: str, user_agent: str) -> str:
    """A second device signs in: its own session, its own cookie. Returns the cookie value and
    puts the first device's cookie back on the client. With a RECOVERY code, not the TOTP: the
    setup just spent this window's code and a code is single-use (`test_totp_code_is_single_use`)."""
    first = client.cookies.get("balance_session")
    assert first
    # The other device brings no cookie: a sign-in ends the session its request brings (#1767).
    client.cookies.clear()
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": USERNAME, "password": PASSWORD},
        headers={"User-Agent": user_agent},
    )
    assert resp.status_code == 200, resp.text
    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": resp.json()["challenge"], "recovery_code": recovery_code},
        headers={"User-Agent": user_agent},
    )
    assert resp.status_code == 200, resp.text
    second = client.cookies.get("balance_session")
    assert second and second != first
    _use_cookie(client, first)
    return second


async def _csrf(client: AsyncClient) -> str:
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200, me.text
    return me.json()["csrf_token"]


@until_applyscript_1087
async def test_the_list_names_each_device_and_marks_this_one(client: AsyncClient) -> None:
    _, recovery = await _complete_setup(client)
    await _second_sign_in(client, recovery[0], PHONE_UA)

    resp = await client.get("/api/v1/auth/sessions")
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert len(rows) == 2, "the laptop that set up and the phone that signed in after it"
    assert [row["current"] for row in rows].count(True) == 1
    phone = next(row for row in rows if not row["current"])
    assert phone["device"] == "Safari on iPhone"
    assert phone["user_agent"] == PHONE_UA
    assert phone["created_at"] and phone["last_seen_at"]
    assert "token_hash" not in phone and "csrf_token" not in phone, (
        "the secret and the per-session token are the server's, never the screen's"
    )
    assert rows[0]["created_at"] >= rows[1]["created_at"], "newest first"


@until_applyscript_1087
async def test_a_revoked_or_expired_session_is_not_a_device(client: AsyncClient) -> None:
    """A device that is already out has nothing to sign out of, so the list leaves it out."""
    _, recovery = await _complete_setup(client)
    await _second_sign_in(client, recovery[0], PHONE_UA)
    async with TestAsyncSessionLocal() as session:
        phone = (
            (await session.execute(select(AuthSession).where(AuthSession.user_agent == PHONE_UA)))
            .scalars()
            .one()
        )
        phone.expires_at = _utcnow() - timedelta(minutes=1)
        await session.commit()

    resp = await client.get("/api/v1/auth/sessions")
    assert [row["current"] for row in resp.json()] == [True]


@until_applyscript_1087
async def test_one_device_is_signed_out_and_this_one_stays(client: AsyncClient) -> None:
    _, recovery = await _complete_setup(client)
    phone_cookie = await _second_sign_in(client, recovery[0], PHONE_UA)
    csrf = await _csrf(client)
    rows = (await client.get("/api/v1/auth/sessions")).json()
    phone_id = next(row["id"] for row in rows if not row["current"])

    resp = await client.delete(f"/api/v1/auth/sessions/{phone_id}", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 204, resp.text

    # This device is still in; the phone is out.
    assert (await client.get("/api/v1/auth/me")).status_code == 200
    assert [row["current"] for row in (await client.get("/api/v1/auth/sessions")).json()] == [True]
    laptop_cookie = client.cookies.get("balance_session")
    assert laptop_cookie
    _use_cookie(client, phone_cookie)
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    _use_cookie(client, laptop_cookie)

    # Gone is gone: the same id again is a 404, the route's own.
    resp = await client.delete(f"/api/v1/auth/sessions/{phone_id}", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Session not found."


@until_applyscript_1087
async def test_signing_this_device_out_by_id_is_a_logout(client: AsyncClient) -> None:
    await _complete_setup(client)
    csrf = await _csrf(client)
    me_id = next(row["id"] for row in (await client.get("/api/v1/auth/sessions")).json() if row["current"])

    resp = await client.delete(f"/api/v1/auth/sessions/{me_id}", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 204, resp.text
    assert (await client.get("/api/v1/auth/me")).status_code == 401


@until_applyscript_1087
async def test_the_list_is_behind_the_session(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/auth/sessions")
    assert resp.status_code == 401


async def test_sign_out_everywhere_ends_this_device_too(client: AsyncClient) -> None:
    """The route existed before #1087 with no button; her dialog says the one thing the reader
    does not expect -- this device too -- and this is that sentence, measured. No marker: the
    route is old."""
    secret, recovery = await _complete_setup(client)
    phone_cookie = await _second_sign_in(client, recovery[0], PHONE_UA)
    csrf = await _csrf(client)

    # Behind the step-up since #1759: the password and the current code.
    step_up = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post("/api/v1/auth/logout-all", json=step_up, headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 204, resp.text
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    _use_cookie(client, phone_cookie)
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_a_device_is_named_by_what_its_user_agent_says() -> None:
    """The small reading, and where it stops: family and platform, never a model."""
    assert describe_user_agent(PHONE_UA) == "Safari on iPhone"
    assert (
        describe_user_agent(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0"
        )
        == "Edge on Windows"
    )
    assert (
        describe_user_agent(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Safari/605.1.15"
        )
        == "Safari on Mac"
    )
    assert (
        describe_user_agent("Mozilla/5.0 (X11; Linux x86_64; rv:131.0) Gecko/20100101 Firefox/131.0")
        == "Firefox on Linux"
    )
    assert describe_user_agent("curl/8.9.1") is None
    assert describe_user_agent(None) is None
