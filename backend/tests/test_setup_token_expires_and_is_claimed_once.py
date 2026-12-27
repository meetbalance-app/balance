"""The activation link's token ends, can be checked first, and opens one setup only (#2623).

Part 1 (#2467) made the setup token the one way into a new installation. This part closes what it
left open. The token can carry an end, `SETUP_TOKEN_EXPIRES_AT`: past it the right token is refused
as `setup.token_expired`, a value that does not parse counts as expired, and only the token's holder
learns the difference. `/auth/status` says whether the wizard needs the link
(`setup_token_required`), and `POST /auth/setup/check` answers whether a link's token opens setup
before the wizard shows. And the setup is claimed once: two first runs at once, or two confirms,
used to both pass the "no account yet" check; now the second answers 409, and the recovery codes
the first one showed stay the valid ones. Those two run against a real SQLite file, a session each,
as two requests do, and against a real PostgreSQL (marked `postgres`, tests/postgres_database.py),
which ci.yml's backend-postgres job runs (#2625).
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pyotp
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_db, get_overlay_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.core import database
from app.core.config import get_settings
from app.main import app
from app.models.app_setting import AppSetting
from app.models.auth import AuthUser, RecoveryCode
from app.services import auth_service
from tests import postgres_database
from tests.schema_template import create_schema

pytestmark = pytest.mark.asyncio

TOKEN = "f" * 24 + "0123456789abcdef0123456789abcdef0123456789"  # a fixture, not a real token
OTHER = "e" * 24 + "0123456789abcdef0123456789abcdef0123456789"
USERNAME = "owner"
PASSWORD = "supersecret-pass-123"
STATUS = "/api/v1/auth/status"
SETUP = "/api/v1/auth/setup"
CONFIRM = "/api/v1/auth/setup/confirm"
CHECK = "/api/v1/auth/setup/check"
HEADER = auth_endpoints.SETUP_TOKEN_HEADER


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


PAST = _iso(datetime.now(UTC) - timedelta(minutes=1))
FUTURE = _iso(datetime.now(UTC) + timedelta(days=7))


@pytest.fixture
def with_token(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """After the client: its fixtures start every test from fresh settings."""
    monkeypatch.setattr(get_settings(), "SETUP_TOKEN", TOKEN)


@pytest.fixture
def expires(with_token: None, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    def _set(value: str) -> None:
        monkeypatch.setattr(get_settings(), "SETUP_TOKEN_EXPIRES_AT", value)

    return _set


def _credentials() -> dict[str, str]:
    return {"username": USERNAME, "password": PASSWORD}


def _code(resp: Response) -> object:
    detail = resp.json().get("detail")
    return detail.get("code") if isinstance(detail, dict) else detail


async def _accounts(db: AsyncSession) -> int:
    return int((await db.execute(select(func.count()).select_from(AuthUser))).scalar_one())


async def _set_up(client: AsyncClient, headers: dict[str, str]) -> None:
    begin = await client.post(SETUP, json=_credentials(), headers=headers)
    assert begin.status_code == 200, begin.text
    code = pyotp.TOTP(begin.json()["secret"]).now()
    confirm = await client.post(CONFIRM, json={**_credentials(), "code": code}, headers=headers)
    assert confirm.status_code == 200, confirm.text


# ── The expiry ────────────────────────────────────────────────────────────────────────────────


async def test_past_its_end_the_right_token_is_refused_as_expired(
    client: AsyncClient, db_session: AsyncSession, expires: Callable[[str], None]
) -> None:
    expires(PAST)
    for path, body in ((SETUP, _credentials()), (CONFIRM, {**_credentials(), "code": "123456"})):
        resp = await client.post(path, json=body, headers={HEADER: TOKEN})
        assert resp.status_code == 403 and _code(resp) == "setup.token_expired", (path, resp.text)
    assert await _accounts(db_session) == 0


async def test_before_its_end_the_token_sets_up(
    client: AsyncClient, expires: Callable[[str], None]
) -> None:
    expires(FUTURE)
    await _set_up(client, {HEADER: TOKEN})


@pytest.mark.parametrize("stamp", ["2026-10-30T12:00:00", "2026-10-30T14:00:00+02:00"])
async def test_an_end_without_an_offset_is_utc_and_one_with_it_is_kept(
    client: AsyncClient, expires: Callable[[str], None], stamp: str
) -> None:
    """Both name 12:00 UTC: refused from that minute on, open the minute before."""
    expires(stamp)
    noon = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
    assert auth_endpoints._setup_token_expired(noon - timedelta(minutes=1)) is False
    assert auth_endpoints._setup_token_expired(noon) is True


async def test_an_end_that_does_not_parse_fails_closed_and_never_logs_the_value(
    client: AsyncClient,
    db_session: AsyncSession,
    expires: Callable[[str], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    bad = "next-tuesday-ish"
    expires(bad)
    with caplog.at_level(logging.INFO):
        resp = await client.post(SETUP, json=_credentials(), headers={HEADER: TOKEN})
    assert resp.status_code == 403 and _code(resp) == "setup.token_expired", resp.text
    assert await _accounts(db_session) == 0
    everything = "\n".join(r.getMessage() for r in caplog.records)
    assert "expiry time is not an ISO 8601 time" in everything
    assert bad not in everything and TOKEN not in everything


async def test_only_the_tokens_holder_learns_that_it_expired(
    client: AsyncClient, expires: Callable[[str], None]
) -> None:
    expires(PAST)
    for presented in ({}, {HEADER: OTHER}):
        resp = await client.post(SETUP, json=_credentials(), headers=presented)
        assert resp.status_code == 403 and _code(resp) == "setup.token_required", resp.text


async def test_an_expired_token_is_a_security_event_without_the_token(
    client: AsyncClient, expires: Callable[[str], None], caplog: pytest.LogCaptureFixture
) -> None:
    expires(PAST)
    with caplog.at_level(logging.INFO):
        resp = await client.post(SETUP, json=_credentials(), headers={HEADER: TOKEN})
    assert resp.status_code == 403, resp.text
    events = [r.getMessage() for r in caplog.records if r.name == "app.security"]
    assert len(events) == 1 and "kind=setup_token_expired" in events[0], events
    assert TOKEN not in "\n".join(r.getMessage() for r in caplog.records)


async def test_without_an_end_the_token_is_as_before(client: AsyncClient, with_token: None) -> None:
    assert get_settings().SETUP_TOKEN_EXPIRES_AT == ""
    await _set_up(client, {HEADER: TOKEN})


async def test_the_token_of_another_installation_is_refused(
    client: AsyncClient, db_session: AsyncSession, expires: Callable[[str], None]
) -> None:
    """A welcome link for another tenant carries a well-formed token that is not this one's."""
    expires(FUTURE)
    for path in (SETUP, CHECK):
        resp = await client.post(path, json=_credentials(), headers={HEADER: OTHER})
        assert resp.status_code == 403 and _code(resp) == "setup.token_required", (path, resp.text)
    assert await _accounts(db_session) == 0


