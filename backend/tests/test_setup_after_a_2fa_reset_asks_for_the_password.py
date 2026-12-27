"""After `scripts/reset_2fa` the setup screen asks for the account's own password (#1614).

The reset keeps the password and drops the account back to the setup wizard. `/auth/setup` then
set whatever password it was handed on an account whose authenticator was not confirmed, renamed
the account and returned a new authenticator secret, and `/setup/confirm` turned that into a
session: whoever reached the screen between the reset and the owner took the account, and the
owner's password stopped working. Setup now restarts enrollment only for the password the account
has, braked like the login; a brand-new install, with no account yet, is set up as before.

BRAKED PER ADDRESS, NEVER LOCKED (#1978, #2625): `/auth/status` tells anyone that the wizard is
open. #1978 counted a wrong password on either step towards the account's lock as well, but that
let anyone who reached the wizard lock its owner out of finishing it, since before 2FA is confirmed
the wizard is the only way in. A wrong password now brakes the address that sent it (429 past its
share), the account itself is never locked here, and the owner finishes setup from their own.
Guesses spread over many addresses meet the account's setup brake instead (#2628): a wait that
never passes the lockout's minutes, after which the owner's own password goes through.

The reset here is the script's own `_reset`, run against the test database.
"""
from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import timedelta

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.core import password_policy, security
from app.core.config import get_settings
from app.models.auth import AuthUser, LoginAudit
from app.services import auth_service
from scripts import reset_2fa
from tests.conftest import TestAsyncSessionLocal

pytestmark = pytest.mark.asyncio

USERNAME = "owner"
PASSWORD = "supersecret-pass-123"
STRANGER = "somebody-elses-pass-1"


async def _set_up(client: AsyncClient) -> str:
    """Both wizard steps with the owner's name and password; the authenticator's secret back."""
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    secret: str = resp.json()["secret"]
    resp = await client.post(
        "/api/v1/auth/setup/confirm",
        json={"username": USERNAME, "password": PASSWORD, "code": pyotp.TOTP(secret).now()},
    )
    assert resp.status_code == 200, resp.text
    return secret


