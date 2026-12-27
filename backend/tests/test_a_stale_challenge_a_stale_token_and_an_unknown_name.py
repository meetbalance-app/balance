"""A change voids what was handed out before it, and an unknown name tells nothing (#2015).

Three edges of the sign-in, one test per case:

* The challenge between the password and the code was signed over the user, its expiry and a nonce.
  One issued before a new password or before signing out everywhere stayed good for its 300
  seconds, and with a right code it opened a new session. It now carries a stamp of the password
  hash, which both acts move: a new password replaces the hash, signing out everywhere salts the
  same password anew.
* The token of a new authenticator carried the user, an expiry and the pending secret. An abandoned
  one could still be confirmed after a newer one, from any session and more than once, and the app
  that had just been confirmed stopped. It now carries a stamp of the secret it replaces and one of
  the CSRF token of the session that began it, which a passkey unlock's new session keeps.
* A username that is not the account's was answered at once, about fifty times faster than a wrong
  password, and before the lock. It now waits for the lock like any name and costs one password
  verification, as a wrong password does. Its refusal still does not count toward the lock: a
  visitor without the name cannot lock the account.
"""
from __future__ import annotations

import time
from datetime import UTC, datetime
from types import SimpleNamespace

import pyotp
import pytest
import time_machine
import webauthn
from argon2 import PasswordHasher
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers.structs import CredentialDeviceType

from app.api.deps import SESSION_COOKIE_NAME
from app.api.v1.endpoints import auth as auth_endpoints
from app.core import security
from app.core.config import get_settings
from app.main import app
from app.models.auth import AuthUser
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup
from tests.test_session_rotates_on_auth_events import CREDENTIAL_ID, _add_passkey

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 10, 4, 10, 0, 5, tzinfo=UTC)
NEW_PASSWORD = "brand-new-pass-2015"
BEGIN = "/api/v1/auth/totp/re-enroll/begin"
CONFIRM = "/api/v1/auth/totp/re-enroll/confirm"


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _user(db: AsyncSession) -> AuthUser:
    user = (await db.execute(select(AuthUser))).scalar_one()
    await db.refresh(user)
    return user


async def _csrf(client: AsyncClient) -> dict[str, str]:
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200, me.text
    return {"X-CSRF-Token": me.json()["csrf_token"]}


async def _password_step(client: AsyncClient, password: str = PASSWORD) -> str:
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": password})
    assert resp.status_code == 200, resp.text
    challenge: str = resp.json()["challenge"]
    return challenge


async def _second_step(client: AsyncClient, challenge: str, code: str) -> int:
    resp = await client.post("/api/v1/auth/login/totp", json={"challenge": challenge, "code": code})
    return resp.status_code


def _next_code(secret: str) -> str:
    """The next step's code: inside the window, and newer than the one a step-up just spent."""
    return pyotp.TOTP(secret).at(int(time.time()) + 30)


# ── 1. A challenge from before a new password or signing out everywhere ───────────────────────


async def test_a_challenge_from_before_a_new_password_opens_nothing(client: AsyncClient) -> None:
    with time_machine.travel(NOW, tick=False):
        secret, _ = await _complete_setup(client)
        stale = await _password_step(client)
        body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
        resp = await client.post("/api/v1/auth/change-password", json=body, headers=await _csrf(client))
        assert resp.status_code == 204, resp.text

        assert await _second_step(client, stale, _next_code(secret)) == 401
        # The same code opens a challenge issued under the new password: the old challenge was refused.
        assert await _second_step(client, await _password_step(client, NEW_PASSWORD), _next_code(secret)) == 200


async def test_a_challenge_from_before_signing_out_everywhere_opens_nothing(client: AsyncClient) -> None:
    with time_machine.travel(NOW, tick=False):
        secret, _ = await _complete_setup(client)
        stale = await _password_step(client)
        body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
        resp = await client.post("/api/v1/auth/logout-all", json=body, headers=await _csrf(client))
        assert resp.status_code == 204, resp.text

        assert await _second_step(client, stale, _next_code(secret)) == 401
        # The password is the same one; a challenge issued after the sign-out opens with that code.
        assert await _second_step(client, await _password_step(client), _next_code(secret)) == 200


# ── 2. A new authenticator's token: the secret it replaces, and the session that began it ─────


def _another_device() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _sign_in(device: AsyncClient, recovery_code: str) -> dict[str, str]:
    """The two steps, so the device's cookie is the one the server set; its CSRF header."""
    resp = await device.post(
        "/api/v1/auth/login/totp",
        json={"challenge": await _password_step(device), "recovery_code": recovery_code},
    )
    assert resp.status_code == 200, resp.text
    return {"X-CSRF-Token": resp.json()["csrf_token"]}


async def _begin(client: AsyncClient, csrf: dict[str, str], recovery_code: str) -> tuple[str, str]:
    resp = await client.post(BEGIN, headers=csrf, json={"current_password": PASSWORD, "recovery_code": recovery_code})
    assert resp.status_code == 200, resp.text
    return resp.json()["token"], resp.json()["secret"]


