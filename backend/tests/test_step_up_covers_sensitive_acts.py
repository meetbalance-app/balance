"""Three more acts ask the password and the current code first (#1759).

Restoring the database from a backup, deleting one passkey and signing out everywhere now ask the
step-up that adding a passkey asks (`_step_code_ok`): the password and the current authenticator
code, braked by the login's per-IP limit, the code accepted once, a refusal written to the login
audit. A session alone is refused and nothing changes; with the two factors each act goes through.

The restore answers a refusal with 403 rather than 401, as a new API key does: the frontend reads a
401 from that route as an ended session.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import system as system_endpoint
from app.models.auth import AuthSession, AuthUser, AuthWebAuthnCredential, LoginAudit
from tests.test_auth_flow import PASSWORD, _complete_setup
from tests.test_system_endpoints import _make_balance_db

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}


def _refusals(secret: str) -> list[dict[str, Any] | None]:
    """No body, the wrong password, the wrong code — each refused on its own."""
    return [
        None,
        {"current_password": "wrong-password-000", "totp_code": pyotp.TOTP(secret).now()},
        {"current_password": PASSWORD, "totp_code": "000000"},
    ]


async def _events(db: AsyncSession) -> list[tuple[str, bool]]:
    return [(row.event, row.success) for row in (await db.execute(select(LoginAudit))).scalars().all()]


# ── One passkey ───────────────────────────────────────────────────────────────


async def _two_passkeys(db: AsyncSession) -> int:
    user = (await db.execute(select(AuthUser))).scalar_one()
    phone = AuthWebAuthnCredential(user_id=user.id, credential_id="cred_phone", credential_public_key=b"\x01")
    laptop = AuthWebAuthnCredential(user_id=user.id, credential_id="cred_laptop", credential_public_key=b"\x02")
    db.add_all([phone, laptop])
    await db.commit()
    return phone.id


async def _passkey_ids(db: AsyncSession) -> set[str]:
    return {row.credential_id for row in (await db.execute(select(AuthWebAuthnCredential))).scalars().all()}


async def test_deleting_one_passkey_is_refused_without_the_step_up(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _ = await _complete_setup(client)
    phone = await _two_passkeys(db_session)
    csrf = await _csrf(client)
    for body in _refusals(secret):
        resp = await client.request("DELETE", f"/api/v1/auth/webauthn/credentials/{phone}", json=body, headers=csrf)
        assert resp.status_code in (401, 422), resp.text
    assert await _passkey_ids(db_session) == {"cred_phone", "cred_laptop"}
    assert ("passkey_delete_refused", False) in await _events(db_session)


async def test_deleting_one_passkey_goes_through_with_the_step_up(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _ = await _complete_setup(client)
    phone = await _two_passkeys(db_session)
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.request(
        "DELETE", f"/api/v1/auth/webauthn/credentials/{phone}", json=body, headers=await _csrf(client)
    )
    assert resp.status_code == 204, resp.text
    assert await _passkey_ids(db_session) == {"cred_laptop"}
    assert ("passkey_deleted", True) in await _events(db_session)


# ── Sign out everywhere ───────────────────────────────────────────────────────


async def _live_sessions(db: AsyncSession) -> int:
    rows = (await db.execute(select(AuthSession).where(AuthSession.revoked_at.is_(None)))).scalars().all()
    return len(rows)


async def test_signing_out_everywhere_is_refused_without_the_step_up(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _ = await _complete_setup(client)
    await _two_passkeys(db_session)
    csrf = await _csrf(client)
    for body in _refusals(secret):
        resp = await client.request("POST", "/api/v1/auth/logout-all", json=body, headers=csrf)
        assert resp.status_code in (401, 422), resp.text
    assert await _live_sessions(db_session) == 1
    assert len(await _passkey_ids(db_session)) == 2
    assert (await client.get("/api/v1/auth/me")).status_code == 200
    assert ("logout_all_refused", False) in await _events(db_session)


async def test_signing_out_everywhere_goes_through_with_the_step_up(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _ = await _complete_setup(client)
    await _two_passkeys(db_session)
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post("/api/v1/auth/logout-all", json=body, headers=await _csrf(client))
    assert resp.status_code == 204, resp.text
    assert await _live_sessions(db_session) == 0
    assert await _passkey_ids(db_session) == set()
    assert ("logout_all", True) in await _events(db_session)


# ── Restore ───────────────────────────────────────────────────────────────────


@pytest.fixture
def live_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    live = tmp_path / "balance.db"
    _make_balance_db(live, "014", account_rows=1)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    return live


def _accounts(db_file: Path) -> int:
    conn = sqlite3.connect(str(db_file))
    try:
        return int(conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])
    finally:
        conn.close()


def _upload(tmp_path: Path) -> dict[str, tuple[str, bytes, str]]:
    upload = tmp_path / "upload.db"
    _make_balance_db(upload, "014", account_rows=7)
    return {"file": ("backup.db", upload.read_bytes(), "application/octet-stream")}


async def test_a_restore_is_refused_without_the_step_up(
    client: AsyncClient, db_session: AsyncSession, live_db: Path, tmp_path: Path
) -> None:
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    upload = _upload(tmp_path)
    for body in _refusals(secret):
        resp = await client.post("/api/v1/system/restore", files=upload, data=body, headers=csrf)
        assert resp.status_code == 403, resp.text
    assert _accounts(live_db) == 1
    assert ("restore_refused", False) in await _events(db_session)


async def test_a_restore_goes_through_with_the_step_up(
    client: AsyncClient, live_db: Path, tmp_path: Path
) -> None:
    secret, _ = await _complete_setup(client)
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post(
        "/api/v1/system/restore", files=_upload(tmp_path), data=body, headers=await _csrf(client)
    )
    assert resp.status_code == 202, resp.text
    assert _accounts(live_db) == 7
