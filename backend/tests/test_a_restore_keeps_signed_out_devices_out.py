"""A restore keeps the sign-in the installation has now (#1959).

`POST /system/restore` replaced the whole database, the account's tables with it. Whoever signed
every device out, set a new password and then restored an older backup made the sessions, the
passkeys, the password, the recovery codes, the authenticator and the API keys of that day valid
again. The restore now carries the live sign-in tables into the uploaded database before it takes
its place: the backup's data comes back, its sign-in does not. On an installation with no account
yet there is nothing to keep, and the backup's own sign-in comes with it.

These tests run the app on a database FILE through the engine production builds for one (its
pool, WAL, foreign keys on, #2087), because a restore replaces a file: the suite's in-memory
database cannot be restored onto.
"""
from __future__ import annotations

import os
import sqlite3
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyotp
import pytest
import pytest_asyncio
import time_machine
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_overlay_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import system as system_endpoint
from app.core import database
from app.main import app
from app.models.app_setting import AppSetting
from app.models.auth import AuthSession, AuthUser, AuthWebAuthnCredential, PasswordResetToken
from app.models.dashboard_alert_acknowledgement import DashboardAlertAcknowledgement
from app.schemas.api_key import ApiKeyCreate
from app.services import api_key_service
from tests.schema_template import create_schema
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

NEW_PASSWORD = "another-secret-pass-456"
# Second 5 of a 30-second step, so no code below lands on a step boundary.
NOW = datetime(2026, 10, 4, 12, 0, 5, tzinfo=UTC)


def _make_schema(path: Path) -> None:
    """The app's tables, and the schema version a restore compares."""
    engine = create_engine(f"sqlite:///{path}")
    create_schema(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        conn.exec_driver_sql("INSERT INTO alembic_version VALUES ('head')")
    engine.dispose()


def _snapshot(live: Path, target: Path) -> Path:
    """A backup as the nightly job takes one (`VACUUM INTO`)."""
    conn = sqlite3.connect(str(live))
    try:
        conn.execute("VACUUM INTO ?", (str(target),))
    finally:
        conn.close()
    return target


def _rows(db_file: Path, sql: str) -> list[tuple[object, ...]]:
    conn = sqlite3.connect(str(db_file))
    try:
        return list(conn.execute(sql).fetchall())
    finally:
        conn.close()


@pytest.fixture
def clock() -> Iterator[time_machine.Traveller]:
    with time_machine.travel(NOW, tick=False) as traveller:
        yield traveller


@pytest.fixture
def live(tmp_path: Path) -> Path:
    path = tmp_path / "balance.db"
    _make_schema(path)
    return path


@pytest_asyncio.fixture
async def sessions(
    live: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """The app on the `live` file, through the engine `core/database` builds for a file. It IS
    `database.engine` here, so the pool the restore disposes is the one these sessions read from."""
    engine = database.build_engine(f"sqlite+aiosqlite:///{live}")
    monkeypatch.setattr(database, "engine", engine)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)

    async def _get_db() -> AsyncIterator[AsyncSession]:
        async with factory() as db:
            yield db

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_overlay_db] = _get_db
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    monkeypatch.setattr(system_endpoint, "AsyncSessionLocal", factory)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()
    try:
        yield factory
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


def _device(cookie: str | None = None) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        cookies={"balance_session": cookie} if cookie else None,
    )


async def _csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}


async def _password_step(client: AsyncClient, password: str) -> int:
    auth_endpoints._login_history.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": password})
    return resp.status_code


async def _sign_in(client: AsyncClient, password: str, **second: str) -> int:
    """Both login steps; `second` is the code or the recovery code."""
    auth_endpoints._login_history.clear()
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": password})
    assert resp.status_code == 200, resp.text
    resp = await client.post(
        "/api/v1/auth/login/totp", json={"challenge": resp.json()["challenge"], **second}
    )
    return resp.status_code


