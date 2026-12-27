"""The setup is claimed once on SQLite and on PostgreSQL, and fails closed elsewhere (#2625).

#2623 serialised the two setup steps with SQLite's write lock (`BEGIN IMMEDIATE`) and nothing else:
on PostgreSQL two confirms at once both passed, the second replaced the recovery codes the first had
just shown, and the backups' recovery key was made twice. `hold_the_write_lock` now takes a
transaction-scoped advisory lock there (`pg_advisory_xact_lock`) and refuses any other database.

Each race runs the app on a real database, a session (and so a connection) per request, and holds
both requests at the lock until both have read what they read before it: "no account yet", or "not
confirmed yet". Each race also runs once with the protection taken away, and must then go wrong,
so the suite shows on every run that these tests see the race rather than pass by luck:

- with the lock a no-op, two confirms both answer 200 and the first one's codes stop working, and
  of two first runs the second reaches the insert, which only the account's fixed key refuses;
- with the re-read under the lock not fresh (`get_user(db, fresh=True)` without `populate_existing`),
  `/setup` with the account's password re-enrolls the account a concurrent confirm just finished.

On PostgreSQL alone (#2632): each step runs under READ COMMITTED, which the fresh re-read needs, with
`lock_timeout` set; a stuck holder of the lock gets the step 503 `setup.busy` at that timeout, and
without the timeout the step hangs on the holder (the control).

PostgreSQL is reached through `BALANCE_TEST_POSTGRES_URL`, a database of its own per test
(`tests/postgres_database.a_database`, dropped after it); without it, or without asyncpg, those
cases skip, except in ci.yml's `backend-postgres` job, which runs them (`-m postgres`) and fails a
skip. They carry the `postgres` marker.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import contextvars
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from pathlib import Path
from typing import Any

import pyotp
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import create_engine, func, select
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_db, get_overlay_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.core import database
from app.core.config import get_settings
from app.main import app
from app.models.app_setting import AppSetting
from app.models.auth import (
    AuthSession,
    AuthUser,
    AuthWebAuthnCredential,
    LoginAudit,
    PasswordResetToken,
    RecoveryCode,
)
from app.services import auth_service, backup_cipher, backup_recovery_key
from tests import postgres_database
from tests.schema_template import create_schema

pytestmark = pytest.mark.asyncio

TOKEN = "d" * 24 + "0123456789abcdef0123456789abcdef0123456789"  # a fixture, not a real token
HEADER = auth_endpoints.SETUP_TOKEN_HEADER
USERNAME = "owner"
PASSWORD = "supersecret-pass-123"
SETUP = "/api/v1/auth/setup"
CONFIRM = "/api/v1/auth/setup/confirm"

# What the two setup steps touch; the rest of the schema is SQLite's alone (its CHECKs call
# `json_valid`), and these tests are about the lock, not the schema.
_SETUP_TABLES = [
    AuthUser.metadata.tables[model.__tablename__]
    for model in (
        AuthUser, AuthSession, RecoveryCode, AuthWebAuthnCredential, LoginAudit, AppSetting,
        PasswordResetToken,  # setup ends the grant a spent full reset link opened (#2628)
    )
]


@contextlib.asynccontextmanager
async def _sqlite(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    path = tmp_path / "balance.db"
    schema = create_engine(f"sqlite:///{path}")
    create_schema(schema)
    schema.dispose()
    engine = database.build_engine(f"sqlite+aiosqlite:///{path}")
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture(autouse=True)
def _a_fresh_limiter() -> None:
    """The per-address limiter and failure counts are module-level; each race starts unbraked."""
    auth_endpoints._login_history.clear()
    auth_endpoints._failed_passwords.clear()


@pytest_asyncio.fixture(
    params=["sqlite", pytest.param("postgresql", marks=pytest.mark.postgres)]
)
async def on_a_database(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[AsyncClient, async_sessionmaker[AsyncSession]]]:
    """The app on a real database of each dialect, a session per request, with a setup token."""
    if request.param == "sqlite":
        opened = _sqlite(tmp_path)
    else:
        opened = postgres_database.a_database(request, _SETUP_TABLES)
    async with _the_app_on(opened, monkeypatch) as served:
        yield served


@pytest_asyncio.fixture(params=[pytest.param("postgresql", marks=pytest.mark.postgres)])
async def on_postgresql(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[AsyncClient, async_sessionmaker[AsyncSession]]]:
    """`on_a_database`'s PostgreSQL half alone, for what only PostgreSQL has (#2632)."""
    async with _the_app_on(postgres_database.a_database(request, _SETUP_TABLES), monkeypatch) as served:
        yield served


