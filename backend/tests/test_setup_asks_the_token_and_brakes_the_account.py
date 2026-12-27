"""Until setup is finished it asks the setup token, and its wrong passwords meet one account brake (#2628).

While an account exists but its authenticator is not confirmed (a first run cut short, or a 2FA
reset), the setup steps check the account's password. The setup token used to open nothing once an
account row existed, and #2625 took the account lock out of those steps, so anyone who reached the
wizard could guess the password from as many addresses as they held, a few guesses each.

- The token: wherever setup asks one (`SETUP_TOKEN`, or any cloud installation), it is asked until
  2FA is confirmed, by `/setup`, `/setup/confirm` and `/setup/check`, before any password is checked,
  and `/auth/status` says so. Without it, and past its expiry, the answer is 403.
- The brake: the setup's wrong passwords count on the account, from whatever address. The sign-in's
  lockout limit of them is free; from there each one makes the next password check wait, 30 seconds
  doubling up to the lockout's minutes and never longer, the right password too (429 with
  `Retry-After`), so the answer tells a guesser nothing. A quiet spell of that ceiling starts the
  count again, and a finished setup or a 2FA reset clears it. Where a token is asked only its holder
  meets the brake, so the owner is held up at most the ceiling; without a token a guesser can keep
  the wait running, as the sign-in's lock would, and SETUP_TOKEN closes that.
- The grant: a spent `full` reset link resets 2FA, so its token opens the setup it leaves, for an
  hour; a newer link or a finished setup ends it, and a password link's token opens nothing.
- Under the lock: each step reads the account again and asks the token, the address's brake and the
  account's brake again; a refused step never queues on the lock.
"""
from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import timedelta

import pyotp
import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from app.models.auth import AuthUser, PasswordResetToken
from app.services import auth_service, password_reset_service
from scripts import reset_2fa
from tests.conftest import TestAsyncSessionLocal

pytestmark = pytest.mark.asyncio

SETUP = "/api/v1/auth/setup"
CONFIRM = "/api/v1/auth/setup/confirm"
CHECK = "/api/v1/auth/setup/check"
STATUS = "/api/v1/auth/status"
HEADER = "X-Setup-Token"
TOKEN = "account-brake-setup-token-0123456789abcdef"  # a fixture, not a real token
USERNAME = "owner"
PASSWORD = "supersecret-pass-123"
WRONG = "somebody-elses-pass-1"


@pytest.fixture(autouse=True)
def _a_fresh_limiter() -> Iterator[None]:
    auth_endpoints._login_history.clear()
    auth_endpoints._failed_passwords.clear()
    yield
    auth_endpoints._login_history.clear()
    auth_endpoints._failed_passwords.clear()


