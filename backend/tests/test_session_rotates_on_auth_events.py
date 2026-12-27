"""The session token changes at every sign-in and every re-confirmation (#1767).

A sign-in revokes the session the request brought with it, if there was one, and issues a new one.
A re-confirmation inside a session — a passkey unlock, or a step-up (the password and the current
authenticator code) — issues a new session token and revokes the one it ran in. The new session
carries the old one's CSRF token, so a screen that is open keeps working. A refused step-up leaves
the session as it was.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pyotp
import pytest
import webauthn
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers.structs import CredentialDeviceType

from app.api.deps import SESSION_COOKIE_NAME
from app.api.v1.endpoints import auth as auth_endpoints
from app.core import security
from app.models.auth import AuthSession, AuthUser, AuthWebAuthnCredential
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

pytestmark = pytest.mark.asyncio

#: base64url-decodable, as a stored credential id must be before it is offered to the browser.
CREDENTIAL_ID = "cred1767"


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


@pytest.fixture
def _verifier_accepts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The signature is not what is measured here: the verifier accepts, as a real one would."""
    monkeypatch.setattr(
        webauthn,
        "verify_authentication_response",
        lambda **_: SimpleNamespace(
            new_sign_count=2,
            credential_device_type=CredentialDeviceType.MULTI_DEVICE,
            credential_backed_up=True,
        ),
    )


def _token(client: AsyncClient) -> str:
    token = client.cookies.get(SESSION_COOKIE_NAME)
    assert token
    return str(token)


async def _session(db: AsyncSession, token: str) -> AuthSession:
    row = (
        await db.execute(
            select(AuthSession).where(AuthSession.token_hash == security.hash_session_token(token))
        )
    ).scalar_one()
    await db.refresh(row)
    return row


async def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}


async def _add_passkey(db: AsyncSession) -> None:
    user = (await db.execute(select(AuthUser))).scalar_one()
    db.add(
        AuthWebAuthnCredential(
            user_id=user.id, credential_id=CREDENTIAL_ID, credential_public_key=b"\x01", sign_count=1
        )
    )
    await db.commit()


async def _replaced(client: AsyncClient, db: AsyncSession, before: str) -> None:
    """The cookie now names a new, live session, and the one the request brought is revoked."""
    after = _token(client)
    assert after != before
    assert (await _session(db, before)).revoked_at is not None
    assert (await _session(db, after)).revoked_at is None
    assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_a_password_sign_in_revokes_the_session_it_brought(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _ = await _complete_setup(client)
    before = _token(client)
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": resp.json()["challenge"], "code": pyotp.TOTP(secret).now()},
    )
    assert resp.status_code == 200, resp.text
    await _replaced(client, db_session, before)


async def test_a_passkey_sign_in_revokes_the_session_it_brought(
    client: AsyncClient, db_session: AsyncSession, _verifier_accepts: None
) -> None:
    await _complete_setup(client)
    await _add_passkey(db_session)
    before = _token(client)
    options = await client.post("/api/v1/auth/webauthn/login/options")
    assert options.status_code == 200, options.text
    resp = await client.post(
        "/api/v1/auth/webauthn/login/verify",
        json={"challenge_id": options.json()["challenge_id"], "credential": {"id": CREDENTIAL_ID}},
    )
    assert resp.status_code == 200, resp.text
    await _replaced(client, db_session, before)


async def test_a_sign_in_without_a_session_still_signs_in(client: AsyncClient) -> None:
    secret, _ = await _complete_setup(client)
    client.cookies.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": resp.json()["challenge"], "code": pyotp.TOTP(secret).now()},
    )
    assert resp.status_code == 200, resp.text
    assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_a_passkey_unlock_issues_a_new_token_and_revokes_the_old(
    client: AsyncClient, db_session: AsyncSession, _verifier_accepts: None
) -> None:
    await _complete_setup(client)
    await _add_passkey(db_session)
    csrf = await _csrf(client)
    before = _token(client)
    options = await client.post(
        "/api/v1/auth/webauthn/authenticate/options", json={"credential_id": CREDENTIAL_ID}, headers=csrf
    )
    assert options.status_code == 200, options.text
    resp = await client.post(
        "/api/v1/auth/webauthn/authenticate/verify",
        json={"challenge_id": options.json()["challenge_id"], "credential": {"id": CREDENTIAL_ID}},
        headers=csrf,
    )
    assert resp.status_code == 200, resp.text
    await _replaced(client, db_session, before)
    # The CSRF token travels with the session, so the screen that asked keeps working.
    assert await _csrf(client) == csrf
    assert (await client.post("/api/v1/auth/logout", headers=csrf)).status_code == 204


def _step_up_routes() -> list[tuple[str, str, dict[str, Any], int]]:
    """Every route that asks the password and the current code (method, path, extra body, answer)."""
    return [
        ("POST", "/api/v1/auth/recovery-codes/regenerate", {}, 200),
        ("POST", "/api/v1/auth/totp/re-enroll/begin", {}, 200),
        ("POST", "/api/v1/auth/webauthn/register/options", {}, 200),
        ("DELETE", "/api/v1/auth/webauthn/credentials", {}, 204),
        ("POST", "/api/v1/apikeys", {"name": "home-assistant", "scopes": ["read"]}, 201),
    ]


@pytest.mark.parametrize(
    ("method", "path", "extra", "answer"), _step_up_routes(), ids=[r[1] for r in _step_up_routes()]
)
async def test_a_step_up_issues_a_new_token_and_revokes_the_old(
    client: AsyncClient, db_session: AsyncSession, method: str, path: str, extra: dict[str, Any], answer: int
) -> None:
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    before = _token(client)
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now(), **extra}
    resp = await client.request(method, path, json=body, headers=csrf)
    assert resp.status_code == answer, resp.text
    await _replaced(client, db_session, before)
    assert await _csrf(client) == csrf


async def test_deleting_one_passkey_behind_its_step_up_issues_a_new_token(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _ = await _complete_setup(client)
    await _add_passkey(db_session)
    row = (await db_session.execute(select(AuthWebAuthnCredential))).scalar_one()
    csrf = await _csrf(client)
    before = _token(client)
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.request("DELETE", f"/api/v1/auth/webauthn/credentials/{row.id}", json=body, headers=csrf)
    assert resp.status_code == 204, resp.text
    await _replaced(client, db_session, before)


async def test_a_refused_step_up_leaves_the_session_as_it_was(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _complete_setup(client)
    csrf = await _csrf(client)
    before = _token(client)
    resp = await client.post(
        "/api/v1/auth/recovery-codes/regenerate",
        json={"current_password": PASSWORD, "totp_code": "000000"},
        headers=csrf,
    )
    assert resp.status_code == 401
    assert _token(client) == before
    assert (await _session(db_session, before)).revoked_at is None
