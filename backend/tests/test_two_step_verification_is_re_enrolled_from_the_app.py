"""Two-step verification re-enrolled from the app, not from a script on the server (#1235).

WHAT THIS PINS. Until now a new phone meant `scripts.reset_2fa` on the server, which drops the
whole install back to the setup wizard. The issue's shape: behind the password and the current
code — or a recovery code where the old phone is gone — a new QR or secret; the old secret keeps
working until the first code from the new app is right, so nobody is locked out between scanning
and confirming; the passkeys stay. The pending secret rides in a signed, encrypted token with a
ten-minute life, so nothing is written until the confirm and no column had to be added.

THE CONTRACT IS STRICT. The two routes live in `endpoints/auth.py`, a STOP path, and land by
applyscript; until then those tests carry `xfail(strict=True)` under one name. The token module
is free and measured here without a marker.
"""
from __future__ import annotations

import time
from datetime import UTC, datetime

import pyotp
import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select

from app.api.v1.endpoints import auth as auth_endpoints
from app.core import security
from app.core.pending_totp import sign_pending_totp, verify_pending_totp
from app.models.auth import AuthUser
from tests.conftest import TestAsyncSessionLocal
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

pytestmark = pytest.mark.asyncio

# APPLY-1235 LANDED THE TWO ROUTES on this commit. Until then this name was a strict xfail and the
# tests below were the contract; now it passes them through and they are the permanent test.
until_applyscript_1235 = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def test_the_pending_secret_rides_signed_encrypted_and_short_lived(monkeypatch) -> None:
    token = sign_pending_totp(7, "session", "stamp", "JBSWY3DPEHPK3PXP")
    assert "JBSWY3DPEHPK3PXP" not in token, "the secret never travels in the clear"
    bound = {"user_id": 7, "session_stamp": "session", "stamp": "stamp"}
    assert verify_pending_totp(token, **bound) == "JBSWY3DPEHPK3PXP"
    # Another user, another session, or a secret that has moved since the begin (#2015).
    assert verify_pending_totp(token, user_id=8, session_stamp="session", stamp="stamp") is None
    assert verify_pending_totp(token, user_id=7, session_stamp="other", stamp="stamp") is None
    assert verify_pending_totp(token, user_id=7, session_stamp="session", stamp="moved") is None

    body, signature = token.split(".", 1)
    assert verify_pending_totp(f"{body}.{'0' * len(signature)}", **bound) is None, "a forged signature"
    assert verify_pending_totp("not-a-token", **bound) is None
    assert verify_pending_totp("", **bound) is None

    real_now = security._now_ts()
    monkeypatch.setattr(security, "_now_ts", lambda: real_now + 601)
    assert verify_pending_totp(token, **bound) is None, "ten minutes on, it is worth nothing"


async def _stored_secret() -> str:
    async with TestAsyncSessionLocal() as session:
        user = (await session.execute(select(AuthUser))).scalars().one()
        return security.decrypt_secret(user.totp_secret or "")


async def _csrf(client: AsyncClient) -> str:
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200, me.text
    return me.json()["csrf_token"]


@until_applyscript_1235
async def test_a_new_authenticator_is_confirmed_by_its_first_code_and_the_old_one_stops(client: AsyncClient) -> None:
    old_secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)

    resp = await client.post(
        "/api/v1/auth/totp/re-enroll/begin",
        headers={"X-CSRF-Token": csrf},
        json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(old_secret).now()},
    )
    assert resp.status_code == 200, resp.text
    begun = resp.json()
    assert begun["secret"] != old_secret
    assert begun["provisioning_uri"].startswith("otpauth://totp/")
    assert begun["secret"] in begun["provisioning_uri"]
    # Nothing written yet: the account still opens on the OLD secret.
    assert await _stored_secret() == old_secret

    # A wrong first code changes nothing.
    resp = await client.post(
        "/api/v1/auth/totp/re-enroll/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"token": begun["token"], "code": "000000"},
    )
    assert resp.status_code == 401
    assert await _stored_secret() == old_secret

    resp = await client.post(
        "/api/v1/auth/totp/re-enroll/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"token": begun["token"], "code": pyotp.TOTP(begun["secret"]).now()},
    )
    assert resp.status_code == 204, resp.text
    assert await _stored_secret() == begun["secret"]

    # The new app signs in; the old one does not.
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    challenge = resp.json()["challenge"]
    resp = await client.post(
        "/api/v1/auth/login/totp", json={"challenge": challenge, "code": pyotp.TOTP(old_secret).now()}
    )
    assert resp.status_code == 401, "the old authenticator is gone"
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    challenge = resp.json()["challenge"]
    # The NEXT code: the one that confirmed the new app is spent (#1379).
    next_code = pyotp.TOTP(begun["secret"]).at(int(time.time()) + 30)
    resp = await client.post(
        "/api/v1/auth/login/totp", json={"challenge": challenge, "code": next_code}
    )
    assert resp.status_code == 200, resp.text