async def test_a_token_used_once_opens_nothing_after_setup(
    client: AsyncClient, expires: Callable[[str], None]
) -> None:
    expires(FUTURE)
    await _set_up(client, {HEADER: TOKEN})
    again = await client.post(
        SETUP, json={"username": "stranger", "password": "somebody-elses-pass-1"}, headers={HEADER: TOKEN}
    )
    assert again.status_code == 409, again.text
    check = await client.post(CHECK, headers={HEADER: TOKEN})
    assert check.status_code == 409 and _code(check) == "setup.already_complete", check.text


# ── /auth/status says whether the wizard needs the link ───────────────────────────────────────


async def test_status_asks_the_link_until_setup_is_finished(
    client: AsyncClient, with_token: None
) -> None:
    assert (await client.get(STATUS)).json()["setup_token_required"] is True
    begin = await client.post(SETUP, json=_credentials(), headers={HEADER: TOKEN})
    assert begin.status_code == 200, begin.text
    # A first run cut short still asks the link, and the account's password besides (#2628).
    assert (await client.get(STATUS)).json()["setup_token_required"] is True
    confirm = await client.post(
        CONFIRM,
        json={**_credentials(), "code": pyotp.TOTP(begin.json()["secret"]).now()},
        headers={HEADER: TOKEN},
    )
    assert confirm.status_code == 200, confirm.text
    assert (await client.get(STATUS)).json()["setup_token_required"] is False


async def test_status_asks_no_link_on_a_self_hosted_box_without_a_token(client: AsyncClient) -> None:
    assert (await client.get(STATUS)).json()["setup_token_required"] is False


