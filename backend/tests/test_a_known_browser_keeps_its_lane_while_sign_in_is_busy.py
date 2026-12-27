"""A browser that signed in before keeps password sign-in while the installation's brake refuses (SEC-AUTH-1).

The installation-wide bound answers every password sign-in 429 for as long as a distributed attack
keeps the turns booked, the owner's too. A completed sign-in now leaves a signed device token in the
browser (`__Host-balance_device` over https, `balance_device` over plain http); a sign-in that brings
a valid one takes no turn, adds nothing to the installation's count, and meets a small limit of its
own instead. A token with a wrong signature, of another shape, past its expiry or of an older
password counts as no token.
"""
from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DEVICE_COOKIE_NAME, SECURE_DEVICE_COOKIE_NAME, SESSION_COOKIE_NAME
from app.api.v1.endpoints import auth as auth_endpoints
from app.core import security
from app.core.config import get_settings
from app.main import app
from app.models.auth import AuthUser
from app.services import password_reset_service
from tests.conftest import TestAsyncSessionLocal
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

pytestmark = pytest.mark.asyncio

WRONG = "wrong-wrong-wrong"
NEW_PASSWORD = "a-brand-new-long-password-2832"


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()


def _busy() -> None:
    """The brake past its cap: every sign-in without a lane is answered 429 at once."""
    now = auth_endpoints.time.monotonic()
    auth_endpoints._installation_failures[:] = [get_settings().LOGIN_MAX_FAILED_ATTEMPTS + 10, now]
    auth_endpoints._next_turn[0] = now + 3600


async def _password_step(client: AsyncClient, password: str = PASSWORD, address: str = "203.0.113.5") -> int:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": USERNAME, "password": password},
        headers={"X-Forwarded-For": address},
    )
    return resp.status_code


async def _signed_in_browser(client: AsyncClient) -> list[str]:
    """Setup, then one completed sign-in, which leaves the device token; the session is dropped."""
    _, recovery = await _complete_setup(client)
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": resp.json()["challenge"], "recovery_code": recovery[0]},
    )
    assert resp.status_code == 200, resp.text
    assert client.cookies.get(DEVICE_COOKIE_NAME), "no device token after the sign-in"
    client.cookies.delete(SESSION_COOKIE_NAME)
    auth_endpoints._start_the_installation_count_again()
    return recovery[1:]


async def test_a_known_browser_signs_in_while_the_brake_refuses_every_other(client: AsyncClient) -> None:
    recovery = await _signed_in_browser(client)
    _busy()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as stranger:
        assert await _password_step(stranger) == 429
    turn = list(auth_endpoints._next_turn)

    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    assert auth_endpoints._next_turn == turn, "the lane took a turn"
    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": resp.json()["challenge"], "recovery_code": recovery[0]},
    )
    assert resp.status_code == 200, resp.text


async def test_a_wrong_password_in_the_lane_adds_nothing_to_the_installations_count(
    client: AsyncClient,
) -> None:
    await _signed_in_browser(client)
    _busy()
    count = auth_endpoints._installation_failures[0]
    assert await _password_step(client, WRONG) == 401
    assert auth_endpoints._installation_failures[0] == count


@pytest.mark.parametrize("kind", ["forged", "expired", "a challenge", "an older password"])
async def test_a_token_that_does_not_verify_gets_no_lane(
    kind: str, client: AsyncClient,
) -> None:
    await _signed_in_browser(client)
    real = client.cookies[DEVICE_COOKIE_NAME]
    async with TestAsyncSessionLocal() as db:
        user = (await db.execute(select(AuthUser))).scalar_one()
        stamp = security.credential_stamp(user.password_hash)
        user_id = user.id
    token = {
        "forged": real[:-1] + ("0" if real[-1] != "0" else "1"),
        "expired": auth_endpoints._sign_device_token(user_id, stamp, ttl_seconds=-1),
        "a challenge": security.sign_login_challenge(user_id, stamp),
        "an older password": auth_endpoints._sign_device_token(
            user_id, security.credential_stamp("an-older-hash"), ttl_seconds=3600
        ),
    }[kind]
    client.cookies.set(DEVICE_COOKIE_NAME, token)
    _busy()
    assert await _password_step(client) == 429


async def test_the_lane_has_its_own_small_limit(client: AsyncClient) -> None:
    await _signed_in_browser(client)
    _busy()
    answers = [
        await _password_step(client, address=f"203.0.113.{n + 10}")
        for n in range(auth_endpoints._DEVICE_LANE_MAX + 1)
    ]
    assert answers == [200] * auth_endpoints._DEVICE_LANE_MAX + [429], answers


async def test_a_full_lane_takes_turns_like_any_browser_and_is_not_refused_when_nothing_is_braked(
    client: AsyncClient,
) -> None:
    await _signed_in_browser(client)
    answers = [
        await _password_step(client, address=f"203.0.113.{n + 10}")
        for n in range(auth_endpoints._DEVICE_LANE_MAX + 2)
    ]
    assert answers == [200] * (auth_endpoints._DEVICE_LANE_MAX + 2), answers


async def test_a_reset_link_leaves_a_lane_for_the_new_password(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The reset takes the passkeys and moves the stamp; the browser that proved the link and the
    second factor gets a lane, or the owner would loop between the reset and a busy sign-in."""
    _, recovery = await _complete_setup(client)
    client.cookies.clear()
    minted = await password_reset_service.issue(db_session, "password")
    assert minted is not None
    await db_session.commit()
    resp = await client.post(
        "/api/v1/auth/password-reset",
        json={"token": minted[0], "new_password": NEW_PASSWORD, "recovery_code": recovery[0]},
    )
    assert resp.status_code == 204, resp.text
    assert client.cookies.get(DEVICE_COOKIE_NAME)
    _busy()
    resp = await client.post(
        "/api/v1/auth/login", json={"username": USERNAME, "password": NEW_PASSWORD}
    )
    assert resp.status_code == 200, resp.text


async def test_over_https_the_device_token_is_a_host_cookie(client: AsyncClient) -> None:
    _, recovery = await _complete_setup(client)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as device:
        resp = await device.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
        assert resp.status_code == 200, resp.text
        resp = await device.post(
            "/api/v1/auth/login/totp",
            json={"challenge": resp.json()["challenge"], "recovery_code": recovery[0]},
        )
        assert resp.status_code == 200, resp.text
        lines = [
            line for line in resp.headers.get_list("set-cookie")
            if line.startswith(f"{SECURE_DEVICE_COOKIE_NAME}=")
        ]
        assert len(lines) == 1, resp.headers.get_list("set-cookie")
        attributes = {part.strip().lower() for part in lines[0].split(";")[1:]}
        assert {"secure", "httponly", "path=/", "samesite=strict"} <= attributes, lines
        assert not [a for a in attributes if a.startswith("domain")], lines
