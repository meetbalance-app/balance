"""A failed passkey check spends its challenge, as a passed one does (#1379).

The service deletes the challenge before it checks the assertion, and on a failed check the
endpoint rolled back, which put the row back. The challenge a failure had just used then stood for
the rest of its five minutes, open to another try. Measured here as exactly that: the same
challenge a second time, with a verifier that would now accept it.

Registration spends its challenge the same way since #2125, with real attestations:
`test_a_failed_passkey_registration_spends_its_challenge.py`.
"""
from __future__ import annotations

from types import SimpleNamespace

import pyotp
import pytest
import webauthn
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers.exceptions import InvalidAuthenticationResponse
from webauthn.helpers.structs import CredentialDeviceType

from app.api.v1.endpoints import auth as auth_endpoints
from app.models.auth import AuthUser, AuthWebAuthnCredential

USERNAME = "beheerder"
PASSWORD = "supersecret-pass-123"
#: base64url-decodable, as a stored credential id must be before it is offered to the browser.
CREDENTIAL_ID = "cred1379"

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_login_rate() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


def _refuse(**_: object) -> None:
    raise InvalidAuthenticationResponse("Could not verify authentication signature")


def _accept(**_: object) -> SimpleNamespace:
    return SimpleNamespace(
        new_sign_count=2,
        credential_device_type=CredentialDeviceType.MULTI_DEVICE,
        credential_backed_up=True,
    )


def _passkey(user_id: int) -> AuthWebAuthnCredential:
    return AuthWebAuthnCredential(
        user_id=user_id, credential_id=CREDENTIAL_ID, credential_public_key=b"\x01", sign_count=1
    )


async def test_a_failed_passkey_sign_in_spends_its_challenge(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = AuthUser(username=USERNAME, password_hash="dummy_hash", totp_enabled=True)
    db_session.add(user)
    await db_session.flush()
    db_session.add(_passkey(user.id))
    await db_session.commit()
    options = await client.post("/api/v1/auth/webauthn/login/options")
    assert options.status_code == 200, options.text
    body = {"challenge_id": options.json()["challenge_id"], "credential": {"id": CREDENTIAL_ID}}

    monkeypatch.setattr(webauthn, "verify_authentication_response", _refuse)
    failed = await client.post("/api/v1/auth/webauthn/login/verify", json=body)
    assert failed.status_code == 401, failed.text

    monkeypatch.setattr(webauthn, "verify_authentication_response", _accept)
    retried = await client.post("/api/v1/auth/webauthn/login/verify", json=body)
    assert retried.status_code == 401, retried.text
    assert (await client.get("/api/v1/auth/status")).json()["authenticated"] is False


async def test_a_failed_unlock_spends_its_challenge(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    code = pyotp.TOTP(setup.json()["secret"]).now()
    confirm = await client.post(
        "/api/v1/auth/setup/confirm", json={"username": USERNAME, "password": PASSWORD, "code": code}
    )
    assert confirm.status_code == 200, confirm.text
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    db_session.add(_passkey(user.id))
    await db_session.commit()
    headers = {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}
    options = await client.post(
        "/api/v1/auth/webauthn/authenticate/options",
        json={"credential_id": CREDENTIAL_ID},
        headers=headers,
    )
    assert options.status_code == 200, options.text
    body = {"challenge_id": options.json()["challenge_id"], "credential": {"id": CREDENTIAL_ID}}

    monkeypatch.setattr(webauthn, "verify_authentication_response", _refuse)
    failed = await client.post("/api/v1/auth/webauthn/authenticate/verify", json=body, headers=headers)
    assert failed.status_code == 400, failed.text

    monkeypatch.setattr(webauthn, "verify_authentication_response", _accept)
    retried = await client.post("/api/v1/auth/webauthn/authenticate/verify", json=body, headers=headers)
    assert retried.status_code == 400, retried.text
    assert "challenge" in retried.json()["detail"]