class _World:
    """Every request from a new address unless told otherwise, and a clock the brake reads."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.n = 0
        self.now = auth_service._utcnow()
        monkeypatch.setattr(auth_endpoints, "_client_ip", self._next_address)
        monkeypatch.setattr(auth_service, "_utcnow", lambda: self.now)

    def _next_address(self, _request: object) -> str:
        self.n += 1
        return f"10.{self.n // 65536 % 256}.{self.n // 256 % 256}.{self.n % 256}"

    def wait(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> _World:
    monkeypatch.setattr(get_settings(), "SETUP_TOKEN", TOKEN)
    return _World(monkeypatch)


def _token(with_it: bool) -> dict[str, str]:
    return {HEADER: TOKEN} if with_it else {}


async def _begin(client: AsyncClient, password: str = PASSWORD, token: bool = True) -> Response:
    return await client.post(
        SETUP, json={"username": USERNAME, "password": password}, headers=_token(token)
    )


async def _confirm(
    client: AsyncClient, secret: str, password: str = PASSWORD, token: bool = True
) -> Response:
    return await client.post(
        CONFIRM,
        json={"username": USERNAME, "password": password, "code": pyotp.TOTP(secret).now()},
        headers=_token(token),
    )


async def _unfinished(client: AsyncClient) -> str:
    """A first run cut short: the account exists, its authenticator is not confirmed."""
    resp = await _begin(client)
    assert resp.status_code == 200, resp.status_code
    return str(resp.json()["secret"])


def _code(resp: Response) -> str | None:
    detail = resp.json().get("detail")
    return detail.get("code") if isinstance(detail, dict) else None


# ── The token until setup is finished ─────────────────────────────────────────


async def test_an_unfinished_setup_asks_the_token_before_the_password(
    client: AsyncClient, world: _World
) -> None:
    secret = await _unfinished(client)

    resp = await _begin(client, token=False)
    assert (resp.status_code, _code(resp)) == (403, "setup.token_required")
    resp = await _confirm(client, secret, token=False)
    assert (resp.status_code, _code(resp)) == (403, "setup.token_required")
    resp = await client.post(CHECK)
    assert (resp.status_code, _code(resp)) == (403, "setup.token_required")
    resp = await client.post(CHECK, headers={HEADER: "not-the-token"})
    assert (resp.status_code, _code(resp)) == (403, "setup.token_required")

    status = (await client.get(STATUS)).json()
    assert (status["setup_complete"], status["setup_token_required"]) == (False, True)
    assert (await client.post(CHECK, headers=_token(True))).status_code == 204

    again = await _begin(client)
    assert again.status_code == 200, again.status_code
    done = await _confirm(client, again.json()["secret"])
    assert done.status_code == 200, done.status_code
    status = (await client.get(STATUS)).json()
    assert (status["setup_complete"], status["setup_token_required"]) == (True, False)
    assert (await client.post(CHECK, headers=_token(True))).status_code == 409


async def test_setup_after_a_2fa_reset_asks_the_token(
    client: AsyncClient, db_session: AsyncSession, world: _World
) -> None:
    secret = await _unfinished(client)
    assert (await _confirm(client, secret)).status_code == 200
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    await password_reset_service.clear_two_factor(db_session, user)
    await db_session.commit()

    resp = await _begin(client, token=False)
    assert (resp.status_code, _code(resp)) == (403, "setup.token_required")
    assert (await _begin(client)).status_code == 200


async def test_an_expired_token_refuses_an_unfinished_setup(
    client: AsyncClient, world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _unfinished(client)
    monkeypatch.setattr(get_settings(), "SETUP_TOKEN_EXPIRES_AT", "2000-01-01T00:00:00Z")
    resp = await _begin(client)
    assert (resp.status_code, _code(resp)) == (403, "setup.token_expired")


async def test_a_cloud_installation_without_a_token_refuses_an_unfinished_setup(
    client: AsyncClient, db_session: AsyncSession, world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await auth_service.create_user(db_session, USERNAME, PASSWORD)
    await db_session.commit()
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)
    monkeypatch.setattr(get_settings(), "SETUP_TOKEN", "")
    resp = await _begin(client, token=False)
    assert (resp.status_code, _code(resp)) == (403, "setup.token_not_configured")


async def test_a_self_hosted_installation_without_a_token_asks_only_the_password(
    client: AsyncClient, world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No SETUP_TOKEN, self-hosted: setup was open to its first visitor and stays as it was."""
    monkeypatch.setattr(get_settings(), "SETUP_TOKEN", "")
    secret = (await _begin(client, token=False)).json()["secret"]
    assert (await _confirm(client, secret, token=False)).status_code == 200


# ── A spent full reset link opens the setup it leaves ─────────────────────────

RESET = "/api/v1/auth/password-reset"
NEW_PASSWORD = f"{PASSWORD}-renewed"  # a fixture, not a real password


async def _a_finished_setup(client: AsyncClient) -> None:
    secret = await _unfinished(client)
    assert (await _confirm(client, secret)).status_code == 200


async def _spend_a_full_link(client: AsyncClient, db_session: AsyncSession) -> str:
    """Billing's link for a lost 2FA (#2328): a new password, and 2FA reset to the wizard."""
    minted = await password_reset_service.issue(db_session, "full", 60)
    assert minted is not None
    await db_session.commit()
    link = minted[0]
    resp = await client.post(RESET, json={"token": link, "new_password": NEW_PASSWORD})
    assert resp.status_code == 204, resp.status_code
    return link