async def _restore(client: AsyncClient, backup: Path, password: str, code: str) -> None:
    auth_endpoints._login_history.clear()
    resp = await client.post(
        "/api/v1/system/restore",
        files={"file": ("balance_20261004.db", backup.read_bytes(), "application/octet-stream")},
        data={"current_password": password, "totp_code": code},
        headers=await _csrf(client),
    )
    assert resp.status_code == 202, resp.text


@pytest.mark.asyncio
async def test_a_restore_keeps_signed_out_devices_out(
    sessions: async_sessionmaker[AsyncSession],
    live: Path,
    tmp_path: Path,
    clock: time_machine.Traveller,
) -> None:
    """The issue's own case: session A, a backup, a new password and every device signed out, then
    that backup restored. Session A and the old password stay refused; the session that restored
    and the new password go on working."""
    async with _device() as owner:
        secret, _ = await _complete_setup(owner)
        session_a = owner.cookies["balance_session"]
        backup = _snapshot(live, tmp_path / "balance_20261004.db")
        async with sessions() as db:
            db.add(AppSetting(key="written_after_the_backup", value="1"))
            await db.commit()

        resp = await owner.post(
            "/api/v1/auth/change-password",
            json={
                "current_password": PASSWORD,
                "new_password": NEW_PASSWORD,
                "totp_code": pyotp.TOTP(secret).now(),
            },
            headers=await _csrf(owner),
        )
        assert resp.status_code == 204, resp.text
        clock.shift(30)
        resp = await owner.post(
            "/api/v1/auth/logout-all",
            json={"current_password": NEW_PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
            headers=await _csrf(owner),
        )
        assert resp.status_code == 204, resp.text
        clock.shift(30)
        assert await _sign_in(owner, NEW_PASSWORD, code=pyotp.TOTP(secret).now()) == 200
        clock.shift(30)
        await _restore(owner, backup, NEW_PASSWORD, pyotp.TOTP(secret).now())

        # The backup's data is back: what was written after it is gone.
        assert _rows(live, "SELECT key FROM app_settings WHERE key = 'written_after_the_backup'") == []
        async with _device(session_a) as device_a:
            assert (await device_a.get("/api/v1/auth/me")).status_code == 401
        assert await _password_step(owner, PASSWORD) == 401
        assert (await owner.get("/api/v1/auth/me")).status_code == 200
        assert await _password_step(owner, NEW_PASSWORD) == 200


@pytest.mark.asyncio
async def test_a_restore_keeps_the_current_passkeys_keys_codes_and_authenticator(
    sessions: async_sessionmaker[AsyncSession],
    live: Path,
    tmp_path: Path,
    clock: time_machine.Traveller,
) -> None:
    """Each credential the backup held and the owner has since replaced stays replaced: the API key
    and the passkey signing out everywhere took, the recovery codes and the authenticator replaced."""
    async with _device() as owner:
        old_secret, old_codes = await _complete_setup(owner)
        async with sessions() as db:
            _key, old_key = await api_key_service.create_api_key(
                db, ApiKeyCreate(name="script", scopes=["read"])
            )
            user = (await db.execute(select(AuthUser))).scalar_one()
            db.add(AuthWebAuthnCredential(user_id=user.id, credential_id="cred_lost_phone", credential_public_key=b"\x01"))
            await db.commit()
        assert (await owner.get("/api/v1/accounts", headers={"X-API-Key": old_key})).status_code == 200
        backup = _snapshot(live, tmp_path / "balance_20261004.db")

        resp = await owner.post(
            "/api/v1/auth/recovery-codes/regenerate",
            json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(old_secret).now()},
            headers=await _csrf(owner),
        )
        assert resp.status_code == 200, resp.text
        new_codes = resp.json()["recovery_codes"]
        clock.shift(30)
        resp = await owner.post(
            "/api/v1/auth/totp/re-enroll/begin",
            json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(old_secret).now()},
            headers=await _csrf(owner),
        )
        assert resp.status_code == 200, resp.text
        new_secret, token = resp.json()["secret"], resp.json()["token"]
        resp = await owner.post(
            "/api/v1/auth/totp/re-enroll/confirm",
            json={"token": token, "code": pyotp.TOTP(new_secret).now()},
            headers=await _csrf(owner),
        )
        assert resp.status_code == 204, resp.text
        clock.shift(30)
        resp = await owner.post(
            "/api/v1/auth/logout-all",
            json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(new_secret).now()},
            headers=await _csrf(owner),
        )
        assert resp.status_code == 204, resp.text
        clock.shift(30)
        assert await _sign_in(owner, PASSWORD, code=pyotp.TOTP(new_secret).now()) == 200
        clock.shift(30)
        await _restore(owner, backup, PASSWORD, pyotp.TOTP(new_secret).now())

        assert (await owner.get("/api/v1/accounts", headers={"X-API-Key": old_key})).status_code == 401
        assert _rows(live, "SELECT credential_id FROM auth_webauthn_credentials") == []
        clock.shift(30)
        assert await _sign_in(owner, PASSWORD, code=pyotp.TOTP(old_secret).now()) == 401
        assert await _sign_in(owner, PASSWORD, recovery_code=old_codes[0]) == 401
        assert await _sign_in(owner, PASSWORD, recovery_code=new_codes[0]) == 200
        assert await _sign_in(owner, PASSWORD, code=pyotp.TOTP(new_secret).now()) == 200