@contextlib.asynccontextmanager
async def _the_app_on(
    opened: contextlib.AbstractAsyncContextManager[AsyncEngine], monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[AsyncClient, async_sessionmaker[AsyncSession]]]:
    async with opened as engine:
        factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)

        async def _get_db() -> AsyncIterator[AsyncSession]:
            async with factory() as db:
                yield db

        app.dependency_overrides[get_db] = _get_db
        app.dependency_overrides[get_overlay_db] = _get_db
        monkeypatch.setattr(get_settings(), "SETUP_TOKEN", TOKEN)
        # A PostgreSQL database has no file beside which the recovery key's copies are sealed.
        monkeypatch.setattr(auth_endpoints.backup_health, "database_path", lambda: None)
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                yield client, factory
        finally:
            app.dependency_overrides.clear()


# Which request a coroutine serves, so the lock below can hold one back until the other is done.
_ROLE: contextvars.ContextVar[str] = contextvars.ContextVar("setup_race_role", default="")


def _as(role: str, call: Coroutine[Any, Any, Response]) -> asyncio.Task[Response]:
    context = contextvars.copy_context()
    context.run(_ROLE.set, role)
    return asyncio.create_task(call, context=context)


def _both_read_before_either_locks(
    monkeypatch: pytest.MonkeyPatch, *, last: str = "", first_done: asyncio.Event | None = None
) -> None:
    """Each request waits at the lock until the other has come that far (or two seconds): both have
    read "no account" or "not confirmed" by then, which is the race. With `last`, that request
    then waits for `first_done` too, so the other one takes the lock first."""
    real: Callable[[AsyncSession], Awaitable[None]] = auth_service.hold_the_write_lock
    arrived: list[None] = []
    both = asyncio.Event()

    async def gated(db: AsyncSession) -> None:
        arrived.append(None)
        if len(arrived) == 2:
            both.set()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(both.wait(), timeout=2)
        if last and _ROLE.get() == last and first_done is not None:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(first_done.wait(), timeout=5)
        await real(db)

    monkeypatch.setattr(auth_service, "hold_the_write_lock", gated)


def _code(resp: Response) -> object:
    detail = resp.json().get("detail")
    return detail.get("code") if isinstance(detail, dict) else detail


async def _begin(client: AsyncClient) -> str:
    resp = await client.post(SETUP, json={"username": USERNAME, "password": PASSWORD}, headers={HEADER: TOKEN})
    assert resp.status_code == 200, resp.status_code
    secret: str = resp.json()["secret"]
    return secret


def _without_the_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_lock(_db: AsyncSession) -> None:
        return None

    monkeypatch.setattr(auth_service, "hold_the_write_lock", no_lock)


def _without_the_fresh_read(monkeypatch: pytest.MonkeyPatch) -> None:
    real = auth_service.get_user

    async def stale(db: AsyncSession, *, fresh: bool = False) -> AuthUser | None:
        return await real(db)

    monkeypatch.setattr(auth_service, "get_user", stale)