async def _confirm(client: AsyncClient, csrf: dict[str, str], token: str, secret: str) -> int:
    resp = await client.post(CONFIRM, headers=csrf, json={"token": token, "code": pyotp.TOTP(secret).now()})
    return resp.status_code


async def test_an_abandoned_new_authenticator_cannot_replace_a_newer_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, recovery = await _complete_setup(client)
    csrf = await _csrf(client)
    async with _another_device() as other:
        other_csrf = await _sign_in(other, recovery[0])
        abandoned, abandoned_secret = await _begin(client, csrf, recovery[1])
        newer, newer_secret = await _begin(other, other_csrf, recovery[2])
        assert await _confirm(other, other_csrf, newer, newer_secret) == 204

        # Each token is confirmed in the session that began it: only the secret it replaced moved.
        assert await _confirm(client, csrf, abandoned, abandoned_secret) == 401
        assert await _confirm(other, other_csrf, newer, newer_secret) == 401, "played again"
    stored = (await _user(db_session)).totp_secret or ""
    assert security.decrypt_secret(stored) == newer_secret, "the app confirmed last goes on working"


async def test_a_new_authenticator_is_confirmed_in_the_session_that_began_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, recovery = await _complete_setup(client)
    csrf = await _csrf(client)
    async with _another_device() as other:
        other_csrf = await _sign_in(other, recovery[0])
        token, new_secret = await _begin(client, csrf, recovery[1])
        assert await _confirm(other, other_csrf, token, new_secret) == 401
        assert security.decrypt_secret((await _user(db_session)).totp_secret or "") == secret

        assert await _confirm(client, csrf, token, new_secret) == 204
    assert security.decrypt_secret((await _user(db_session)).totp_secret or "") == new_secret


async def test_an_unlock_between_begin_and_confirm_keeps_the_new_authenticator(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A passkey unlock issues a new session token (#1767) and keeps the CSRF token, so the panel
    that is open still confirms: the app lock after five minutes away must not void the new key."""
    _, recovery = await _complete_setup(client)
    await _add_passkey(db_session)
    monkeypatch.setattr(
        webauthn,
        "verify_authentication_response",
        lambda **_: SimpleNamespace(
            new_sign_count=2,
            credential_device_type=CredentialDeviceType.MULTI_DEVICE,
            credential_backed_up=True,
        ),
    )
    csrf = await _csrf(client)
    token, new_secret = await _begin(client, csrf, recovery[0])
    before = client.cookies.get(SESSION_COOKIE_NAME)

    options = await client.post(
        "/api/v1/auth/webauthn/authenticate/options", json={"credential_id": CREDENTIAL_ID}, headers=csrf
    )
    assert options.status_code == 200, options.text
    unlock = await client.post(
        "/api/v1/auth/webauthn/authenticate/verify",
        json={"challenge_id": options.json()["challenge_id"], "credential": {"id": CREDENTIAL_ID}},
        headers=csrf,
    )
    assert unlock.status_code == 200, unlock.text
    assert client.cookies.get(SESSION_COOKIE_NAME) != before, "the unlock issued a new session token"

    assert await _confirm(client, csrf, token, new_secret) == 204
    assert security.decrypt_secret((await _user(db_session)).totp_secret or "") == new_secret


# ── 3. An unknown name: the same verification, and the lock first ─────────────────────────────


@pytest.fixture
def verifications(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every Argon2 verification a request makes, whatever hash it checks against."""
    seen: list[str] = []
    real = PasswordHasher.verify

    def counted(self: PasswordHasher, stored: str | bytes, password: str | bytes) -> bool:
        seen.append("verify")
        return real(self, stored, password)

    monkeypatch.setattr(PasswordHasher, "verify", counted)
    return seen


async def _login(client: AsyncClient, username: str, password: str) -> int:
    resp = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
    return resp.status_code


async def test_an_unknown_name_costs_what_a_wrong_password_costs(
    client: AsyncClient, db_session: AsyncSession, verifications: list[str]
) -> None:
    await _complete_setup(client)
    client.cookies.clear()

    verifications.clear()
    assert await _login(client, "not-the-owner", "a-guess-000") == 401
    assert len(verifications) == 1, "an unknown name is verified like a known one"

    verifications.clear()
    assert await _login(client, USERNAME, "a-guess-000") == 401
    assert len(verifications) == 1

    user = await _user(db_session)
    assert user.failed_attempts == 0, "neither a wrong name nor a wrong password locks (SEC-AUTH-1)"


async def test_a_locked_account_answers_locked_whatever_the_name(
    client: AsyncClient, db_session: AsyncSession, verifications: list[str]
) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    # Wrong codes after the right password lock it; wrong passwords do not (SEC-AUTH-1).
    for _ in range(get_settings().LOGIN_MAX_FAILED_ATTEMPTS):
        auth_endpoints._login_history.clear()  # the per-address rate counts both steps
        assert await _second_step(client, await _password_step(client), "000000") == 401
    assert auth_endpoints.auth_service.is_locked(await _user(db_session))

    auth_endpoints._login_history.clear()
    verifications.clear()
    assert await _login(client, "not-the-owner", PASSWORD) == 423
    assert await _login(client, USERNAME, PASSWORD) == 423
    assert verifications == [], "a lock answers before any password is checked"