@pytest.mark.asyncio
async def test_a_restore_onto_an_install_without_an_account_brings_the_backups_sign_in(
    sessions: async_sessionmaker[AsyncSession],
    live: Path,
    tmp_path: Path,
    clock: time_machine.Traveller,
) -> None:
    """A new machine, before setup: there is no sign-in to keep, so the backup's own comes back, and
    with it the account. Keeping the empty one would restore the data and lock its owner out."""
    async with _device() as owner:
        await _complete_setup(owner)
        session = owner.cookies["balance_session"]
        backup = _snapshot(live, tmp_path / "balance_20261004.db")
    # The pool lets go of the file before this test replaces it, as the restore's own swap does.
    await database.engine.dispose()
    for side in ("-wal", "-shm"):
        live.with_name(live.name + side).unlink(missing_ok=True)
    live.unlink()
    _make_schema(live)

    async with _device() as stranger:
        resp = await stranger.post(
            "/api/v1/system/restore",
            files={"file": ("balance_20261004.db", backup.read_bytes(), "application/octet-stream")},
        )
        assert resp.status_code == 202, resp.text
    async with _device(session) as device:
        assert (await device.get("/api/v1/auth/me")).status_code == 200
        assert await _password_step(device, PASSWORD) == 200


def test_the_restored_account_keeps_its_own_id_and_takes_the_live_sign_in(tmp_path: Path) -> None:
    """The rows that hang off the account (`ondelete="CASCADE"`) name the backup's user id, which
    need not be the live one's. The restored user row keeps its id and takes the live row's
    password and authenticator; the live sessions move onto it; nothing points nowhere."""
    backup, live = tmp_path / "backup.db", tmp_path / "balance.db"
    _make_schema(backup)
    _make_schema(live)
    stamp = datetime(2026, 10, 1)

    def _session(user_id: int, session_id: int, token_hash: str) -> AuthSession:
        return AuthSession(
            id=session_id, user_id=user_id, token_hash=token_hash, created_at=stamp, expires_at=stamp,
            idle_expires_at=stamp, last_seen_at=stamp, csrf_token="x",
        )

    for path, user_id, session_id, secret in ((backup, 1, 1, "old"), (live, 2, 7, "new")):
        engine = create_engine(f"sqlite:///{path}")
        with Session(engine) as db:
            db.add(AuthUser(
                id=user_id, username="owner", password_hash=f"{secret}-hash", totp_secret=f"{secret}-secret",
                totp_enabled=True,
            ))
            db.add(_session(user_id, session_id, f"{secret}-session"))
            if path == backup:
                db.add(DashboardAlertAcknowledgement(user_id=1, alert_id="low-buffer", alert_fingerprint="f"))
            db.commit()
        engine.dispose()

    system_endpoint._apply_restore(backup, live)

    assert _rows(live, "SELECT id, password_hash, totp_secret FROM auth_users") == [(1, "new-hash", "new-secret")]
    assert _rows(live, "SELECT id, user_id, token_hash FROM auth_sessions") == [(7, 1, "new-session")]
    assert _rows(live, "SELECT user_id, alert_id FROM dashboard_alert_acknowledgements") == [(1, "low-buffer")]
    assert _rows(live, "PRAGMA foreign_key_check") == []


