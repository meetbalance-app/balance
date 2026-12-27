"""Every passkey goes only behind the password and a code, and the deletion is written down (#1583).

`DELETE /webauthn/credentials` took every passkey of the account -- on every device -- on a session
alone and left nothing in the login audit, and the app called it by itself whenever a registration
failed. It is now the reader's explicit choice, behind the step-up that adding a passkey asks for;
the deletion and a refusal each leave a row.
"""
from __future__ import annotations

import pyotp
import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.models.auth import AuthUser, AuthWebAuthnCredential, LoginAudit
from tests.test_auth_flow import _confirm_setup

USERNAME = "beheerder"
PASSWORD = "supersecret-pass-123"
ROUTE = "/api/v1/auth/webauthn/credentials"

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_login_rate() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _setup_with_two_passkeys(client: AsyncClient, db: AsyncSession) -> str:
    """A finished setup, and the phone's and the laptop's passkeys on the account."""
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    secret = resp.json()["secret"]
    resp = await _confirm_setup(client, secret)
    assert resp.status_code == 200, resp.text
    user = (await db.execute(select(AuthUser).where(AuthUser.username == USERNAME))).scalar_one()
    db.add_all(
        [
            AuthWebAuthnCredential(user_id=user.id, credential_id="cred_phone", credential_public_key=b"\x01", sign_count=1),
            AuthWebAuthnCredential(user_id=user.id, credential_id="cred_laptop", credential_public_key=b"\x02", sign_count=1),
        ]
    )
    await db.commit()
    return secret


async def _delete_all(client: AsyncClient, body: dict[str, str] | None) -> Response:
    headers = {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}
    return await client.request("DELETE", ROUTE, json=body, headers=headers)


async def _passkeys(db: AsyncSession) -> int:
    return len((await db.execute(select(AuthWebAuthnCredential))).scalars().all())


async def _events(db: AsyncSession) -> list[tuple[str, bool]]:
    return [(row.event, row.success) for row in (await db.execute(select(LoginAudit))).scalars().all()]


async def test_deleting_every_passkey_writes_an_audit_row(client: AsyncClient, db_session: AsyncSession) -> None:
    secret = await _setup_with_two_passkeys(client, db_session)
    assert await _passkeys(db_session) == 2

    resp = await _delete_all(client, {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()})

    assert resp.status_code == 204, resp.text
    assert await _passkeys(db_session) == 0
    assert ("passkeys_deleted_all", True) in await _events(db_session)


async def test_the_password_and_a_code_come_first(client: AsyncClient, db_session: AsyncSession) -> None:
    """A session alone is not enough any more, and every refusal is written down."""
    secret = await _setup_with_two_passkeys(client, db_session)
    code = pyotp.TOTP(secret).now()

    assert (await _delete_all(client, None)).status_code == 422
    wrong_password = await _delete_all(client, {"current_password": "wrong-password-000", "totp_code": code})
    assert wrong_password.status_code == 401
    wrong_code = await _delete_all(client, {"current_password": PASSWORD, "totp_code": "000000"})
    assert wrong_code.status_code == 401

    assert await _passkeys(db_session) == 2
    events = await _events(db_session)
    assert ("passkeys_delete_all_refused", False) in events
    assert ("passkeys_deleted_all", True) not in events


async def test_a_code_deletes_them_once(client: AsyncClient, db_session: AsyncSession) -> None:
    """The code works once here as in every step-up (`_step_code_ok`)."""
    secret = await _setup_with_two_passkeys(client, db_session)
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}

    assert (await _delete_all(client, body)).status_code == 204
    assert (await _delete_all(client, body)).status_code == 401
