"""An unfinished setup cannot be taken from its owner, nor its installation claimed past it (#2625).

While the account exists but its authenticator is not confirmed, `/auth/setup` asks the account's
password. Wrong passwords there counted towards the account's lock, so anyone who reached the wizard
could lock its owner out before they finished. Now they brake the address that sends them (429, the
sign-in's per-address limiter) and never lock the account (the account's own setup brake, a wait
with a ceiling, is `test_setup_asks_the_token_and_brakes_the_account.py`); a braked address is
refused before it queues on the setup's write lock. In the same window `/system/restore` skipped its step-up, since
there is no account to step up as: a crafted database brought its own account in on the machine
token alone. While no account exists, a restore now asks the setup token, as setup does.
"""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pyotp
import pytest
from httpx import AsyncClient, Response
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings
from app.models.auth import AuthUser
from app.services import auth_service
from tests.test_system_endpoints import _make_balance_db

pytestmark = pytest.mark.asyncio

SETUP = "/api/v1/auth/setup"
CONFIRM = "/api/v1/auth/setup/confirm"
HEADER = "X-Setup-Token"
TOKEN = "unfinished-setup-token-0123456789abcdef"
USERNAME = "owner"
PASSWORD = "supersecret-pass-123"
WRONG = "somebody-elses-pass-1"
OWNER_ADDRESS = "198.51.100.7"
GUESSER_ADDRESS = "203.0.113.9"


@pytest.fixture(autouse=True)
def _a_fresh_limiter() -> Iterator[None]:
    """The per-address limiter and failure counts are module-level; each test starts unbraked."""
    auth_endpoints._login_history.clear()
    auth_endpoints._failed_passwords.clear()
    yield
    auth_endpoints._login_history.clear()
    auth_endpoints._failed_passwords.clear()


class _Address:
    """The address every request comes from until the test moves it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = OWNER_ADDRESS
        monkeypatch.setattr(auth_endpoints, "_client_ip", lambda _request: self.now)


@pytest.fixture
def address(monkeypatch: pytest.MonkeyPatch) -> _Address:
    monkeypatch.setattr(get_settings(), "SETUP_TOKEN", TOKEN)
    return _Address(monkeypatch)


@pytest.fixture
def locks(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every time a request takes the setup's write lock."""
    taken: list[str] = []
    real = auth_service.hold_the_write_lock

    async def counted(db: AsyncSession) -> None:
        taken.append("lock")
        await real(db)

    monkeypatch.setattr(auth_service, "hold_the_write_lock", counted)
    return taken


async def _begin(client: AsyncClient, password: str = PASSWORD) -> Response:
    return await client.post(
        SETUP, json={"username": USERNAME, "password": password}, headers={HEADER: TOKEN}
    )


async def _confirm(client: AsyncClient, secret: str, password: str = PASSWORD) -> Response:
    return await client.post(
        CONFIRM,
        json={"username": USERNAME, "password": password, "code": pyotp.TOTP(secret).now()},
        headers={HEADER: TOKEN},
    )


def _share() -> int:
    """Wrong passwords one address may send before it is braked (#2146)."""
    return (get_settings().LOGIN_MAX_FAILED_ATTEMPTS + 1) // 2


async def test_wrong_passwords_from_elsewhere_brake_that_address_and_the_owner_finishes(
    client: AsyncClient, db_session: AsyncSession, address: _Address
) -> None:
    """The issue's reproduction: the owner starts, another address sends N+1 wrong passwords, and
    the owner still sets up and confirms."""
    first = await _begin(client)
    assert first.status_code == 200, first.status_code

    address.now = GUESSER_ADDRESS
    answers = [(await _begin(client, WRONG)).status_code for _ in range(get_settings().LOGIN_MAX_FAILED_ATTEMPTS + 1)]
    assert answers == [401] * _share() + [429] * (len(answers) - _share()), answers

    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    # Counted on the account's setup brake (#2628), below its limit: no wait, and no lock.
    assert user.failed_attempts == _share()
    assert not auth_service.is_locked(user)
    assert auth_service.setup_brake_seconds_left(user) == 0

    address.now = OWNER_ADDRESS
    again = await _begin(client)
    assert again.status_code == 200, again.status_code
    done = await _confirm(client, again.json()["secret"])
    assert done.status_code == 200, done.status_code
    assert client.cookies.get("balance_session") is not None