async def _setup_with(client: AsyncClient, link: str) -> tuple[Response, Response]:
    headers = {HEADER: link}
    begin = await client.post(
        SETUP, json={"username": USERNAME, "password": NEW_PASSWORD}, headers=headers
    )
    if begin.status_code != 200:
        return begin, begin
    code = pyotp.TOTP(begin.json()["secret"]).now()
    confirm = await client.post(
        CONFIRM,
        json={"username": USERNAME, "password": NEW_PASSWORD, "code": code},
        headers=headers,
    )
    return begin, confirm


@pytest.mark.parametrize("token", ["", "expired"], ids=["cloud-without-token", "token-expired"])
async def test_a_spent_full_link_opens_the_setup_it_leaves(
    client: AsyncClient,
    db_session: AsyncSession,
    world: _World,
    monkeypatch: pytest.MonkeyPatch,
    token: str,
) -> None:
    """No welcome link is mailed after a reset: the full link's own token finishes the wizard."""
    await _a_finished_setup(client)
    link = await _spend_a_full_link(client, db_session)
    if token == "":
        monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
        monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)
        monkeypatch.setattr(get_settings(), "SETUP_TOKEN", "")
        refused = "setup.token_not_configured"
    else:
        monkeypatch.setattr(get_settings(), "SETUP_TOKEN_EXPIRES_AT", "2000-01-01T00:00:00Z")
        refused = "setup.token_expired"

    resp = await client.post(SETUP, json={"username": USERNAME, "password": NEW_PASSWORD},
                             headers=_token(token == "expired"))
    assert (resp.status_code, _code(resp)) == (403, refused)
    assert (await client.post(CHECK, headers={HEADER: link})).status_code == 204
    begin, confirm = await _setup_with(client, link)
    assert (begin.status_code, confirm.status_code) == (200, 200)

    # Setup is finished: the spent link opens nothing, not even after the next 2FA reset.
    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    await password_reset_service.clear_two_factor(db_session, user)
    await db_session.commit()
    again, _ = await _setup_with(client, link)
    # Where a token is configured the link is simply not it; where none is, the refusal says so.
    assert (again.status_code, _code(again)) == (
        403, "setup.token_required" if token == "expired" else refused
    )


