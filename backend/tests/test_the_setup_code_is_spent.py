"""The code that confirms the first authenticator is spent, as a login's code is (#1379).

A code works once: the login and every step-up accept a code only when its 30-second step is newer
than `auth_users.last_totp_step`. The setup confirm checked its code with `verify_totp` and recorded
no step, so the code that finished the setup was still accepted by a sign-in or a step-up inside its
window. The confirm now records the step through `auth_service.spend_totp_step`, forward only and
without refusing, the way the new authenticator's confirm does. The next code works as before.
"""
from __future__ import annotations

import time

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.api.v1.endpoints import auth as auth_endpoints
from app.models.auth import AuthUser
from tests.conftest import TestAsyncSessionLocal
from tests.test_auth_flow import PASSWORD, USERNAME

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _set_up(client: AsyncClient) -> tuple[str, str]:
    """Run the setup wizard; return the secret and the code that confirmed it."""
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    secret = resp.json()["secret"]
    code = pyotp.TOTP(secret).now()
    resp = await client.post(
        "/api/v1/auth/setup/confirm",
        json={"username": USERNAME, "password": PASSWORD, "code": code},
    )
    assert resp.status_code == 200, resp.text
    return secret, code


async def _sign_in(client: AsyncClient, code: str) -> int:
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    resp = await client.post(
        "/api/v1/auth/login/totp", json={"challenge": resp.json()["challenge"], "code": code}
    )
    return resp.status_code


def _next_code(secret: str) -> str:
    return pyotp.TOTP(secret).at(int(time.time()) + 30)


async def test_the_setup_confirm_records_the_step_of_its_code(client: AsyncClient) -> None:
    secret, code = await _set_up(client)
    async with TestAsyncSessionLocal() as session:
        user = (await session.execute(select(AuthUser))).scalars().one()
    assert user.last_totp_step is not None, "the setup confirm recorded no step"
    assert pyotp.TOTP(secret).at(user.last_totp_step * 30) == code


async def test_the_setup_code_is_not_accepted_by_a_sign_in(client: AsyncClient) -> None:
    secret, code = await _set_up(client)
    assert await _sign_in(client, code) == 401
    assert await _sign_in(client, _next_code(secret)) == 200


async def test_the_setup_code_is_not_accepted_by_a_step_up(client: AsyncClient) -> None:
    secret, code = await _set_up(client)
    csrf = (await client.get("/api/v1/auth/me")).json()["csrf_token"]
    resp = await client.post(
        "/api/v1/auth/recovery-codes/regenerate",
        headers={"X-CSRF-Token": csrf},
        json={"current_password": PASSWORD, "totp_code": code},
    )
    assert resp.status_code == 401, resp.text
    resp = await client.post(
        "/api/v1/auth/recovery-codes/regenerate",
        headers={"X-CSRF-Token": csrf},
        json={"current_password": PASSWORD, "totp_code": _next_code(secret)},
    )
    assert resp.status_code == 200, resp.text
