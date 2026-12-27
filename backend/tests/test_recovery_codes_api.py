"""How many recovery codes are left, and a new set from the app (#1068).

Owner's decision of 19 September 2026, form B. The count is what a reader checks on the day the
phone is gone, so it is a count and never the codes; a new set costs the password AND the current
authenticator code, the old set stops working at once, and the new codes are shown once. A wrong
password or a wrong code is refused before anything is replaced.
"""

from __future__ import annotations

import pyotp
import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import auth as auth_endpoints
from tests.test_auth_flow import _confirm_setup

USERNAME = "beheerder"
PASSWORD = "supersecret-pass-123"

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_login_rate() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _setup(client: AsyncClient) -> tuple[str, list[str]]:
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    secret = resp.json()["secret"]
    resp = await _confirm_setup(client, secret)
    assert resp.status_code == 200, resp.text
    return secret, resp.json()["recovery_codes"]


async def _csrf(client: AsyncClient) -> dict[str, str]:
    """The session's CSRF token, which every unsafe method needs (the setup confirmation logged us in)."""
    return {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}


async def _regenerate(client: AsyncClient, password: str, code: str) -> object:
    return await client.post(
        "/api/v1/auth/recovery-codes/regenerate",
        json={"current_password": password, "totp_code": code},
        headers=await _csrf(client),
    )


async def _login_with_recovery_code(client: AsyncClient, code: str) -> int:
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    challenge = resp.json()["challenge"]
    resp = await client.post("/api/v1/auth/login/totp", json={"challenge": challenge, "recovery_code": code})
    return resp.status_code


async def test_the_count_says_how_many_are_left_and_never_the_codes(client: AsyncClient) -> None:
    _secret, codes = await _setup(client)
    body = (await client.get("/api/v1/auth/recovery-codes")).json()
    assert body == {"remaining": 10, "total": 10}
    assert "recovery_codes" not in body

    assert await _login_with_recovery_code(client, codes[0]) == 200
    body = (await client.get("/api/v1/auth/recovery-codes")).json()
    assert body == {"remaining": 9, "total": 10}


async def test_a_new_set_replaces_the_old_one_and_is_shown_once(client: AsyncClient) -> None:
    secret, old_codes = await _setup(client)
    resp = await _regenerate(client, PASSWORD, pyotp.TOTP(secret).now())
    assert resp.status_code == 200, resp.text
    new_codes = resp.json()["recovery_codes"]
    assert len(new_codes) == 10 and not set(new_codes) & set(old_codes)
    assert (await client.get("/api/v1/auth/recovery-codes")).json() == {"remaining": 10, "total": 10}

    assert await _login_with_recovery_code(client, old_codes[0]) == 401, "the old set stopped working"
    assert await _login_with_recovery_code(client, new_codes[0]) == 200


async def test_a_wrong_password_or_code_replaces_nothing(client: AsyncClient) -> None:
    secret, old_codes = await _setup(client)
    resp = await _regenerate(client, "not it", pyotp.TOTP(secret).now())
    assert resp.status_code == 401
    resp = await _regenerate(client, PASSWORD, "000000")
    assert resp.status_code == 401
    assert await _login_with_recovery_code(client, old_codes[1]) == 200, "the old set still works"


async def test_both_routes_need_a_session(client: AsyncClient) -> None:
    await _setup(client)
    client.cookies.clear()
    assert (await client.get("/api/v1/auth/recovery-codes")).status_code == 401
    resp = await client.post(
        "/api/v1/auth/recovery-codes/regenerate",
        json={"current_password": PASSWORD, "totp_code": "000000"},
    )
    # 401 and nothing else: a 403 is a live session's missing token, which this request has none of
    # (#2013).
    assert resp.status_code == 401