async def test_a_full_links_grant_ends_after_its_hour_and_with_a_newer_link(
    client: AsyncClient, db_session: AsyncSession, world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _a_finished_setup(client)
    link = await _spend_a_full_link(client, db_session)
    later = password_reset_service._utcnow() + timedelta(
        minutes=password_reset_service.SETUP_GRANT_MINUTES, seconds=1
    )
    with monkeypatch.context() as m:
        m.setattr(password_reset_service, "_utcnow", lambda: later)
        late, _ = await _setup_with(client, link)
    assert (late.status_code, _code(late)) == (403, "setup.token_required")

    assert await password_reset_service.issue(db_session, "password") is not None
    await db_session.commit()
    newer, _ = await _setup_with(client, link)
    assert (newer.status_code, _code(newer)) == (403, "setup.token_required")


class _Clock:
    """`password_reset_service`'s clock, moved by hand: the grant's hour is read from it alone."""

    def __init__(self) -> None:
        self.now = password_reset_service._utcnow()

    def at(self, minutes: float) -> None:
        self.now = self.start + timedelta(minutes=minutes)

    def start_now(self) -> None:
        self.start = self.now


async def _begin_with(client: AsyncClient, link: str, password: str = NEW_PASSWORD) -> Response:
    return await client.post(
        SETUP, json={"username": USERNAME, "password": password}, headers={HEADER: link}
    )


async def _confirm_with(client: AsyncClient, link: str, begin: Response) -> Response:
    code = pyotp.TOTP(begin.json()["secret"]).now()
    return await client.post(
        CONFIRM,
        json={"username": USERNAME, "password": NEW_PASSWORD, "code": code},
        headers={HEADER: link},
    )


async def test_a_setup_step_restarts_the_grants_hour(
    client: AsyncClient, db_session: AsyncSession, world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The QR code scanned at minute 50 still confirms at minute 100 (#2628): the hour counts from
    the last `/setup` the link let through, and never past the hour after it."""
    await _a_finished_setup(client)
    clock = _Clock()
    monkeypatch.setattr(password_reset_service, "_utcnow", lambda: clock.now)
    link = await _spend_a_full_link(client, db_session)
    clock.start_now()
    clock.at(50)
    begin = await _begin_with(client, link)
    assert begin.status_code == 200, begin.status_code
    clock.at(100)  # 100 minutes after the spend, 50 after the step
    assert (await client.post(CHECK, headers={HEADER: link})).status_code == 204
    confirm = await _confirm_with(client, link, begin)
    assert confirm.status_code == 200, confirm.status_code
    # The confirm finished setup and ended the grant; the next 2FA reset leaves it closed.
    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    await password_reset_service.clear_two_factor(db_session, user)
    await db_session.commit()
    after = await _begin_with(client, link)
    assert (after.status_code, _code(after)) == (403, "setup.token_required")


async def test_the_renewed_hour_still_runs_out(
    client: AsyncClient, db_session: AsyncSession, world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step renews the hour once; past the hour after the last step the link opens nothing,
    and a refused step (a wrong password) renews nothing."""
    await _a_finished_setup(client)
    clock = _Clock()
    monkeypatch.setattr(password_reset_service, "_utcnow", lambda: clock.now)
    link = await _spend_a_full_link(client, db_session)
    clock.start_now()
    clock.at(30)
    assert (await _begin_with(client, link)).status_code == 200
    clock.at(80)
    wrong = await _begin_with(client, link, password=f"{NEW_PASSWORD}-wrong")
    assert wrong.status_code == 401, wrong.status_code
    clock.at(30 + password_reset_service.SETUP_GRANT_MINUTES + 1)
    late = await _begin_with(client, link)
    assert (late.status_code, _code(late)) == (403, "setup.token_required")
    check = await client.post(CHECK, headers={HEADER: link})
    assert (check.status_code, _code(check)) == (403, "setup.token_required")


@pytest.mark.parametrize("ended_by", ["newer-link", "revoke", "2fa-reset"])
async def test_a_renewed_grant_still_ends_with_a_newer_link_a_revoke_or_a_2fa_reset(
    client: AsyncClient,
    db_session: AsyncSession,
    world: _World,
    monkeypatch: pytest.MonkeyPatch,
    ended_by: str,
) -> None:
    await _a_finished_setup(client)
    clock = _Clock()
    monkeypatch.setattr(password_reset_service, "_utcnow", lambda: clock.now)
    link = await _spend_a_full_link(client, db_session)
    clock.start_now()
    clock.at(50)
    assert (await _begin_with(client, link)).status_code == 200
    clock.at(70)
    assert (await client.post(CHECK, headers={HEADER: link})).status_code == 204  # renewed
    if ended_by == "newer-link":
        assert await password_reset_service.issue(db_session, "password") is not None
        await db_session.commit()
    elif ended_by == "revoke":
        await password_reset_service.end_all(db_session)
        await password_reset_service.end_setup_grant(db_session)
        await db_session.commit()
    else:
        monkeypatch.setattr(reset_2fa, "AsyncSessionLocal", TestAsyncSessionLocal)
        assert await reset_2fa._reset() == 0
        db_session.expire_all()
    late = await _begin_with(client, link)
    assert (late.status_code, _code(late)) == (403, "setup.token_required")


async def test_the_check_renews_no_grant(
    client: AsyncClient, db_session: AsyncSession, world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a `/setup` that got through restarts the hour: `/setup/check` asks no password."""
    await _a_finished_setup(client)
    clock = _Clock()
    monkeypatch.setattr(password_reset_service, "_utcnow", lambda: clock.now)
    link = await _spend_a_full_link(client, db_session)
    clock.start_now()
    for minute in (20, 40, 59):
        clock.at(minute)
        assert (await client.post(CHECK, headers={HEADER: link})).status_code == 204
    clock.at(password_reset_service.SETUP_GRANT_MINUTES + 1)
    check = await client.post(CHECK, headers={HEADER: link})
    assert (check.status_code, _code(check)) == (403, "setup.token_required")
    late = await _begin_with(client, link)
    assert (late.status_code, _code(late)) == (403, "setup.token_required")


@pytest.mark.parametrize("stamped_by", ["spend", "step"])
async def test_a_clock_set_back_ends_the_grant_rather_than_stretching_it(
    client: AsyncClient,
    db_session: AsyncSession,
    world: _World,
    monkeypatch: pytest.MonkeyPatch,
    stamped_by: str,
) -> None:
    """A spend or a renewing step stamped within the slack ahead of now still opens; one further
    ahead opens nothing (the step's case leaves the spend itself in the past)."""
    await _a_finished_setup(client)
    clock = _Clock()
    monkeypatch.setattr(password_reset_service, "_utcnow", lambda: clock.now)
    link = await _spend_a_full_link(client, db_session)
    clock.start_now()
    stamp = 0
    if stamped_by == "step":
        stamp = 30
        clock.at(stamp)
        assert (await _begin_with(client, link)).status_code == 200
    slack = password_reset_service.SETUP_GRANT_CLOCK_SLACK_MINUTES
    clock.at(stamp - (slack - 1))
    assert (await client.post(CHECK, headers={HEADER: link})).status_code == 204
    clock.at(stamp - (slack + 1))
    check = await client.post(CHECK, headers={HEADER: link})
    assert (check.status_code, _code(check)) == (403, "setup.token_required")
    back = await _begin_with(client, link)
    assert (back.status_code, _code(back)) == (403, "setup.token_required")


async def test_renewals_never_carry_the_grant_past_its_cap_from_the_spend(
    client: AsyncClient, db_session: AsyncSession, world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step every 50 minutes keeps the hour running, but not past a day after the spend."""
    await _a_finished_setup(client)
    clock = _Clock()
    monkeypatch.setattr(password_reset_service, "_utcnow", lambda: clock.now)
    link = await _spend_a_full_link(client, db_session)
    clock.start_now()
    cap = password_reset_service.SETUP_GRANT_CAP_MINUTES
    minute = 50
    while minute < cap:
        clock.at(minute)
        step = await _begin_with(client, link)
        assert step.status_code == 200, (minute, step.status_code)
        minute += 50
    clock.at(cap + 1)  # within the hour after the last step, a day after the spend
    late = await _begin_with(client, link)
    assert (late.status_code, _code(late)) == (403, "setup.token_required")


async def test_a_spent_password_links_token_opens_no_setup(
    client: AsyncClient, db_session: AsyncSession, world: _World
) -> None:
    """Spent, the newest and within the hour, as a full link that opens setup: only the scope differs."""
    await _unfinished(client)
    minted = await password_reset_service.issue(db_session, "password")
    assert minted is not None
    await db_session.commit()
    spent = await client.post(RESET, json={"token": minted[0], "new_password": NEW_PASSWORD})
    assert spent.status_code == 204, spent.status_code  # an unfinished account asks no factor
    check = await client.post(CHECK, headers={HEADER: minted[0]})
    begin, _ = await _setup_with(client, minted[0])
    assert (check.status_code, _code(check)) == (403, "setup.token_required")
    assert (begin.status_code, _code(begin)) == (403, "setup.token_required")
    # The setup token still opens it, with the password the link set.
    resp = await client.post(
        SETUP, json={"username": USERNAME, "password": NEW_PASSWORD}, headers=_token(True)
    )
    assert resp.status_code == 200, resp.status_code



@pytest.mark.parametrize("ended_by", ["revoke", "2fa-reset"])
async def test_a_full_link_ended_unspent_opens_no_setup(
    client: AsyncClient, db_session: AsyncSession, world: _World, ended_by: str
) -> None:
    """Only a spent link opens setup. `end_all` is the revoke, a new password and a sign-out
    everywhere; `clear_two_factor` the host's 2FA reset. None of them proves the link's holder."""
    await _unfinished(client)
    minted = await password_reset_service.issue(db_session, "full", 60)
    assert minted is not None
    if ended_by == "revoke":
        await password_reset_service.end_all(db_session)
    else:
        user = (await db_session.execute(select(AuthUser))).scalar_one()
        await password_reset_service.clear_two_factor(db_session, user)
    await db_session.commit()
    check = await client.post(CHECK, headers={HEADER: minted[0]})
    begin, _ = await _setup_with(client, minted[0])
    assert (check.status_code, _code(check)) == (403, "setup.token_required")
    assert (begin.status_code, _code(begin)) == (403, "setup.token_required")


async def test_a_revoke_ends_a_spent_full_links_grant(
    client: AsyncClient, db_session: AsyncSession, world: _World
) -> None:
    """What `scripts.password_reset_token revoke` runs: every open link ends, and the grant too."""
    await _a_finished_setup(client)
    link = await _spend_a_full_link(client, db_session)
    assert (await client.post(CHECK, headers={HEADER: link})).status_code == 204
    await password_reset_service.end_all(db_session)
    await password_reset_service.end_setup_grant(db_session)
    await db_session.commit()
    resp = await client.post(CHECK, headers={HEADER: link})
    assert (resp.status_code, _code(resp)) == (403, "setup.token_required")


async def test_the_hosts_2fa_reset_ends_a_spent_full_links_grant(
    client: AsyncClient, db_session: AsyncSession, world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`scripts.reset_2fa` within the link's hour: the wizard it opens asks the setup token again."""
    await _a_finished_setup(client)
    link = await _spend_a_full_link(client, db_session)
    assert (await client.post(CHECK, headers={HEADER: link})).status_code == 204
    monkeypatch.setattr(reset_2fa, "AsyncSessionLocal", TestAsyncSessionLocal)
    assert await reset_2fa._reset() == 0
    db_session.expire_all()
    check = await client.post(CHECK, headers={HEADER: link})
    late, _ = await _setup_with(client, link)
    assert (check.status_code, _code(check)) == (403, "setup.token_required")
    assert (late.status_code, _code(late)) == (403, "setup.token_required")
    assert (await client.post(CHECK, headers=_token(True))).status_code == 204

# ── What the lock's read finds is judged again ────────────────────────────────


def _after_the_lock(monkeypatch: pytest.MonkeyPatch, change: object) -> None:
    """Run `change(db)` once the setup step holds its lock: another request's write, in between."""
    hold = auth_endpoints._hold_the_setup_lock

    async def holding(db: AsyncSession) -> None:
        await hold(db)
        await change(db)

    monkeypatch.setattr(auth_endpoints, "_hold_the_setup_lock", holding)


async def _brake_the_account(db: AsyncSession) -> None:
    await db.execute(
        update(AuthUser).values(
            failed_attempts=_free(), locked_until=auth_service._utcnow() + timedelta(minutes=1)
        )
    )


@pytest.mark.parametrize("step", ["setup", "confirm"])
async def test_a_brake_set_while_the_step_waited_for_the_lock_holds(
    client: AsyncClient, world: _World, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    secret = await _unfinished(client)
    _after_the_lock(monkeypatch, _brake_the_account)
    resp = await (_begin(client) if step == "setup" else _confirm(client, secret))
    assert (resp.status_code, _code(resp)) == (429, "setup.account_braked")


@pytest.mark.parametrize("step", ["setup", "confirm"])
async def test_a_token_changed_while_the_step_waited_for_the_lock_is_asked_again(
    client: AsyncClient, world: _World, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    secret = await _unfinished(client)

    async def rotate(_db: AsyncSession) -> None:
        monkeypatch.setattr(get_settings(), "SETUP_TOKEN", TOKEN + "-rotated")

    _after_the_lock(monkeypatch, rotate)
    resp = await (_begin(client) if step == "setup" else _confirm(client, secret))
    assert (resp.status_code, _code(resp)) == (403, "setup.token_required")


@pytest.mark.parametrize("step", ["setup", "confirm"])
async def test_an_address_that_failed_while_the_step_waited_for_the_lock_is_braked(
    client: AsyncClient, world: _World, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    secret = await _unfinished(client)
    monkeypatch.setattr(auth_endpoints, "_client_ip", lambda _request: "203.0.113.21")

    async def fail_the_address(_db: AsyncSession) -> None:
        entry = [auth_endpoints._address_share(), time.monotonic() + 60]
        monkeypatch.setitem(auth_endpoints._failed_passwords, "203.0.113.21", entry)

    _after_the_lock(monkeypatch, fail_the_address)
    resp = await (_begin(client) if step == "setup" else _confirm(client, secret))
    assert resp.status_code == 429


@pytest.mark.parametrize("case", ["no-token", "braked", "failing-address"])
@pytest.mark.parametrize("step", ["setup", "confirm"])
async def test_a_refused_step_never_queues_on_the_lock(
    client: AsyncClient,
    world: _World,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
    case: str,
) -> None:
    secret = await _unfinished(client)
    if case == "braked":
        await _brake_the_account(db_session)
        await db_session.commit()
    if case == "failing-address":
        monkeypatch.setattr(auth_endpoints, "_client_ip", lambda _request: "203.0.113.22")
        entry = [auth_endpoints._address_share(), time.monotonic() + 60]
        monkeypatch.setitem(auth_endpoints._failed_passwords, "203.0.113.22", entry)

    async def never(_db: AsyncSession) -> None:
        raise AssertionError("a refused setup step queued on the write lock")

    monkeypatch.setattr(auth_endpoints, "_hold_the_setup_lock", never)
    with_token = case != "no-token"
    resp = await (
        _begin(client, token=with_token) if step == "setup"
        else _confirm(client, secret, token=with_token)
    )
    expected = {
        "no-token": (403, "setup.token_required"),
        "braked": (429, "setup.account_braked"),
        "failing-address": (429, None),
    }[case]
    assert (resp.status_code, _code(resp)) == expected



@pytest.mark.parametrize("step", ["setup", "confirm"])
async def test_a_grant_ended_while_a_step_waits_for_the_lock_opens_nothing(
    client: AsyncClient,
    db_session: AsyncSession,
    world: _World,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
) -> None:
    """A revoke that lands while the step waits for its lock ends the grant for that step too: the
    re-check under the lock reads the link afresh, not the copy its token check loaded before the
    wait (#2632). The revoke is written in the step's own transaction, as bulk updates that leave
    that copy as it was, which is what another transaction's commit does to it; on SQLite a second
    writer would wait on the step's write lock instead. The session keeps a loaded row only while
    something refers to it, so the test holds the link's row in the request's session (`db_session`
    is it) for the whole step: without the fresh read the re-check would find that copy."""
    await _a_finished_setup(client)
    link = await _spend_a_full_link(client, db_session)
    begin = await _begin_with(client, link) if step == "confirm" else None
    assert begin is None or begin.status_code == 200
    held = (
        await db_session.execute(select(PasswordResetToken).order_by(PasswordResetToken.id.desc()).limit(1))
    ).scalar_one()
    assert held.spent_at is not None

    async def revoke(db: AsyncSession) -> None:
        await password_reset_service.end_all(db)
        await password_reset_service.end_setup_grant(db)

    _after_the_lock(monkeypatch, revoke)
    resp = await (_begin_with(client, link) if begin is None else _confirm_with(client, link, begin))
    assert (resp.status_code, _code(resp)) == (403, "setup.token_required")
    assert held is not None  # held to here, so the step's session still had the row


# ── One brake for the account, from any address ───────────────────────────────


def _free() -> int:
    return get_settings().LOGIN_MAX_FAILED_ATTEMPTS


def _ceiling() -> int:
    return get_settings().LOGIN_LOCKOUT_MINUTES * 60


async def test_guesses_from_many_addresses_meet_one_wait_that_never_passes_its_ceiling(
    client: AsyncClient, world: _World
) -> None:
    await _unfinished(client)
    for _ in range(_free() - 1):
        assert (await _begin(client, WRONG)).status_code == 401

    waits: list[int] = []
    for _ in range(8):
        assert (await _begin(client, WRONG)).status_code == 401
        refused = await _begin(client)  # the right password, from yet another address
        assert (refused.status_code, _code(refused)) == (429, "setup.account_braked")
        waits.append(int(refused.headers["Retry-After"]))
        world.wait(waits[-1])
    ceiling = _ceiling()
    expected = [min(ceiling, auth_service.SETUP_BRAKE_FIRST_WAIT_S * 2**i) for i in range(8)]
    assert waits == expected, waits
    assert max(waits) == ceiling

    # Once the wait has run the owner's password goes through, and the count starts again.
    assert (await _begin(client)).status_code == 200
    assert (await _begin(client, WRONG)).status_code == 401
    assert (await _begin(client)).status_code == 200


async def test_wrong_passwords_at_the_confirm_count_on_the_same_brake(
    client: AsyncClient, world: _World
) -> None:
    secret = await _unfinished(client)
    for _ in range(_free()):
        assert (await _confirm(client, secret, WRONG)).status_code == 401
    for resp in (await _confirm(client, secret), await _begin(client)):
        assert (resp.status_code, _code(resp)) == (429, "setup.account_braked")
        assert resp.headers["Retry-After"] == str(auth_service.SETUP_BRAKE_FIRST_WAIT_S)
    world.wait(auth_service.SETUP_BRAKE_FIRST_WAIT_S)
    assert (await _confirm(client, secret)).status_code == 200


async def test_a_quiet_spell_of_the_ceiling_starts_the_count_again(
    client: AsyncClient, world: _World
) -> None:
    await _unfinished(client)
    for _ in range(_free() - 1):
        assert (await _begin(client, WRONG)).status_code == 401
    world.wait(_ceiling())
    assert (await _begin(client, WRONG)).status_code == 401
    assert (await _begin(client)).status_code == 200


async def test_a_2fa_reset_clears_the_brake(
    client: AsyncClient, db_session: AsyncSession, world: _World
) -> None:
    await _unfinished(client)
    for _ in range(_free()):
        assert (await _begin(client, WRONG)).status_code == 401
    assert (await _begin(client)).status_code == 429
    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    await password_reset_service.clear_two_factor(db_session, user)
    await db_session.commit()
    assert (await _begin(client)).status_code == 200


async def test_a_finished_setup_starts_the_count_again(
    client: AsyncClient, db_session: AsyncSession, world: _World
) -> None:
    secret = await _unfinished(client)
    for _ in range(_free() - 1):
        assert (await _begin(client, WRONG)).status_code == 401
    assert (await _confirm(client, secret)).status_code == 200
    db_session.expire_all()
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    assert (user.failed_attempts, user.locked_until) == (0, None)


async def test_the_wait_doubles_from_its_first_and_stops_at_the_lockouts_minutes() -> None:
    free, ceiling = _free(), _ceiling()
    assert auth_service.setup_brake_wait(free - 1) == timedelta(0)
    assert auth_service.setup_brake_wait(free) == timedelta(seconds=auth_service.SETUP_BRAKE_FIRST_WAIT_S)
    assert auth_service.setup_brake_wait(free + 1) == timedelta(seconds=2 * auth_service.SETUP_BRAKE_FIRST_WAIT_S)
    assert auth_service.setup_brake_wait(10_000) == timedelta(seconds=ceiling)


async def test_the_wait_left_never_passes_the_ceiling_after_the_clock_went_back() -> None:
    user = AuthUser(username=USERNAME, password_hash="x", failed_attempts=_free())
    user.locked_until = auth_service._utcnow() + timedelta(days=1)
    assert auth_service.setup_brake_seconds_left(user) == _ceiling()