def test_a_restore_brings_back_no_reset_link_the_live_install_ended(tmp_path: Path) -> None:
    """A backup taken while a `full` link's setup grant ran, or before a link was revoked, holds
    rows the live install no longer has: the restore keeps the live reset links only (#2628)."""
    backup, live = tmp_path / "backup.db", tmp_path / "balance.db"
    _make_schema(backup)
    _make_schema(live)
    stamp = datetime(2026, 10, 1)
    for path, token_hash in ((backup, "spent-full"), (live, "live-link")):
        engine = create_engine(f"sqlite:///{path}")
        with Session(engine) as db:
            db.add(AuthUser(id=1, username="owner", password_hash="hash", totp_enabled=False))
            db.add(PasswordResetToken(
                token_hash=token_hash, scope="full", created_at=stamp, expires_at=stamp,
                ended_at=stamp if path == backup else None, spent_at=stamp if path == backup else None,
            ))
            db.commit()
        engine.dispose()

    system_endpoint._apply_restore(backup, live)

    assert _rows(live, "SELECT token_hash, spent_at FROM auth_password_reset_tokens") == [("live-link", None)]


#: What a crafted backup adds to the shipped schema (#2102): a trigger of its own, a shipped
#: trigger's name over another body, a view, and a trigger whose schema row spells its type in
#: capitals, which SQLite still loads as a trigger.
_PLANTED = {
    "a new trigger": (
        "CREATE TRIGGER planted AFTER INSERT ON auth_users "
        "BEGIN UPDATE auth_users SET password_hash = 'planted-hash'; END"
    ),
    "a shipped name, another body": (
        "CREATE TRIGGER {shipped} AFTER INSERT ON auth_users "
        "BEGIN UPDATE auth_users SET password_hash = 'planted-hash'; END"
    ),
    "a view": "CREATE VIEW planted_view AS SELECT password_hash FROM auth_users",
    "a trigger typed in capitals": (
        "INSERT INTO sqlite_master (type, name, tbl_name, rootpage, sql) VALUES "
        "('TRIGGER', 'planted', 'auth_users', 0, 'CREATE TRIGGER planted AFTER INSERT ON auth_users "
        "BEGIN UPDATE auth_users SET password_hash = ''planted-hash''; END')"
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("planted", _PLANTED.values(), ids=_PLANTED.keys())
async def test_a_backup_with_a_trigger_or_view_the_install_lacks_is_refused(
    sessions: async_sessionmaker[AsyncSession],
    live: Path,
    tmp_path: Path,
    clock: time_machine.Traveller,
    planted: str,
) -> None:
    """The carry-over of the live sign-in runs DELETE and INSERT on the uploaded file, so a trigger
    in it fired there and rewrote the password before the file took the live one's place, and stayed
    in the live database after. A trigger or view the live schema does not hold, by name and text, is
    refused with 422 and nothing is replaced; the shipped money-twin triggers still restore."""
    async with _device() as owner:
        secret, _ = await _complete_setup(owner)
        backup = _snapshot(live, tmp_path / "balance_20261004.db")
        crafted = _snapshot(live, tmp_path / "crafted.db")
        conn = sqlite3.connect(str(crafted))
        try:
            shipped = conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' ORDER BY name").fetchone()
            assert shipped is not None, "the shipped schema carries the money twins' triggers"
            if "{shipped}" in planted:
                conn.execute(f'DROP TRIGGER "{shipped[0]}"')
            conn.execute("PRAGMA writable_schema = ON")
            conn.execute(planted.format(shipped=f'"{shipped[0]}"'))
            conn.execute("PRAGMA writable_schema = OFF")
            conn.commit()
        finally:
            conn.close()

        auth_endpoints._login_history.clear()
        resp = await owner.post(
            "/api/v1/system/restore",
            files={"file": ("crafted.db", crafted.read_bytes(), "application/octet-stream")},
            data={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
            headers=await _csrf(owner),
        )

        assert resp.status_code == 422, resp.text
        assert _rows(live, "SELECT count(*) FROM sqlite_master WHERE name LIKE 'planted%'") == [(0,)]
        assert await _password_step(owner, PASSWORD) == 200
        clock.shift(30)
        await _restore(owner, backup, PASSWORD, pyotp.TOTP(secret).now())


@pytest.mark.asyncio
async def test_a_backup_without_a_shipped_trigger_is_refused(
    sessions: async_sessionmaker[AsyncSession],
    live: Path,
    tmp_path: Path,
    clock: time_machine.Traveller,
) -> None:
    """#2155, item 3: only a trigger or view the install lacks was refused, so a backup at the same
    schema version with a money twin's trigger dropped restored, and that twin stopped following its
    float. One the install has and the backup lacks is refused with 422 too, and the live keeps it."""
    async with _device() as owner:
        secret, _ = await _complete_setup(owner)
        backup = _snapshot(live, tmp_path / "balance_20261004.db")
        crafted = _snapshot(live, tmp_path / "crafted.db")
        twin = "money_minor_transactions_amount_ins"
        conn = sqlite3.connect(str(crafted))
        try:
            conn.execute(f'DROP TRIGGER "{twin}"')
            conn.commit()
        finally:
            conn.close()

        auth_endpoints._login_history.clear()
        resp = await owner.post(
            "/api/v1/system/restore",
            files={"file": ("crafted.db", crafted.read_bytes(), "application/octet-stream")},
            data={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
            headers=await _csrf(owner),
        )

        assert resp.status_code == 422, resp.text
        assert twin in resp.json()["detail"]
        assert _rows(live, f"SELECT count(*) FROM sqlite_master WHERE name = '{twin}'") == [(1,)]
        clock.shift(30)
        await _restore(owner, backup, PASSWORD, pyotp.TOTP(secret).now())


def test_a_backup_without_a_view_the_install_has_is_refused(live: Path, tmp_path: Path) -> None:
    """The same rule for a view, read by the validation itself: the restore compares both ways."""
    conn = sqlite3.connect(str(live))
    try:
        conn.execute("CREATE VIEW shipped_view AS SELECT id FROM accounts")
        conn.commit()
    finally:
        conn.close()
    candidate = _snapshot(live, tmp_path / "candidate.db")
    assert system_endpoint._validate_sqlite_backup(candidate, "head", live) == "head"
    conn = sqlite3.connect(str(candidate))
    try:
        conn.execute("DROP VIEW shipped_view")
        conn.commit()
    finally:
        conn.close()

    with pytest.raises(HTTPException) as refused:
        system_endpoint._validate_sqlite_backup(candidate, "head", live)
    assert refused.value.status_code == 422
    assert "shipped_view" in str(refused.value.detail)


@pytest.mark.asyncio
async def test_a_restore_issues_a_new_session_token(
    sessions: async_sessionmaker[AsyncSession],
    live: Path,
    tmp_path: Path,
    clock: time_machine.Traveller,
) -> None:
    """The restore's step-up is a re-confirmation too (#1767, #2102): the token comes new with the
    answer, written into the restored database, and the one the request ran in is refused."""
    async with _device() as owner:
        secret, _ = await _complete_setup(owner)
        before = owner.cookies["balance_session"]
        csrf = await _csrf(owner)
        backup = _snapshot(live, tmp_path / "balance_20261004.db")
        clock.shift(30)
        await _restore(owner, backup, PASSWORD, pyotp.TOTP(secret).now())

        assert owner.cookies["balance_session"] != before
        assert (await owner.get("/api/v1/auth/me")).status_code == 200
        assert await _csrf(owner) == csrf
        async with _device(before) as old:
            assert (await old.get("/api/v1/auth/me")).status_code == 401


@pytest.mark.asyncio
async def test_a_session_signed_out_during_the_restore_is_not_renewed(
    sessions: async_sessionmaker[AsyncSession],
    live: Path,
    tmp_path: Path,
    clock: time_machine.Traveller,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sign out everywhere lands while the upload is checked (#2142). The restore carries the live
    sign-in, this session signed out with it, and renewed it into a fresh one there. Now the restore
    is done and says so (202), and this session stays signed out."""
    check = system_endpoint._validate_sqlite_backup

    def signed_out_meanwhile(*args: Any) -> str | None:
        conn = sqlite3.connect(str(live))
        try:
            stamp = NOW.replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S.%f")
            conn.execute("UPDATE auth_sessions SET revoked_at = ? WHERE revoked_at IS NULL", (stamp,))
            conn.commit()
        finally:
            conn.close()
        return check(*args)

    async with _device() as owner:
        secret, _ = await _complete_setup(owner)
        before = owner.cookies["balance_session"]
        backup = _snapshot(live, tmp_path / "balance_20261004.db")
        monkeypatch.setattr(system_endpoint, "_validate_sqlite_backup", signed_out_meanwhile)
        clock.shift(30)
        await _restore(owner, backup, PASSWORD, pyotp.TOTP(secret).now())

        assert owner.cookies["balance_session"] == before
        assert (await owner.get("/api/v1/auth/me")).status_code == 401
        assert _rows(live, "SELECT count(*) FROM auth_sessions WHERE revoked_at IS NULL") == [(0,)]


@pytest.mark.asyncio
async def test_a_done_restore_whose_new_token_fails_still_says_done(
    sessions: async_sessionmaker[AsyncSession],
    live: Path,
    tmp_path: Path,
    clock: time_machine.Traveller,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The file is replaced before the token is renewed: a write that fails then is logged, the
    answer is still 202 (and the restart still follows), and the session keeps the token it had."""
    from sqlalchemy.exc import OperationalError

    async def fails(*_: object) -> list[tuple[bytes, bytes]]:
        raise OperationalError("INSERT INTO auth_sessions", {}, Exception("database is locked"))

    monkeypatch.setattr(system_endpoint, "_renewed_session_cookie", fails)
    async with _device() as owner:
        secret, _ = await _complete_setup(owner)
        before = owner.cookies["balance_session"]
        backup = _snapshot(live, tmp_path / "balance_20261004.db")
        clock.shift(30)
        await _restore(owner, backup, PASSWORD, pyotp.TOTP(secret).now())

        assert owner.cookies["balance_session"] == before
        assert (await owner.get("/api/v1/auth/me")).status_code == 200


@pytest.mark.parametrize("journal", ["wal", "delete"])
def test_a_sign_out_while_the_file_is_swapped_lands_or_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, journal: str
) -> None:
    """#2163, item 1: sign out everywhere on a connection the pool opened before the restore. Once
    the live sign-in was copied into the upload, its commit answered 204 and reached only the file
    the upload replaced: the restored database kept the session live. Now the live database takes
    no write from before the copy until it is replaced, nor the file it was after: the sign-out
    either reaches the restored database or is refused, never answered and lost."""
    backup, live = tmp_path / "backup.db", tmp_path / "balance.db"
    stamp = datetime(2026, 10, 1)
    for path in (backup, live):
        _make_schema(path)
        engine = create_engine(f"sqlite:///{path}")
        with Session(engine) as db:
            db.add(AuthUser(id=1, username="owner", password_hash="hash", totp_enabled=False))
            db.add(AuthSession(
                id=1, user_id=1, token_hash="phone", created_at=stamp, expires_at=stamp,
                idle_expires_at=stamp, last_seen_at=stamp, csrf_token="x",
            ))
            db.commit()
        engine.dispose()
    with sqlite3.connect(live) as conn:
        conn.execute(f"PRAGMA journal_mode = {journal}")
    pooled = sqlite3.connect(str(live), timeout=0.2)
    pooled.execute("SELECT count(*) FROM auth_sessions").fetchone()

    def sign_out_everywhere() -> str:
        try:
            pooled.execute("UPDATE auth_sessions SET revoked_at = '2026-10-06 12:00:00' WHERE revoked_at IS NULL")
            pooled.commit()
        except sqlite3.OperationalError:
            pooled.rollback()
            return "refused"
        return "committed"

    outcomes: list[str] = []
    carry = system_endpoint._keep_live_recovery_key

    def carried_then_signed_out(candidate: Path, db_path: Path) -> None:
        carry(candidate, db_path)
        outcomes.append(sign_out_everywhere())

    monkeypatch.setattr(system_endpoint, "_keep_live_recovery_key", carried_then_signed_out)
    try:
        system_endpoint._apply_restore(backup, live)
        outcomes.append(sign_out_everywhere())
    finally:
        pooled.close()

    revoked = _rows(live, "SELECT revoked_at IS NOT NULL FROM auth_sessions") == [(1,)]
    assert len(outcomes) == 2
    for outcome in outcomes:
        assert outcome == "refused" or revoked, outcomes


def test_a_swap_that_fails_leaves_the_live_database_whole_and_writable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2163, item 1: the WAL/SHM go aside before the swap. A swap that fails puts them back, with a
    write still in the log, and lets go of the lock: the live database reads that write and takes
    the next one."""
    backup, live = tmp_path / "backup.db", tmp_path / "balance.db"
    _make_schema(backup)
    _make_schema(live)
    holder = sqlite3.connect(str(live))
    holder.execute("PRAGMA journal_mode = wal")
    holder.execute("PRAGMA wal_autocheckpoint = 0")
    holder.execute("INSERT INTO app_settings (key, value) VALUES ('in_the_log', '1')")
    holder.commit()
    assert live.with_name("balance.db-wal").stat().st_size > 0
    swap = os.replace

    def refused(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        if Path(src) == backup:
            raise OSError("the swap failed")
        swap(src, dst)

    monkeypatch.setattr(system_endpoint.os, "replace", refused)
    try:
        with pytest.raises(OSError, match="the swap failed"):
            system_endpoint._apply_restore(backup, live)
        monkeypatch.undo()
        assert _rows(live, "SELECT value FROM app_settings WHERE key = 'in_the_log'") == [("1",)]
        writer = sqlite3.connect(str(live), timeout=0.2)
        try:
            writer.execute("INSERT INTO app_settings (key, value) VALUES ('after', '1')")
            writer.commit()
        finally:
            writer.close()
    finally:
        holder.close()
    assert _rows(live, "SELECT key FROM app_settings ORDER BY key") == [("after",), ("in_the_log",)]
    assert not [p.name for p in tmp_path.iterdir() if p.name.endswith(".replaced")]


@pytest.mark.asyncio
async def test_a_copy_s_authenticator_that_does_not_open_is_not_reported_while_the_live_one_stays(
    sessions: async_sessionmaker[AsyncSession],
    live: Path,
    tmp_path: Path,
    clock: time_machine.Traveller,
) -> None:
    """#2163, item 6: a restore names what of a copy's secrets did not open under its key and was
    cleared. The copy's authenticator is one of them only where the copy's sign-in comes along; with
    an account live, the live sign-in replaces it, so naming it would send the owner to set up an
    authenticator that never left."""
    from app.services import backup_cipher

    async with _device() as owner:
        secret, _ = await _complete_setup(owner)
        plain = _snapshot(live, tmp_path / "balance_20261004.db")
        recovery_key, public = backup_cipher.new_recovery_key()
        copy = tmp_path / "balance_20261004.copy"
        # Made under another server's key: its authenticator, under this one's, does not open there.
        backup_cipher.encrypt_file(plain, copy, secret_key="another server's key " * 3, recovery_public=public)
        clock.shift(30)
        auth_endpoints._login_history.clear()
        resp = await owner.post(
            "/api/v1/system/restore",
            files={"file": (copy.name, copy.read_bytes(), "application/octet-stream")},
            data={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now(), "recovery_key": recovery_key},
            headers=await _csrf(owner),
        )

        assert resp.status_code == 202, resp.text
        assert "Cleared" not in resp.json()["detail"]
        clock.shift(30)
        assert await _sign_in(owner, PASSWORD, code=pyotp.TOTP(secret).now()) == 200
