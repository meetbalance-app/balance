"""Downloading a whole backup asks what restoring one asks (#1959).

`/system/backup` and `/system/backup/online` hand over every table — the password's hash, the
encrypted authenticator secret, every ledger row — and asked only for a session. They are now
POSTs that take `current_password` and `totp_code` as form fields, as the restore does, refuse with
403 and write `backup_refused` to the login audit. A GET no longer answers. Whatever let the
request in, the two factors are the account's: the machine `API_TOKEN` is not exempt. While the
account has no authenticator yet the password alone is asked, by these two and by the restore,
which skipped the step-up altogether in that state.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pyotp
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SESSION_COOKIE_NAME
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings
from app.main import app
from app.models.auth import AuthSession, LoginAudit
from app.services import auth_service
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup
from tests.test_system_endpoints import _make_balance_db

pytestmark = pytest.mark.asyncio

DOWNLOADS = ["/api/v1/system/backup", "/api/v1/system/backup/online"]


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


@pytest.fixture
def live_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    live = tmp_path / "balance.db"
    _make_balance_db(live, "014", account_rows=1)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    return live


async def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}


async def _events(db: AsyncSession) -> list[tuple[str, bool]]:
    return [(row.event, row.success) for row in (await db.execute(select(LoginAudit))).scalars().all()]


@pytest.mark.parametrize("path", DOWNLOADS)
async def test_a_backup_download_is_refused_without_the_step_up(
    client: AsyncClient, db_session: AsyncSession, live_db: Path, path: str
) -> None:
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    assert (await client.get(path)).status_code == 405
    refusals: list[dict[str, Any]] = [
        {},
        {"current_password": "wrong-password-000", "totp_code": pyotp.TOTP(secret).now()},
        {"current_password": PASSWORD, "totp_code": "000000"},
        {"current_password": PASSWORD},
    ]
    for body in refusals:
        resp = await client.post(path, data=body, headers=csrf)
        assert resp.status_code == 403, resp.text
        assert "attachment" not in resp.headers.get("content-disposition", "")
    assert ("backup_refused", False) in await _events(db_session)


@pytest.mark.parametrize("path", DOWNLOADS)
async def test_a_backup_download_goes_through_with_the_step_up(
    client: AsyncClient, live_db: Path, path: str
) -> None:
    secret, _ = await _complete_setup(client)
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post(path, data=body, headers=await _csrf(client))
    assert resp.status_code == 200, resp.text
    assert "attachment" in resp.headers["content-disposition"]


@pytest.mark.parametrize("path", DOWNLOADS)
async def test_a_backup_download_issues_a_new_session_token(
    client: AsyncClient, db_session: AsyncSession, live_db: Path, path: str
) -> None:
    """A passed step-up is a re-confirmation, and security.md promises a new token at each (#1767);
    the downloads kept the one the request ran in (#2102). The new one comes with the file, the old
    one is refused, and the CSRF token travels with the session."""
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    before = client.cookies.get(SESSION_COOKIE_NAME)
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post(path, data=body, headers=csrf)
    assert resp.status_code == 200, resp.text
    assert "attachment" in resp.headers["content-disposition"]
    after = client.cookies.get(SESSION_COOKIE_NAME)
    assert after and before and after != before
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", cookies={SESSION_COOKIE_NAME: before}
    ) as old:
        assert (await old.get("/api/v1/auth/me")).status_code == 401
    assert await _csrf(client) == csrf


@pytest.mark.parametrize("path", DOWNLOADS)
async def test_a_download_that_fails_after_the_step_up_keeps_the_session(
    client: AsyncClient, live_db: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """The new token is issued once the file is ready: an error answer carries no cookie, so a token
    replaced before it would sign the reader out for a backup that never came."""
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    before = client.cookies.get(SESSION_COOKIE_NAME)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db.with_name("missing.db"))
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    assert (await client.post(path, data=body, headers=csrf)).status_code == 404
    assert client.cookies.get(SESSION_COOKIE_NAME) == before
    assert (await client.get("/api/v1/auth/me")).status_code == 200


@pytest.mark.parametrize("path", DOWNLOADS)
async def test_a_download_whose_session_was_signed_out_meanwhile_is_refused(
    client: AsyncClient, db_session: AsyncSession, live_db: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """Sign out everywhere lands while the snapshot is taken (#2142): the renewal came after it and
    issued this device a fresh session. Now the download answers 401, with no file and no cookie,
    every session stays signed out, and the snapshot does not stay behind on disk."""
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    before = client.cookies.get(SESSION_COOKIE_NAME)
    name = "_vacuum_into" if path.endswith("/backup") else "_online_backup_into"
    take = getattr(system_endpoint, name)
    snapshots: list[Path] = []

    async def signed_out_meanwhile(db_path: Path, target: Path) -> None:
        await take(db_path, target)
        snapshots.append(target)
        user = await auth_service.get_user(db_session)
        assert user is not None
        await auth_service.revoke_all_sessions(db_session, user)
        await db_session.commit()

    monkeypatch.setattr(system_endpoint, name, signed_out_meanwhile)
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.post(path, data=body, headers=csrf)

    # Not `resp.text`: on a failure that is the database file itself.
    assert resp.status_code == 401
    assert "attachment" not in resp.headers.get("content-disposition", "")
    assert "set-cookie" not in resp.headers
    assert client.cookies.get(SESSION_COOKIE_NAME) == before
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    live = await db_session.execute(select(AuthSession).where(AuthSession.revoked_at.is_(None)))
    assert live.scalars().all() == []
    assert snapshots and not snapshots[0].parent.exists()


@pytest.mark.parametrize("path", DOWNLOADS)
async def test_the_machine_token_is_not_exempt(
    client: AsyncClient, live_db: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    secret, _ = await _complete_setup(client)
    monkeypatch.setenv("API_TOKEN", "machine-token-xyz")
    get_settings.cache_clear()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as machine:
            bearer = {"Authorization": "Bearer machine-token-xyz"}
            assert (await machine.post(path, headers=bearer)).status_code == 403
            body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
            assert (await machine.post(path, data=body, headers=bearer)).status_code == 200
    finally:
        get_settings.cache_clear()


async def _account_without_authenticator(client: AsyncClient) -> None:
    """Setup begun and not confirmed: an account with a password and no authenticator yet."""
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize("path", DOWNLOADS)
async def test_without_an_authenticator_a_download_asks_the_password(
    client: AsyncClient, live_db: Path, path: str
) -> None:
    await _account_without_authenticator(client)
    assert (await client.post(path)).status_code == 403
    assert (await client.post(path, data={"current_password": "wrong-password-000"})).status_code == 403
    assert (await client.post(path, data={"current_password": PASSWORD})).status_code == 200


async def test_without_an_authenticator_a_restore_asks_the_password(
    client: AsyncClient, live_db: Path, tmp_path: Path
) -> None:
    await _account_without_authenticator(client)
    upload = tmp_path / "upload.db"
    _make_balance_db(upload, "014", account_rows=7)
    files = {"file": ("backup.db", upload.read_bytes(), "application/octet-stream")}
    assert (await client.post("/api/v1/system/restore", files=files)).status_code == 403
    resp = await client.post("/api/v1/system/restore", files=files, data={"current_password": PASSWORD})
    assert resp.status_code == 202, resp.text


@pytest.mark.parametrize("path", DOWNLOADS)
async def test_a_download_whose_renewal_fails_leaves_no_copy_behind(
    client: AsyncClient, live_db: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """#2155, item 5: the session renewal after the snapshot had no clean-up of its own, so a write
    that failed there ("database is locked") answered 500 and left a plain copy of the database in a
    `balance-backup-*` folder under /tmp until the service stopped."""
    from sqlalchemy.exc import OperationalError

    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)
    name = "_vacuum_into" if path.endswith("/backup") else "_online_backup_into"
    take = getattr(system_endpoint, name)
    snapshots: list[Path] = []

    async def snapshot(db_path: Path, target: Path) -> None:
        await take(db_path, target)
        snapshots.append(target)

    async def locked(*_: object) -> list[tuple[bytes, bytes]]:
        raise OperationalError("INSERT INTO auth_sessions", {}, Exception("database is locked"))

    monkeypatch.setattr(system_endpoint, name, snapshot)
    monkeypatch.setattr(system_endpoint, "_renewed_session_cookie", locked)
    body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
        cookies=client.cookies,
    ) as same_device:
        resp = await same_device.post(path, data=body, headers=csrf)

    try:
        assert resp.status_code == 500
        assert snapshots and not snapshots[0].parent.exists()
    finally:
        for left in snapshots:
            shutil.rmtree(left.parent, ignore_errors=True)