async def _reset_2fa(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The host-side reset, then a visitor with no session and an unspent brake.

    The request session may still hold the user it loaded (the test factory does not expire on
    commit), so it is told to read the row again; in the app every request opens its own session.
    """
    monkeypatch.setattr(reset_2fa, "AsyncSessionLocal", TestAsyncSessionLocal)
    assert await reset_2fa._reset() == 0
    db.expire_all()
    client.cookies.clear()
    auth_endpoints._login_history.clear()
    status = (await client.get("/api/v1/auth/status")).json()
    assert status["setup_complete"] is False  # the wizard is open again


async def test_after_a_reset_setup_without_the_current_password_is_refused(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _set_up(client)
    await _reset_2fa(client, db_session, monkeypatch)

    begin = await client.post(
        "/api/v1/auth/setup", json={"username": "somebody", "password": STRANGER}
    )
    assert begin.status_code == 401, begin.text
    confirm = await client.post(
        "/api/v1/auth/setup/confirm",
        json={"username": "somebody", "password": STRANGER, "code": "123456"},
    )
    assert confirm.status_code == 401, confirm.text
    assert client.cookies.get("balance_session") is None

    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    assert user.username == USERNAME
    assert security.verify_password(user.password_hash, PASSWORD)
    assert user.totp_secret is None
    assert user.totp_enabled is False
    audit = (await db_session.execute(select(LoginAudit.event, LoginAudit.success))).all()
    assert [tuple(row) for row in audit].count(("setup_refused", False)) == 2


async def test_after_a_reset_setup_with_the_current_password_works(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _set_up(client)
    await _reset_2fa(client, db_session, monkeypatch)

    await _set_up(client)

    status = (await client.get("/api/v1/auth/status")).json()
    assert status["setup_complete"] is True
    assert status["authenticated"] is True
    assert status["username"] == USERNAME


@pytest.mark.parametrize("name", ["SuperSecret-Pass", "supersecretpass123"])
async def test_after_a_reset_a_new_name_may_not_spell_the_kept_password(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """The wizard renames the account to the name it is handed (#2103). The kept password is not
    judged again (#2027), but a name whose letters are its letters is refused, as it is for a new
    account, and the account keeps its name; a name of its own goes through. The refusal has a code
    of its own (#2146): another name is the remedy here, since the wizard takes no other password,
    and the guessable password's "choose another one" sent the reader into wrong passwords."""
    await _set_up(client)
    await _reset_2fa(client, db_session, monkeypatch)

    resp = await client.post("/api/v1/auth/setup", json={"username": name, "password": PASSWORD})
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == password_policy.SPELLED_NAME == "username.spelled_by_password"
    db_session.expire_all()
    assert (await db_session.execute(select(AuthUser.username))).scalar_one() == USERNAME

    resp = await client.post("/api/v1/auth/setup", json={"username": "household", "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    assert (await db_session.execute(select(AuthUser.username))).scalar_one() == "household"


@pytest.mark.parametrize("name", [USERNAME, "Owner"])
async def test_after_a_reset_a_kept_password_that_spells_its_own_name_still_sets_up(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """An account set up before the policy (#2037) can hold a password that spells its own name,
    and the login takes that pair. The wizard after a reset takes it too, under the same name or
    the same letters (#2103): refusing it adds nothing a guesser lacked and locks the owner out."""
    kept = "Owner-1984-2026!"
    await _set_up(client)
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    user.password_hash = security.hash_password(kept)
    await db_session.commit()
    await _reset_2fa(client, db_session, monkeypatch)

    resp = await client.post("/api/v1/auth/setup", json={"username": name, "password": kept})
    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    assert (await db_session.execute(select(AuthUser.username))).scalar_one() == name


async def test_guessing_the_password_there_is_braked_like_the_login(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _set_up(client)
    await _reset_2fa(client, db_session, monkeypatch)

    # From one address: its share of the account's limit, then that address is refused as at the
    # sign-in (#2146), and the address's own brake still stops it.
    share = (get_settings().LOGIN_MAX_FAILED_ATTEMPTS + 1) // 2
    for attempt in range(1, auth_endpoints._LOGIN_RATE_LIMIT + 1):
        resp = await client.post(
            "/api/v1/auth/setup", json={"username": USERNAME, "password": STRANGER}
        )
        assert resp.status_code == (401 if attempt <= share else 429), (attempt, resp.text)
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 429, resp.text


def _addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every request from an address of its own, as a guesser with many would send them."""

    def numbered() -> Iterator[str]:
        n = 0
        while True:
            n += 1
            yield f"203.0.113.{n % 250 + 1}"

    addresses = numbered()
    monkeypatch.setattr(auth_endpoints, "_client_ip", lambda _request: next(addresses))


async def test_guessing_from_many_addresses_never_locks_the_account(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Wrong passwords on either step, from as many addresses as a guesser has, never lock the
    account (#2625): past the lockout's limit they meet the account's setup brake, a wait (#2628),
    and once it has run the owner finishes setup with its own password."""
    await _set_up(client)
    await _reset_2fa(client, db_session, monkeypatch)
    _addresses(monkeypatch)

    free = get_settings().LOGIN_MAX_FAILED_ATTEMPTS
    for attempt in range(free):
        if attempt % 2:
            resp = await client.post(
                "/api/v1/auth/setup/confirm",
                json={"username": USERNAME, "password": STRANGER, "code": "123456"},
            )
        else:
            resp = await client.post(
                "/api/v1/auth/setup", json={"username": USERNAME, "password": STRANGER}
            )
        assert resp.status_code == 401, (attempt, resp.text)
    braked = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert braked.status_code == 429, braked.text
    wait = int(braked.headers["Retry-After"])
    assert wait == auth_service.SETUP_BRAKE_FIRST_WAIT_S

    later = auth_service._utcnow() + timedelta(seconds=wait)
    monkeypatch.setattr(auth_service, "_utcnow", lambda: later)
    await _set_up(client)
    assert client.cookies.get("balance_session") is not None
    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    assert (user.failed_attempts, user.locked_until) == (0, None)


async def test_a_finished_setup_starts_the_count_again(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Short of the lock, the owner's own setup clears the guesses, as a sign-in does: the next
    wrong password at the login is the first of a new run."""
    await _set_up(client)
    await _reset_2fa(client, db_session, monkeypatch)
    _addresses(monkeypatch)
    for _ in range(get_settings().LOGIN_MAX_FAILED_ATTEMPTS - 1):
        resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": STRANGER})
        assert resp.status_code == 401, resp.text

    await _set_up(client)

    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    assert (user.failed_attempts, user.locked_until) == (0, None)


def _a_wrong_code(secret: str) -> str:
    """A six-digit code the authenticator gives for no step the check accepts around now."""
    totp, now = pyotp.TOTP(secret), int(time.time())
    accepted = {totp.at(now + seconds) for seconds in (-90, -60, -30, 0, 30, 60, 90)}
    return next(code for code in (f"{n:06d}" for n in range(10**6)) if code not in accepted)


async def test_the_reset_ends_a_lock_the_owner_ran_into(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Locked out by wrong codes from a lost authenticator (wrong passwords lock nothing since
    SEC-AUTH-1), the owner resets on the host and the wizard takes the account's password at once.
    The reset left the lock in place, and the wizard answered 423 to the right password until it ran
    out."""
    secret = await _set_up(client)
    client.cookies.clear()
    _addresses(monkeypatch)
    for _ in range(get_settings().LOGIN_MAX_FAILED_ATTEMPTS):
        step1 = await client.post(
            "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD}
        )
        assert step1.status_code == 200, step1.text
        resp = await client.post(
            "/api/v1/auth/login/totp",
            json={"challenge": step1.json()["challenge"], "code": _a_wrong_code(secret)},
        )
        assert resp.status_code == 401, resp.text
    locked = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert locked.status_code == 423, locked.text

    await _reset_2fa(client, db_session, monkeypatch)

    await _set_up(client)
    status = (await client.get("/api/v1/auth/status")).json()
    assert status["setup_complete"] is True and status["authenticated"] is True


async def test_a_first_run_cut_short_restarts_only_for_the_password_it_chose(
    client: AsyncClient,
) -> None:
    """A brand-new install has no password to ask for; the row step 1 writes has one from then on."""
    first = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert first.status_code == 200, first.text

    other = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": STRANGER})
    assert other.status_code == 401, other.text
    again = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert again.status_code == 200, again.text
    assert again.json()["secret"] != first.json()["secret"]