@until_applyscript_1235
async def test_the_old_phone_being_gone_a_recovery_code_opens_the_same_route(client: AsyncClient) -> None:
    _, recovery = await _complete_setup(client)
    csrf = await _csrf(client)
    resp = await client.post(
        "/api/v1/auth/totp/re-enroll/begin",
        headers={"X-CSRF-Token": csrf},
        json={"current_password": PASSWORD, "recovery_code": recovery[0]},
    )
    assert resp.status_code == 200, resp.text
    # Spent by its use as the second factor — the same code a second time is refused.
    resp = await client.post(
        "/api/v1/auth/totp/re-enroll/begin",
        headers={"X-CSRF-Token": csrf},
        json={"current_password": PASSWORD, "recovery_code": recovery[0]},
    )
    assert resp.status_code == 401


@until_applyscript_1235
async def test_neither_factor_alone_opens_it(client: AsyncClient) -> None:
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    for body in (
        {"current_password": "wrong-password", "totp_code": pyotp.TOTP(secret).now()},
        {"current_password": PASSWORD, "totp_code": "000000"},
        {"current_password": PASSWORD},
    ):
        resp = await client.post(
            "/api/v1/auth/totp/re-enroll/begin", headers={"X-CSRF-Token": csrf}, json=body
        )
        assert resp.status_code == 401, body


@until_applyscript_1235
async def test_a_token_that_is_not_the_servers_or_not_mine_is_refused(client: AsyncClient) -> None:
    await _complete_setup(client)
    csrf = await _csrf(client)
    foreign = sign_pending_totp(9999, "session", "stamp", "JBSWY3DPEHPK3PXP")
    resp = await client.post(
        "/api/v1/auth/totp/re-enroll/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"token": foreign, "code": pyotp.TOTP("JBSWY3DPEHPK3PXP").now()},
    )
    assert resp.status_code == 401
    resp = await client.post(
        "/api/v1/auth/totp/re-enroll/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"token": "garbage.garbage", "code": "123456"},
    )
    assert resp.status_code == 401


# ── #1379: this route's codes are spent, like every other step-up's ──────────────────────────

NOW = datetime(2026, 9, 26, 10, 0, 5, tzinfo=UTC)
BEGIN = "/api/v1/auth/totp/re-enroll/begin"


async def _second_step(client: AsyncClient, code: str) -> int:
    """Sign in with the password, then ``code``; the status the second step answers."""
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    resp = await client.post(
        "/api/v1/auth/login/totp", json={"challenge": resp.json()["challenge"], "code": code}
    )
    return resp.status_code


async def test_one_code_opens_the_new_authenticator_route_once(client: AsyncClient) -> None:
    """The begin checked its code with `verify_totp`, so one code opened it twice inside its window;
    every other step-up spends its code (`_step_code_ok`), and this one does now too."""
    with time_machine.travel(NOW, tick=False):
        secret, _ = await _complete_setup(client)
        csrf = await _csrf(client)
        body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
        first = await client.post(BEGIN, headers={"X-CSRF-Token": csrf}, json=body)
        assert first.status_code == 200, first.text
        again = await client.post(BEGIN, headers={"X-CSRF-Token": csrf}, json=body)
        assert again.status_code == 401


async def test_the_confirming_code_does_not_sign_in_again(client: AsyncClient) -> None:
    """The confirm cleared `last_totp_step`, reasoning that the new app starts its own count. A step
    counts time, not a secret: the clear let the very code that confirmed the new app sign in again
    inside its window."""
    with time_machine.travel(NOW, tick=False) as clock:
        old_secret, _ = await _complete_setup(client)
        csrf = await _csrf(client)
        resp = await client.post(
            BEGIN,
            headers={"X-CSRF-Token": csrf},
            json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(old_secret).now()},
        )
        assert resp.status_code == 200, resp.text
        begun = resp.json()
        # Confirmed a step after the begin, as scanning a code takes: inside the begin's own step
        # the begin's spend hid whether the confirm spent its code at all (#2013).
        clock.shift(30)
        code = pyotp.TOTP(begun["secret"]).now()
        resp = await client.post(
            "/api/v1/auth/totp/re-enroll/confirm",
            headers={"X-CSRF-Token": csrf},
            json={"token": begun["token"], "code": code},
        )
        assert resp.status_code == 204, resp.text

        client.cookies.clear()
        assert await _second_step(client, code) == 401, "the code that confirmed the app is spent"
        clock.shift(30)
        assert await _second_step(client, pyotp.TOTP(begun["secret"]).now()) == 200
