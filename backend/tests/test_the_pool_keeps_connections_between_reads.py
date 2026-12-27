"""The app keeps a small pool of connections to its database file (#2087).

Under NullPool every session opened a new SQLite connection, and each new connection parses the
whole schema on its first statement: 178,542 characters and 67 triggers, 12.4 ms on a full ledger,
and an authenticated read opened two (the session touch commits, the route reads on a new one).
The owner's decision of 6 October 2026 is a small pool instead. These tests run the app on a
database FILE with the engine `core/database.py` builds for one, and hold the pool to four things:

  1. after the first reads, an authenticated read opens no connection at all;
  2. the one-second lock budget a best-effort commit sets does not travel with a pooled connection
     into the next request;
  3. a restore swaps the file, and the very next read, and the restore's own activity row, are on
     the restored file, not on the one a pooled connection still holds open;
  4. `:memory:` and the demo keep a connection per session: each in-memory connection is a database
     of its own, as the suite expects, and the demo's file is replaced by another process.
"""
from __future__ import annotations

import sqlite3
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pyotp
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool

from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import system as system_endpoint
from app.core import database
from app.main import app
from app.models.app_setting import AppSetting
from tests.schema_template import create_schema
from tests.test_auth_flow import PASSWORD, _complete_setup

pytestmark = pytest.mark.asyncio

#: Three authenticated reads of the dashboard's: a settings list, the accounts and the envelopes,
#: which opened three connections under NullPool.
READS = ("/api/v1/categories", "/api/v1/accounts", "/api/v1/budgets/envelopes")