async def _two_first_runs(
    client: AsyncClient, factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> tuple[list[Response], int, int]:
    """Two first runs at once: their answers, the inserts they reached, and the account rows."""
    inserts: list[str] = []
    real_create = auth_service.create_user

    async def counted(db: AsyncSession, username: str, password: str) -> AuthUser:
        inserts.append(username)
        return await real_create(db, username, password)

    monkeypatch.setattr(auth_service, "create_user", counted)
    _both_read_before_either_locks(monkeypatch)
    other = {"username": "second", "password": "another-good-pass-456"}
    answers = await asyncio.gather(
        client.post(SETUP, json={"username": USERNAME, "password": PASSWORD}, headers={HEADER: TOKEN}),
        client.post(SETUP, json=other, headers={HEADER: TOKEN}),
    )
    async with factory() as db:
        rows = (await db.execute(select(func.count()).select_from(AuthUser))).scalar_one()
    return list(answers), len(inserts), rows


async def test_two_first_runs_at_once_make_one_account(
    on_a_database: tuple[AsyncClient, async_sessionmaker[AsyncSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    answers, inserts, rows = await _two_first_runs(*on_a_database, monkeypatch)
    assert sorted(a.status_code for a in answers) == [200, 409], [a.status_code for a in answers]
    (refused,) = [a for a in answers if a.status_code == 409]
    assert _code(refused) == "setup.already_claimed"
    # The second stopped at the re-read under the lock: it never reached the insert, which the
    # account's fixed key would otherwise have had to refuse.
    assert (inserts, rows) == (1, 1)


async def test_without_the_lock_both_first_runs_reach_the_insert(
    on_a_database: tuple[AsyncClient, async_sessionmaker[AsyncSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The race above is real: without the lock the second first run gets as far as the insert."""
    _without_the_lock(monkeypatch)
    _answers, inserts, rows = await _two_first_runs(*on_a_database, monkeypatch)
    assert (inserts, rows) == (2, 1)


async def _two_confirms(
    client: AsyncClient, factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> tuple[list[Response], int, bool]:
    """Two confirms at once with the same code: their answers, the recovery keys made, and whether
    the first code an answer showed still signs in."""
    secret = await _begin(client)
    made: list[None] = []
    real_make = backup_recovery_key.make

    async def counted(db: AsyncSession) -> tuple[str, bytes, Any]:
        made.append(None)
        return await real_make(db)

    monkeypatch.setattr(backup_recovery_key, "make", counted)
    body = {"username": USERNAME, "password": PASSWORD, "code": pyotp.TOTP(secret).now()}
    _both_read_before_either_locks(monkeypatch)
    sent = {HEADER: TOKEN}
    answers = list(
        await asyncio.gather(
            client.post(CONFIRM, json=body, headers=sent), client.post(CONFIRM, json=body, headers=sent)
        )
    )
    won = next(a for a in answers if a.status_code == 200)
    async with factory() as db:
        user = await auth_service.get_user(db)
        assert user is not None
        valid = await auth_service.consume_recovery_code(db, user, won.json()["recovery_codes"][0])
        await db.rollback()
    return answers, len(made), valid


async def test_two_confirms_at_once_complete_setup_once(
    on_a_database: tuple[AsyncClient, async_sessionmaker[AsyncSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, factory = on_a_database
    answers, made, valid = await _two_confirms(client, factory, monkeypatch)
    assert sorted(a.status_code for a in answers) == [200, 409], [a.status_code for a in answers]
    (won,) = [a for a in answers if a.status_code == 200]
    shown: list[str] = won.json()["recovery_codes"]
    # The codes the winner showed are the valid ones, and the only ones: the second replaced nothing.
    assert valid is True
    async with factory() as db:
        user = await auth_service.get_user(db)
        assert user is not None and user.totp_enabled
        stored = (
            await db.execute(select(func.count()).select_from(RecoveryCode).where(RecoveryCode.user_id == user.id))
        ).scalar_one()
        assert stored == len(shown)
        # One recovery key was made, and the one stored is the one the winner showed.
        assert made == 1
        row = await db.get(AppSetting, backup_cipher.RECOVERY_KEY_SETTING)
        assert row is not None
        public = base64.b64decode(json.loads(row.value)["public"])
        assert public == backup_cipher.recovery_public(won.json()["recovery_key"])


async def test_without_the_lock_both_confirms_pass_and_the_first_codes_die(
    on_a_database: tuple[AsyncClient, async_sessionmaker[AsyncSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The race above is real: without the lock both confirms answer 200, and the codes the first
    one showed were replaced by the second's (#2625's report)."""
    _without_the_lock(monkeypatch)
    answers, _made, _valid = await _two_confirms(*on_a_database, monkeypatch)
    assert [a.status_code for a in answers] == [200, 200]
    first_codes = answers[0].json()["recovery_codes"]
    _client, factory = on_a_database
    async with factory() as db:
        user = await auth_service.get_user(db)
        assert user is not None
        # Of the two answers' codes at most one set is stored; one of them showed dead codes.
        live = [
            await auth_service.consume_recovery_code(db, user, codes[0])
            for codes in (first_codes, answers[1].json()["recovery_codes"])
        ]
        await db.rollback()
    assert live.count(True) == 1, live


async def _setup_against_a_confirm(
    client: AsyncClient, factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> tuple[Response, Response, bool]:
    """Both read "not confirmed"; the confirm takes the lock first and finishes, then `/setup` with
    the account's password goes on. Their answers, and whether the account still holds the secret
    the owner confirmed."""
    secret = await _begin(client)
    async with factory() as db:
        before = await auth_service.get_user(db)
        assert before is not None
        enrolled = before.totp_secret
    confirmed = asyncio.Event()
    _both_read_before_either_locks(monkeypatch, last="setup", first_done=confirmed)
    confirm = _as(
        "confirm",
        client.post(
            CONFIRM,
            json={"username": USERNAME, "password": PASSWORD, "code": pyotp.TOTP(secret).now()},
            headers={HEADER: TOKEN},
        ),
    )
    confirm.add_done_callback(lambda _task: confirmed.set())
    again = _as(
        "setup",
        client.post(SETUP, json={"username": USERNAME, "password": PASSWORD}, headers={HEADER: TOKEN}),
    )
    finished, restarted = await asyncio.gather(confirm, again)
    async with factory() as db:
        after = await auth_service.get_user(db)
        assert after is not None
        kept = after.totp_enabled and after.totp_secret == enrolled
    return finished, restarted, kept


async def test_setup_with_the_password_against_a_confirm_does_not_re_enroll(
    on_a_database: tuple[AsyncClient, async_sessionmaker[AsyncSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`/setup` must see the finished account under the lock (the fresh re-read) and stop, rather
    than write a new authenticator secret over the one the owner just confirmed."""
    finished, restarted, kept = await _setup_against_a_confirm(*on_a_database, monkeypatch)
    assert (finished.status_code, restarted.status_code) == (200, 409)
    assert kept is True  # the authenticator the owner confirmed still signs in


async def test_without_the_fresh_read_setup_re_enrolls_a_confirmed_account(
    on_a_database: tuple[AsyncClient, async_sessionmaker[AsyncSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The race above is real: re-read from the session's own copy, `/setup` still sees "not
    confirmed" and replaces the secret the owner's authenticator holds."""
    _without_the_fresh_read(monkeypatch)
    finished, restarted, kept = await _setup_against_a_confirm(*on_a_database, monkeypatch)
    assert (finished.status_code, restarted.status_code) == (200, 200)
    assert kept is False


async def test_another_database_refuses_setup_rather_than_run_it_unlocked(
    on_a_database: tuple[AsyncClient, async_sessionmaker[AsyncSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lock's own dialect check, on a connection that names another dialect: 503, no account."""
    client, factory = on_a_database
    real_connection = AsyncSession.connection

    with monkeypatch.context() as patched:

        async def elsewhere(self: AsyncSession, *args: Any, **kwargs: Any) -> Any:
            conn = await real_connection(self, *args, **kwargs)
            patched.setattr(conn.dialect, "name", "mssql")
            return conn

        async def lock_on_it(db: AsyncSession) -> None:
            patched.setattr(AsyncSession, "connection", elsewhere)
            try:
                await real_lock(db)
            finally:
                patched.setattr(AsyncSession, "connection", real_connection)

        real_lock = auth_service.hold_the_write_lock
        patched.setattr(auth_service, "hold_the_write_lock", lock_on_it)
        resp = await client.post(SETUP, json={"username": USERNAME, "password": PASSWORD}, headers={HEADER: TOKEN})
    assert resp.status_code == 503, resp.status_code
    assert _code(resp) == "setup.database_unsupported"
    async with factory() as db:
        assert (await db.execute(select(func.count()).select_from(AuthUser))).scalar_one() == 0


# ── PostgreSQL alone (#2632) ──────────────────────────────────────────────────


async def test_the_setup_steps_run_under_read_committed_with_a_lock_timeout(
    on_postgresql: tuple[AsyncClient, async_sessionmaker[AsyncSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fresh re-read under the advisory lock sees the first request's commit only under READ
    COMMITTED: under REPEATABLE READ or SERIALIZABLE its snapshot is the one taken before the wait.
    So each step's own transaction is asked, right after the lock, what it runs under."""
    client, _factory = on_postgresql
    seen: list[tuple[str, str]] = []
    real_lock = auth_service.hold_the_write_lock

    async def asked(db: AsyncSession) -> None:
        await real_lock(db)
        isolation = (await db.execute(select(func.current_setting("transaction_isolation")))).scalar_one()
        timeout = (await db.execute(select(func.current_setting("lock_timeout")))).scalar_one()
        seen.append((isolation, timeout))

    monkeypatch.setattr(auth_service, "hold_the_write_lock", asked)
    secret = await _begin(client)
    resp = await client.post(
        CONFIRM,
        json={"username": USERNAME, "password": PASSWORD, "code": pyotp.TOTP(secret).now()},
        headers={HEADER: TOKEN},
    )
    assert resp.status_code == 200, resp.status_code
    assert auth_service.SETUP_LOCK_TIMEOUT_MS == 15_000
    assert seen == [("read committed", "15s")] * 2, seen


async def test_the_lock_timeout_ends_with_the_steps_transaction(
    on_postgresql: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """`set_config(…, true)` is `SET LOCAL`: the connection goes back to the pool without it."""
    _client, factory = on_postgresql
    engine = factory.kw["bind"]
    async with engine.connect() as conn:
        async with AsyncSession(bind=conn) as db:
            await auth_service.hold_the_write_lock(db)
            inside = (await db.execute(select(func.current_setting("lock_timeout")))).scalar_one()
            await db.commit()
        after = (await conn.execute(select(func.current_setting("lock_timeout")))).scalar_one()
    assert (inside, after) == ("15s", "0")


@contextlib.asynccontextmanager
async def _a_stuck_holder(factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    """Another transaction holding the setup lock until it is left (a step that never ends)."""
    async with factory() as holder:
        await holder.execute(select(func.pg_advisory_xact_lock(auth_service.SETUP_ADVISORY_LOCK_KEY)))
        try:
            yield holder
        finally:
            await holder.rollback()


async def test_a_stuck_holder_of_the_lock_cannot_hang_a_setup_step(
    on_postgresql: tuple[AsyncClient, async_sessionmaker[AsyncSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the lock held elsewhere, `/setup` gives up at the lock timeout: 503 `setup.busy` with
    `Retry-After`, and no account. Once the holder is gone the same request goes through."""
    client, factory = on_postgresql
    monkeypatch.setattr(auth_service, "SETUP_LOCK_TIMEOUT_MS", 300)
    body = {"username": USERNAME, "password": PASSWORD}
    async with _a_stuck_holder(factory):
        resp = await asyncio.wait_for(client.post(SETUP, json=body, headers={HEADER: TOKEN}), timeout=10)
    assert resp.status_code == 503, resp.status_code
    assert _code(resp) == "setup.busy"
    assert resp.headers.get("Retry-After") == "1"
    async with factory() as db:
        assert (await db.execute(select(func.count()).select_from(AuthUser))).scalar_one() == 0
    assert (await client.post(SETUP, json=body, headers={HEADER: TOKEN})).status_code == 200


async def test_without_the_lock_timeout_a_stuck_holder_hangs_the_step(
    on_postgresql: tuple[AsyncClient, async_sessionmaker[AsyncSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The case above is real: with `lock_timeout` 0 (PostgreSQL's "wait for ever") the step queues
    on the holder's lock, is still waiting a second later, and goes on only when the holder lets go."""
    client, factory = on_postgresql
    monkeypatch.setattr(auth_service, "SETUP_LOCK_TIMEOUT_MS", 0)
    async with _a_stuck_holder(factory) as holder:
        step = asyncio.create_task(
            client.post(SETUP, json={"username": USERNAME, "password": PASSWORD}, headers={HEADER: TOKEN})
        )
        queued = False
        for _ in range(100):  # up to five seconds for the step to reach the lock
            ungranted = select(func.count()).select_from(sa_text("pg_locks")).where(
                sa_text(
                    "locktype = 'advisory' AND NOT granted AND database = "
                    "(SELECT oid FROM pg_database WHERE datname = current_database())"
                )
            )
            if (await holder.execute(ungranted)).scalar_one():
                queued = True
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(1)
        waited = not step.done()
    resp = await asyncio.wait_for(step, timeout=10)
    assert (queued, waited) == (True, True)
    assert resp.status_code == 200, resp.status_code