async def test_status_asks_the_link_on_a_cloud_tenant_without_a_token(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    assert (await client.get(STATUS)).json()["setup_token_required"] is True


# ── POST /auth/setup/check ────────────────────────────────────────────────────────────────────


async def test_check_answers_204_for_the_right_token_and_changes_nothing(
    client: AsyncClient,
    db_session: AsyncSession,
    expires: Callable[[str], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    expires(FUTURE)
    with caplog.at_level(logging.INFO):
        resp = await client.post(CHECK, headers={HEADER: TOKEN})
    assert resp.status_code == 204 and resp.content == b"", resp.text
    assert await _accounts(db_session) == 0
    events = [r.getMessage() for r in caplog.records if r.name == "app.security"]
    assert len(events) == 1 and "kind=setup_token_checked" in events[0], events
    assert TOKEN not in "\n".join(r.getMessage() for r in caplog.records)


@pytest.mark.parametrize(
    ("presented", "expiry", "code", "event"),
    [
        (None, FUTURE, "setup.token_required", "setup_token_refused"),
        (OTHER, FUTURE, "setup.token_required", "setup_token_refused"),
        (TOKEN, PAST, "setup.token_expired", "setup_token_expired"),
        (TOKEN, "not-a-time", "setup.token_expired", "setup_token_expired"),
    ],
    # Fixed ids: the times are read from the clock, and every xdist worker must collect the same.
    ids=["no-token", "another-token", "expired", "unparseable-end"],
)
async def test_check_refuses_with_the_setups_own_codes(
    client: AsyncClient,
    expires: Callable[[str], None],
    caplog: pytest.LogCaptureFixture,
    presented: str | None,
    expiry: str,
    code: str,
    event: str,
) -> None:
    expires(expiry)
    headers = {HEADER: presented} if presented is not None else {}
    with caplog.at_level(logging.INFO):
        resp = await client.post(CHECK, headers=headers)
    assert resp.status_code == 403 and _code(resp) == code, resp.text
    events = [r.getMessage() for r in caplog.records if r.name == "app.security"]
    assert len(events) == 1 and f"kind={event}" in events[0], events
    everything = "\n".join(r.getMessage() for r in caplog.records)
    assert TOKEN not in everything and OTHER not in everything


async def test_check_on_a_cloud_tenant_without_a_token_says_not_configured(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    resp = await client.post(CHECK, headers={HEADER: TOKEN})
    assert resp.status_code == 403 and _code(resp) == "setup.token_not_configured", resp.text


async def test_check_on_a_self_hosted_box_without_a_token_is_open(client: AsyncClient) -> None:
    resp = await client.post(CHECK)
    assert resp.status_code == 204, resp.text


async def test_check_answers_409_once_setup_is_finished(client: AsyncClient, with_token: None) -> None:
    begin = await client.post(SETUP, json=_credentials(), headers={HEADER: TOKEN})
    assert begin.status_code == 200, begin.text
    # An unfinished setup still asks the link (#2628): the check accepts it.
    assert (await client.post(CHECK, headers={HEADER: TOKEN})).status_code == 204
    confirm = await client.post(
        CONFIRM,
        json={**_credentials(), "code": pyotp.TOTP(begin.json()["secret"]).now()},
        headers={HEADER: TOKEN},
    )
    assert confirm.status_code == 200, confirm.text
    resp = await client.post(CHECK, headers={HEADER: TOKEN})
    assert resp.status_code == 409 and _code(resp) == "setup.already_complete", resp.text


async def test_check_is_braked_on_every_call(client: AsyncClient, with_token: None) -> None:
    """Right or wrong, each check spends from the sign-in's per-address brake: no free oracle."""
    limit = auth_endpoints._LOGIN_RATE_LIMIT
    for n in range(limit):
        resp = await client.post(CHECK, headers={HEADER: TOKEN if n % 2 else OTHER})
        assert resp.status_code in (204, 403), resp.text
    resp = await client.post(CHECK, headers={HEADER: TOKEN})
    assert resp.status_code == 429, resp.text


# ── One claim, under concurrency, on a real SQLite file and a real PostgreSQL ─────────────────

# What setup and its confirm touch: the account tables and the settings the app reads on the way.
_SETUP_TABLES = [
    table
    for table in AuthUser.metadata.sorted_tables
    if table.name.startswith("auth_") or table.name in {"login_audit", AppSetting.__tablename__}
]


@contextlib.asynccontextmanager
async def _sqlite_file(path: Path) -> AsyncIterator[AsyncEngine]:
    schema = create_engine(f"sqlite:///{path}")
    create_schema(schema)
    schema.dispose()
    engine = database.build_engine(f"sqlite+aiosqlite:///{path}")
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
async def on_a_file(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[AsyncClient, async_sessionmaker[AsyncSession]]]:
    """The app on a SQLite file, or on a PostgreSQL database of its own, through the engine
    `core/database` builds, a session per request."""
    if request.param == "postgres":
        opened = postgres_database.a_database(request, _SETUP_TABLES)
    else:
        opened = _sqlite_file(tmp_path / "balance.db")
    async with opened as engine:
        factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)

        async def _get_db() -> AsyncIterator[AsyncSession]:
            async with factory() as db:
                yield db

        app.dependency_overrides[get_db] = _get_db
        app.dependency_overrides[get_overlay_db] = _get_db
        monkeypatch.setattr(get_settings(), "SETUP_TOKEN", TOKEN)
        auth_endpoints._login_history.clear()
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                yield client, factory
        finally:
            app.dependency_overrides.clear()


def _both_read_before_either_locks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each request waits at the lock until the other has come that far (or half a second): both
    have read "no account" or "not confirmed" by then, which is the race."""
    real: Callable[[AsyncSession], Awaitable[None]] = auth_service.hold_the_write_lock
    arrived: list[None] = []
    both = asyncio.Event()

    async def gated(db: AsyncSession) -> None:
        arrived.append(None)
        if len(arrived) == 2:
            both.set()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(both.wait(), timeout=0.5)
        await real(db)

    monkeypatch.setattr(auth_service, "hold_the_write_lock", gated)


async def test_two_first_runs_at_once_make_one_account(
    on_a_file: tuple[AsyncClient, async_sessionmaker[AsyncSession]], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, factory = on_a_file
    _both_read_before_either_locks(monkeypatch)
    answers = await asyncio.gather(
        client.post(SETUP, json=_credentials(), headers={HEADER: TOKEN}),
        client.post(SETUP, json={"username": "second", "password": "another-good-pass-456"}, headers={HEADER: TOKEN}),
    )
    assert sorted(a.status_code for a in answers) == [200, 409], [a.text for a in answers]
    (refused,) = [a for a in answers if a.status_code == 409]
    assert _code(refused) == "setup.already_claimed", refused.text
    (won,) = [a for a in answers if a.status_code == 200]
    async with factory() as db:
        users = (await db.execute(select(AuthUser))).scalars().all()
    assert len(users) == 1
    # The account's enrollment is the winner's: its secret confirms it.
    winner = _credentials() if answers[0] is won else {"username": "second", "password": "another-good-pass-456"}
    confirm = await client.post(
        CONFIRM, json={**winner, "code": pyotp.TOTP(won.json()["secret"]).now()}, headers={HEADER: TOKEN}
    )
    assert confirm.status_code == 200, confirm.text


async def test_two_confirms_at_once_complete_setup_once(
    on_a_file: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, factory = on_a_file
    begin = await client.post(SETUP, json=_credentials(), headers={HEADER: TOKEN})
    assert begin.status_code == 200, begin.text
    body = {**_credentials(), "code": pyotp.TOTP(begin.json()["secret"]).now()}
    _both_read_before_either_locks(monkeypatch)
    sent = {HEADER: TOKEN}
    answers = await asyncio.gather(
        client.post(CONFIRM, json=body, headers=sent), client.post(CONFIRM, json=body, headers=sent)
    )
    assert sorted(a.status_code for a in answers) == [200, 409], [a.text for a in answers]
    (won,) = [a for a in answers if a.status_code == 200]
    shown = won.json()["recovery_codes"]
    async with factory() as db:
        user = await auth_service.get_user(db)
        assert user is not None and user.totp_enabled
        stored = (
            await db.execute(select(func.count()).select_from(RecoveryCode).where(RecoveryCode.user_id == user.id))
        ).scalar_one()
        assert stored == len(shown)
        # The codes the winner showed are the valid ones: the second confirm replaced nothing.
        assert await auth_service.consume_recovery_code(db, user, shown[0]) is True
        await db.commit()


async def test_a_second_account_row_is_refused_by_its_key(
    on_a_file: tuple[AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """Below the lock, the one account's fixed key: a second insert, whatever wrote it, collides."""
    _client, factory = on_a_file
    async with factory() as db:
        await auth_service.create_user(db, USERNAME, PASSWORD)
        await db.commit()
    async with factory() as db:
        db.add(AuthUser(id=auth_service.ONE_ACCOUNT_ID, username="second", password_hash="x"))
        with pytest.raises(IntegrityError):
            await db.commit()