def _make_schema(path: Path) -> None:
    """The app's tables and triggers, and the schema version a restore compares."""
    engine = create_engine(f"sqlite:///{path}")
    create_schema(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        conn.exec_driver_sql("INSERT INTO alembic_version VALUES ('head')")
    engine.dispose()


class _Opened:
    """Counts the connections an engine opens."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.count = 0
        event.listen(engine.sync_engine, "connect", self._opened)

    def _opened(self, _dbapi_conn: Any, _record: Any) -> None:
        self.count += 1


@pytest.fixture
def live(tmp_path: Path) -> Path:
    path = tmp_path / "balance.db"
    _make_schema(path)
    return path


@pytest_asyncio.fixture
async def pooled(live: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncEngine]:
    """The app on `live`, through the engine `core/database.py` builds for a file: every module that
    opens `AsyncSessionLocal` gets a factory on it, and `database.engine` IS it, so the restore's
    dispose reaches the pool the reads use. No dependency override: the app's own `get_db`."""
    engine = database.build_engine(f"sqlite+aiosqlite:///{live}")
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    real = database.AsyncSessionLocal
    for module in list(sys.modules.values()):
        if module is not None and getattr(module, "AsyncSessionLocal", None) is real:
            monkeypatch.setattr(module, "AsyncSessionLocal", factory)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()
    try:
        yield engine
    finally:
        await engine.dispose()


def _device() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_an_authenticated_read_opens_no_connection_once_the_pool_is_warm(pooled: AsyncEngine) -> None:
    opened = _Opened(pooled)
    async with _device() as owner:
        await _complete_setup(owner)
        for path in READS:
            assert (await owner.get(path)).status_code == 200, path
        assert opened.count >= 1, "the first reads open the pool's connections"

        per_read: dict[str, int] = {}
        for path in READS:
            before = opened.count
            assert (await owner.get(path)).status_code == 200, path
            per_read[path] = opened.count - before
    assert per_read == dict.fromkeys(READS, 0), f"connections opened per authenticated read: {per_read}"


async def test_a_short_lock_budget_stays_with_its_statement(pooled: AsyncEngine) -> None:
    """`commit_best_effort` and the session touch set a one-second budget on the connection their
    commit uses. NullPool closed that connection; a pooled one goes back to the next request, whose
    write must still wait the full fifteen seconds for a lock."""
    opened = _Opened(pooled)
    sessions = async_sessionmaker(bind=pooled, expire_on_commit=False)
    async with sessions() as db:
        await db.execute(text("PRAGMA busy_timeout = 1000"))
        await db.commit()
    async with sessions() as db:
        budget = (await db.execute(text("PRAGMA busy_timeout"))).scalar_one()
    assert opened.count == 1, "the second session reused the first one's connection"
    assert budget == 15000


async def test_the_read_after_a_restore_reads_the_restored_file(
    pooled: AsyncEngine, live: Path, tmp_path: Path
) -> None:
    sessions = async_sessionmaker(bind=pooled, expire_on_commit=False)
    async with _device() as owner:
        secret, _ = await _complete_setup(owner)
        backup = tmp_path / "balance_20261006.db"
        conn = sqlite3.connect(str(live))
        try:
            conn.execute("VACUUM INTO ?", (str(backup),))
        finally:
            conn.close()
        async with sessions() as db:
            db.add(AppSetting(key="written_after_the_backup", value="1"))
            await db.commit()
        for path in READS:
            assert (await owner.get(path)).status_code == 200, path
        assert pooled.sync_engine.pool.checkedin() > 0, "the pool holds connections on the old file"

        csrf = (await owner.get("/api/v1/auth/me")).json()["csrf_token"]
        auth_endpoints._login_history.clear()
        resp = await owner.post(
            "/api/v1/system/restore",
            files={"file": (backup.name, backup.read_bytes(), "application/octet-stream")},
            data={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
            headers={"X-CSRF-Token": csrf},
        )
        assert resp.status_code == 202, resp.text

        async with sessions() as db:
            after = await db.scalar(select(AppSetting.value).where(AppSetting.key == "written_after_the_backup"))
        assert after is None, "the next read is on the restored file"
        # The restore's activity row and this session's renewed sign-in went into the restored file.
        conn = sqlite3.connect(str(live))
        try:
            events = [event for (event,) in conn.execute("SELECT event FROM activity_events")]
        finally:
            conn.close()
        assert "backup.restored" in events
        assert (await owner.get("/api/v1/auth/me")).status_code == 200


async def test_memory_keeps_a_database_per_session() -> None:
    """The suite's in-memory URL: each connection is a database of its own, and the suite's own
    session reaches the app's code through `own_session`, not through a pool the app shares."""
    engine = database.build_engine("sqlite+aiosqlite:///:memory:")
    try:
        assert isinstance(engine.sync_engine.pool, NullPool)
        async with engine.connect() as conn:
            await conn.execute(text("CREATE TABLE only_here (id INTEGER)"))
        async with engine.connect() as conn:
            tables = (await conn.execute(text("SELECT name FROM sqlite_master WHERE name = 'only_here'"))).all()
        assert tables == []
    finally:
        await engine.dispose()


def _reseed(path: Path, value: str) -> None:
    """What `scripts/seed_demo_db.py` does to the demo's file: removed, then made anew."""
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE seed (value TEXT)")
        conn.execute("INSERT INTO seed VALUES (?)", (value,))
        conn.commit()
    finally:
        conn.close()


async def _seeded(engine: AsyncEngine) -> object:
    async with engine.connect() as conn:
        return (await conn.execute(text("SELECT value FROM seed"))).scalar_one()


async def test_the_demo_reads_the_file_its_reseed_put_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The demo backend's file is replaced every night by a seed the main backend runs in a process
    of its own, which can dispose no pool here: the demo keeps a connection per session, so the
    first read after the reseed is on the new file."""
    monkeypatch.setattr(database.settings, "DEMO_INSTANCE", True)
    monkeypatch.setenv("BALANCE_DEMO_SUBPROCESS", "1")
    path = tmp_path / "balance_demo.db"
    _reseed(path, "yesterday")
    engine = database.build_engine(f"sqlite+aiosqlite:///{path}")
    try:
        assert await _seeded(engine) == "yesterday"
        _reseed(path, "today")
        assert await _seeded(engine) == "today"
    finally:
        await engine.dispose()