@pytest.mark.parametrize("step", ["setup", "confirm"])
async def test_an_address_past_its_wrong_passwords_is_refused_before_the_lock(
    client: AsyncClient, address: _Address, locks: list[str], step: str
) -> None:
    secret = (await _begin(client)).json()["secret"]
    address.now = GUESSER_ADDRESS
    for _ in range(_share()):
        resp = await (_begin(client, WRONG) if step == "setup" else _confirm(client, secret, WRONG))
        assert resp.status_code == 401, resp.status_code
    locks.clear()
    resp = await (_begin(client) if step == "setup" else _confirm(client, secret))
    assert resp.status_code == 429, resp.status_code
    assert locks == []


@pytest.mark.parametrize("step", ["setup", "confirm"])
async def test_an_address_past_its_rate_is_refused_before_the_lock(
    client: AsyncClient, address: _Address, locks: list[str], step: str
) -> None:
    secret = (await _begin(client)).json()["secret"]
    address.now = GUESSER_ADDRESS
    for _ in range(auth_endpoints._LOGIN_RATE_LIMIT):
        assert auth_endpoints._check_login_rate(GUESSER_ADDRESS)
    locks.clear()
    resp = await (_begin(client) if step == "setup" else _confirm(client, secret))
    assert resp.status_code == 429, resp.status_code
    assert locks == []


async def test_an_account_gone_between_the_reads_meets_the_first_runs_checks(
    client: AsyncClient, address: _Address, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Seen before the lock, gone under it: the request is a first run now, so it needs the setup
    token and a password off the list before it may insert (#2625)."""
    assert (await _begin(client)).status_code == 200
    real = auth_service.hold_the_write_lock

    async def and_then_gone(db: AsyncSession) -> None:
        await real(db)
        await db.execute(delete(AuthUser))

    monkeypatch.setattr(auth_service, "hold_the_write_lock", and_then_gone)
    body = {"username": USERNAME, "password": PASSWORD}
    resp = await client.post(SETUP, json=body)
    assert resp.status_code == 403, resp.status_code
    assert resp.json()["detail"]["code"] == "setup.token_required"
    resp = await client.post(SETUP, json={**body, "password": "Balance2026!"}, headers={HEADER: TOKEN})
    assert resp.status_code == 422, resp.status_code
    assert resp.json()["detail"]["code"] == "password.guessable"


# ── /system/restore while no account exists ──────────────────────────────────────────────


@pytest.fixture
def restore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict[str, tuple[str, bytes, str]]]:
    """A live database and an upload with accounts of its own; nothing restarts."""
    live = tmp_path / "balance.db"
    _make_balance_db(live, "014")
    upload = tmp_path / "upload.db"
    _make_balance_db(upload, "014", account_rows=3)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)

    async def _nothing() -> None:
        return None

    monkeypatch.setattr(system_endpoint, "_delayed_exit", _nothing)
    monkeypatch.setattr(system_endpoint, "_delayed_restart", _nothing)
    return live, {"file": ("backup.db", upload.read_bytes(), "application/octet-stream")}


async def test_a_restore_before_setup_without_the_token_replaces_nothing(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    restore: tuple[Path, dict[str, tuple[str, bytes, str]]],
) -> None:
    live, files = restore
    monkeypatch.setattr(get_settings(), "SETUP_TOKEN", TOKEN)
    before = live.read_bytes()
    resp = await client.post("/api/v1/system/restore", files=files)
    assert resp.status_code == 403, resp.status_code
    assert resp.json()["detail"]["code"] == "setup.token_required"
    resp = await client.post("/api/v1/system/restore", files=files, headers={HEADER: "not-the-token"})
    assert resp.status_code == 403, resp.status_code
    assert live.read_bytes() == before

    resp = await client.post("/api/v1/system/restore", files=files, headers={HEADER: TOKEN})
    assert resp.status_code == 202, resp.status_code
    assert live.read_bytes() != before


async def test_a_cloud_restore_before_setup_without_a_token_is_refused(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    restore: tuple[Path, dict[str, tuple[str, bytes, str]]],
) -> None:
    live, files = restore
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)
    monkeypatch.setattr(get_settings(), "SETUP_TOKEN", "")
    before = live.read_bytes()
    resp = await client.post("/api/v1/system/restore", files=files)
    assert resp.status_code == 403, resp.status_code
    assert resp.json()["detail"]["code"] == "setup.token_not_configured"
    assert live.read_bytes() == before


async def test_a_self_hosted_restore_before_setup_without_a_token_is_unchanged(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    restore: tuple[Path, dict[str, tuple[str, bytes, str]]],
) -> None:
    """No SETUP_TOKEN on a self-hosted installation: its setup is open to its first visitor, and so
    is its restore before setup, as before."""
    _live, files = restore
    monkeypatch.setattr(get_settings(), "SETUP_TOKEN", "")
    resp = await client.post("/api/v1/system/restore", files=files)
    assert resp.status_code == 202, resp.status_code
