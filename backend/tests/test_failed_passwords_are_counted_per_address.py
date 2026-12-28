"""A wrong password at sign-in counts against its address, never on the account (#2124, SEC-AUTH-1).

The account's lock counted a wrong password from any address, so whoever knew the username could
keep sending wrong ones and keep the password sign-in locked; from #2124 an address put at most half
the limit there, so a few addresses still did. And since a wrong name never moved the account, the
lock that a right name brought about confirmed the name. The password step now counts a wrong name
and a wrong password the same way against the address alone: at half the account's limit, rounded
up, it is refused (429) for the lockout's minutes, every other address still signs in, and no
number of addresses locks the account. Guesses spread over networks meet the installation's count
instead: past the account's limit the installation checks one password per interval, an attempt
waits at most 10 seconds for its turn and one whose turn is further away is answered 429 at once,
booking nothing, the same for a right and a wrong password and for any name; a passkey is never
braked. One network (an IPv4 /24, an IPv6 /48) adds at most an address's share and has only a few
sign-ins in flight at once. Passkey sign-in and the second step, a code or a recovery code,
neither consult nor feed these counts; wrong codes still lock the account.

The addresses are what `resolve_client_ip` makes of `X-Forwarded-For` from the trusted loopback
peer the test client is, as behind the bundled proxy.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator
from types import SimpleNamespace

import pyotp
import pytest
import webauthn
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers.structs import CredentialDeviceType

from app.api.deps import get_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from app.main import app
from app.models.auth import AuthUser
from tests.conftest import TestAsyncSessionLocal
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup
from tests.test_session_rotates_on_auth_events import CREDENTIAL_ID, _add_passkey

pytestmark = pytest.mark.asyncio

WRONG = "wrong-wrong-wrong"
X = "203.0.113.10"
Y = "203.0.113.20"
Z = "203.0.113.30"


@pytest.fixture(autouse=True)
def _reset_login_state(monkeypatch: pytest.MonkeyPatch) -> None:
    # The addresses below share one /24, which takes turns past its share: no test sleeps them out.
    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(auth_endpoints, "_wait_before_the_check", no_wait)
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The brakes' monotonic clock, moved by hand; the event loop keeps the real one."""
    now = [1_000.0]
    monkeypatch.setattr(auth_endpoints, "time", SimpleNamespace(monotonic=lambda: now[0]))
    return now


def _limit() -> int:
    return get_settings().LOGIN_MAX_FAILED_ATTEMPTS


def _share() -> int:
    return (_limit() + 1) // 2


def _after_the_wait() -> float:
    return get_settings().LOGIN_LOCKOUT_MINUTES * 60 + 1


async def _login(
    client: AsyncClient, address: str, password: str = PASSWORD, username: str = USERNAME
) -> int:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": address},
    )
    return resp.status_code


async def _sign_in(client: AsyncClient, address: str, secret: str) -> None:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": USERNAME, "password": PASSWORD},
        headers={"X-Forwarded-For": address},
    )
    assert resp.status_code == 200, resp.text
    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": resp.json()["challenge"], "code": pyotp.TOTP(secret).now()},
        headers={"X-Forwarded-For": address},
    )
    assert resp.status_code == 200, resp.text


async def _failures(db: AsyncSession) -> int:
    user = (await db.execute(select(AuthUser))).scalar_one()
    await db.refresh(user)
    return user.failed_attempts


async def test_the_accounts_limit_from_one_address_leaves_another_signing_in(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The issue's sentence: the account's limit of wrong passwords from one address, then the
    right password from another, signs in. Before, the account was locked (423)."""
    secret, _ = await _complete_setup(client)
    client.cookies.clear()
    answers = [await _login(client, X, WRONG) for _ in range(_limit())]

    await _sign_in(client, Y, secret)
    assert (await client.get("/api/v1/auth/me")).status_code == 200
    assert answers == [401] * _share() + [429] * (_limit() - _share()), answers


async def test_an_address_at_its_share_is_refused_and_the_account_never_counts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    for _ in range(_share()):
        assert await _login(client, X, WRONG) == 401
    assert await _failures(db_session) == 0

    # Refused before the password is looked at, the right one included, and nothing moves.
    assert await _login(client, X, WRONG) == 429
    assert await _login(client, X, PASSWORD) == 429
    assert await _failures(db_session) == 0
    # Another address is not refused.
    assert await _login(client, Y) == 200


async def test_an_address_a_visitor_names_is_not_believed(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The address is `resolve_client_ip`'s: from a peer that is no trusted proxy, a forwarded one
    is ignored, so naming a new address per guess neither escapes the share nor adds a second."""
    await _complete_setup(client)
    client.cookies.clear()
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", "")
    named = [f"203.0.113.{n + 1}" for n in range(_limit())]
    answers = [await _login(client, address, WRONG) for address in named]

    assert answers == [401] * _share() + [429] * (_limit() - _share()), answers
    assert await _failures(db_session) == 0


@pytest.fixture
def holds(monkeypatch: pytest.MonkeyPatch, clock: list[float]) -> list[float]:
    """The seconds each password attempt waited for its turn, recorded; the clock moves on by them."""
    held: list[float] = []

    async def record(seconds: float) -> None:
        held.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(auth_endpoints, "_wait_before_the_check", record)
    return held


def _spread(count: int, start: int = 0) -> list[str]:
    """One address in each of `count` different /24s."""
    return [f"198.{18 + (start + n) // 250}.{(start + n) % 250}.7" for n in range(count)]


_State = tuple[list[float], dict[str, int], list[float], float]


def _the_installations_state(clock: list[float]) -> _State:
    return (
        list(auth_endpoints._installation_failures),
        dict(auth_endpoints._prefix_shares),
        list(auth_endpoints._next_turn),
        clock[0],
    )


def _back_to(state: _State, clock: list[float]) -> None:
    failures, shares, turn, now = state
    auth_endpoints._installation_failures[:] = failures
    auth_endpoints._prefix_shares.clear()
    auth_endpoints._prefix_shares.update(shares)
    auth_endpoints._next_turn[:] = turn
    clock[0] = now


async def test_guesses_spread_over_many_networks_take_turns_and_never_lock(
    client: AsyncClient, db_session: AsyncSession, holds: list[float]
) -> None:
    """SEC-AUTH-1: one wrong password from each of many networks. The account's limit of them is
    checked at once; then the attempts take turns, 1 second apart doubling up to the cap, each
    waiting for its turn before its check; nothing is refused and the account is never locked."""
    await _complete_setup(client)
    client.cookies.clear()
    for address in _spread(_limit() + 6):
        assert await _login(client, address, WRONG) == 401
    cap = auth_endpoints._INSTALLATION_DELAY_MAX_S
    assert holds == [min(cap, 2.0**n) for n in range(5)], holds
    assert await _failures(db_session) == 0


async def test_right_and_wrong_passwords_wait_the_same_and_a_sign_in_lowers_the_count(
    client: AsyncClient, holds: list[float], clock: list[float]
) -> None:
    """The turn is taken before the check, so a right guess waits as long as a wrong one and a
    wrong name; the right password still gets in, and the completed sign-in starts the count again."""
    secret, _ = await _complete_setup(client)
    client.cookies.clear()
    networks = iter(_spread(50))
    for _ in range(_limit() + 3):
        assert await _login(client, next(networks), WRONG) == 401
    state = _the_installations_state(clock)
    waits = []
    for password, name, answer in ((PASSWORD, USERNAME, 200), (WRONG, USERNAME, 401), (WRONG, "x", 401)):
        _back_to(state, clock)
        holds.clear()
        assert await _login(client, next(networks), password, name) == answer
        waits.append(list(holds))
    assert waits[0] == waits[1] == waits[2] and waits[0] and waits[0][0] > 0, waits

    await _sign_in(client, Z, secret)
    client.cookies.clear()
    holds.clear()
    assert auth_endpoints._installation_failures[0] == 0, "the sign-in did not lower the count"
    assert await _login(client, next(networks), WRONG) == 401
    assert holds == []


async def _busy(client: AsyncClient, address: str, password: str, username: str = USERNAME) -> tuple[int, str]:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": address},
    )
    body = resp.json().get("detail")
    return resp.status_code, body.get("code", "") if isinstance(body, dict) else ""


async def test_a_hundred_networks_get_two_checks_and_a_refusal_books_no_turn(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, clock: list[float]
) -> None:
    """The installation's bound: at a high count one check per 10 seconds, booked no further than
    10 seconds ahead, so a hundred networks at one moment get two checks and 98 answers of 429,
    and a 429 books no turn."""
    checked: list[float] = []

    async def record(seconds: float) -> None:
        checked.append(seconds)

    await _complete_setup(client)
    client.cookies.clear()
    monkeypatch.setattr(auth_endpoints, "_wait_before_the_check", record)
    auth_endpoints._installation_failures[:] = [_limit() + 10, clock[0]]
    answers = []
    for address in _spread(100):
        before = list(auth_endpoints._next_turn)
        answer = await _busy(client, address, WRONG)
        if answer[0] == 429:
            assert auth_endpoints._next_turn == before, "a 429 booked a turn"
        answers.append(answer)
    assert answers[:2] == [(401, "")] * 2, answers[:3]
    assert answers[2:] == [(429, "login.busy")] * 98, answers[2:4]
    assert checked == [10.0], checked


async def test_while_sign_in_is_busy_any_password_and_name_get_one_answer_and_a_passkey_gets_in(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, clock: list[float]
) -> None:
    """The decided trade-off: the right password waits out the attack like a wrong one, the 429
    points at the passkey, and the passkey signs in, no turn taken."""
    monkeypatch.setattr(
        webauthn,
        "verify_authentication_response",
        lambda **_: SimpleNamespace(
            new_sign_count=2,
            credential_device_type=CredentialDeviceType.MULTI_DEVICE,
            credential_backed_up=True,
        ),
    )
    await _complete_setup(client)
    client.cookies.clear()
    auth_endpoints._installation_failures[:] = [_limit() + 10, clock[0]]
    auth_endpoints._next_turn[0] = clock[0] + 60
    without = await client.post(
        "/api/v1/auth/login",
        json={"username": USERNAME, "password": PASSWORD},
        headers={"X-Forwarded-For": Z},
    )
    assert without.status_code == 429, without.text
    assert "recovery link" in without.json()["detail"]["message"]
    assert "passkey" not in without.json()["detail"]["message"]

    await _add_passkey(db_session)
    answers = [
        await _busy(client, address, password, name)
        for address, password, name in (
            (X, PASSWORD, USERNAME), (Y, WRONG, USERNAME), (Z, WRONG, "not-the-owner"),
        )
    ]
    assert answers == [(429, "login.busy")] * 3, answers
    resp = await client.post(
        "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD}
    )
    assert "passkey" in resp.json()["detail"]["message"]
    assert auth_endpoints._next_turn[0] == clock[0] + 60

    options = await client.post("/api/v1/auth/webauthn/login/options")
    assert options.status_code == 200, options.text
    resp = await client.post(
        "/api/v1/auth/webauthn/login/verify",
        json={"challenge_id": options.json()["challenge_id"], "credential": {"id": CREDENTIAL_ID}},
    )
    assert resp.status_code == 200, resp.text
    assert auth_endpoints._installation_failures[0] == 0, "a passkey sign-in lowers the count"


async def test_an_ipv6_48_is_one_network_to_the_installations_count(
    client: AsyncClient, holds: list[float]
) -> None:
    """Many /64s of one /48, each with its own address share, add one share to the count and then
    share one clock of turns."""
    await _complete_setup(client)
    client.cookies.clear()
    for n in range(2 * _limit()):
        for _ in range(_share()):
            assert await _login(client, f"2001:db8:7:{n + 1:x}::1", WRONG) == 401
    assert auth_endpoints._installation_failures[0] == _share()
    assert list(auth_endpoints._prefix_shares) == ["2001:db8:7::/48"]
    assert list(auth_endpoints._network_turns) == ["2001:db8:7::/48"]
    assert holds and set(holds) == {float(auth_endpoints._NETWORK_INTERVAL_S)}, holds


async def test_one_network_adds_its_share_and_then_takes_turns_on_its_own_clock(
    client: AsyncClient, holds: list[float]
) -> None:
    """Many addresses of one /24 add one share to the count, which never reaches the limit; past
    its share the network's checks take turns of their own, one per 10 seconds, each waiting
    before its check. Measured on the review's head, 762 guesses from one /24 met no wait."""
    await _complete_setup(client)
    client.cookies.clear()
    total = 0
    for n in range(2 * _limit()):
        for _ in range(_share()):
            assert await _login(client, f"203.0.113.{n + 1}", WRONG) == 401
            total += 1
    assert auth_endpoints._installation_failures[0] == _share()
    interval = float(auth_endpoints._NETWORK_INTERVAL_S)
    assert holds == [interval] * (total - _share() - 1), holds


async def test_a_network_past_its_turns_is_refused_and_books_nothing_while_another_goes_on(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, clock: list[float]
) -> None:
    checked: list[float] = []

    async def record(seconds: float) -> None:
        checked.append(seconds)

    await _complete_setup(client)
    client.cookies.clear()
    monkeypatch.setattr(auth_endpoints, "_wait_before_the_check", record)
    for n in range(_share()):
        assert await _login(client, f"203.0.113.{n + 1}", WRONG) == 401
    answers = [await _busy(client, f"203.0.113.{n + 50}", WRONG) for n in range(3)]
    assert answers == [(401, ""), (401, ""), (429, "login.busy")], answers
    booked = dict(auth_endpoints._network_turns)
    assert await _busy(client, "203.0.113.60", PASSWORD) == (429, "login.busy")
    assert auth_endpoints._network_turns == booked, "a 429 booked a turn"
    assert await _login(client, "198.51.100.7") == 200, "another network waited for this one"


async def test_a_wrong_name_and_a_wrong_password_answer_alike_from_any_number_of_networks(
    client: AsyncClient, db_session: AsyncSession, holds: list[float]
) -> None:
    """SEC-AUTH-1: the same answers and the same waits for the owner's name and a stranger's, and
    no lock to follow on either, so guesses spread over networks cannot tell which name is right."""
    await _complete_setup(client)
    client.cookies.clear()
    runs = {}
    for name, start in (("not-the-owner", 0), (USERNAME, 100)):
        auth_endpoints._start_the_installation_count_again()
        holds.clear()
        answers = [await _login(client, a, WRONG, name) for a in _spread(_limit() + 3, start)]
        runs[name] = (answers, list(holds))
    assert runs["not-the-owner"] == runs[USERNAME], runs
    assert runs[USERNAME] == ([401] * (_limit() + 3), [1.0, 2.0]), runs
    assert await _failures(db_session) == 0


def _each_request_has_a_session_of_its_own() -> None:
    """Requests at once each need a database session: the client fixture's one is shared. Set on
    the dict itself: the client fixture clears the overrides when the test ends."""

    async def session_per_request() -> AsyncGenerator[AsyncSession, None]:
        async with TestAsyncSessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = session_per_request


async def test_one_networks_sign_ins_in_flight_are_capped_and_no_other_network_meets_it(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Waiting side by side is bounded per network: past its cap a sign-in of that /24 is refused
    at once, before anything is checked, the right password as a wrong one; others still run."""
    await _complete_setup(client)
    client.cookies.clear()
    _each_request_has_a_session_of_its_own()
    release, waiting = asyncio.Event(), []

    async def held(seconds: float) -> None:
        waiting.append(seconds)
        await release.wait()

    monkeypatch.setattr(auth_endpoints, "_wait_before_the_check", held)
    auth_endpoints._installation_failures[:] = [_limit(), time.monotonic()]
    auth_endpoints._next_turn[0] = time.monotonic() + 1

    async def until(count: int) -> None:
        # Half a minute at most, by the clock: each sign-in reads the database in a thread of its own,
        # and a thousand turns of the loop were over before a busy runner had answered.
        for _ in range(3000):
            if len(waiting) >= count:
                return
            await asyncio.sleep(0.01)
        raise AssertionError(f"{len(waiting)} of {count} sign-ins reached their turn")

    cap = auth_endpoints._SIGN_INS_IN_FLIGHT_PER_PREFIX_MAX
    tasks = [asyncio.create_task(_login(client, f"203.0.113.{n + 1}", WRONG)) for n in range(cap)]
    await until(cap)
    assert await _login(client, "203.0.113.99") == 429
    assert await _login(client, "203.0.113.98", WRONG) == 429
    others = _spread(3)
    tasks += [asyncio.create_task(_login(client, address, WRONG)) for address in others]
    await until(cap + len(others))

    release.set()
    assert await asyncio.gather(*tasks) == [401] * (cap + len(others))
    assert auth_endpoints._sign_ins_in_flight == {}


async def test_a_passkey_sign_in_never_waits_for_the_installation_count(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, holds: list[float]
) -> None:
    monkeypatch.setattr(
        webauthn,
        "verify_authentication_response",
        lambda **_: SimpleNamespace(
            new_sign_count=2,
            credential_device_type=CredentialDeviceType.MULTI_DEVICE,
            credential_backed_up=True,
        ),
    )
    await _complete_setup(client)
    await _add_passkey(db_session)
    client.cookies.clear()
    for address in _spread(_limit() + 2):
        assert await _login(client, address, WRONG) == 401
    holds.clear()

    options = await client.post("/api/v1/auth/webauthn/login/options")
    assert options.status_code == 200, options.text
    resp = await client.post(
        "/api/v1/auth/webauthn/login/verify",
        json={"challenge_id": options.json()["challenge_id"], "credential": {"id": CREDENTIAL_ID}},
    )
    assert resp.status_code == 200, resp.text
    assert holds == []
    assert auth_endpoints._installation_failures[0] == 0, "a passkey sign-in lowers the count too"


async def test_a_wrong_name_counts_against_its_address_as_a_wrong_password_does(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The same answers for any name (#2015), and neither moves the account's count."""
    await _complete_setup(client)
    client.cookies.clear()
    stranger = [await _login(client, X, WRONG, "not-the-owner") for _ in range(_share() + 1)]
    # X and Y share a /24: its turns, covered above, start again for Y.
    auth_endpoints._start_the_installation_count_again()
    owner = [await _login(client, Y, WRONG) for _ in range(_share() + 1)]
    assert stranger == owner == [401] * _share() + [429], (stranger, owner)
    assert await _failures(db_session) == 0


async def test_after_its_wait_an_address_tries_again_without_moving_the_account(
    client: AsyncClient, db_session: AsyncSession, clock: list[float]
) -> None:
    """After its wait an address has its share again, and the account still counts nothing."""
    secret, _ = await _complete_setup(client)
    client.cookies.clear()
    for _ in range(_share()):
        assert await _login(client, X, WRONG) == 401
    assert await _login(client, X, WRONG) == 429

    clock[0] += _after_the_wait()
    for _ in range(_share()):
        assert await _login(client, X, WRONG) == 401
    assert await _login(client, X, WRONG) == 429
    assert await _failures(db_session) == 0
    await _sign_in(client, Y, secret)


async def test_the_right_password_ends_its_addresses_count(client: AsyncClient) -> None:
    """A typo or two before the right password leaves that address its full count afterwards."""
    await _complete_setup(client)
    client.cookies.clear()
    for _ in range(_share() - 1):
        assert await _login(client, X, WRONG) == 401
    assert await _login(client, X) == 200
    answers = [await _login(client, X, WRONG) for _ in range(_share() + 1)]
    assert answers == [401] * _share() + [429], answers


async def test_a_refused_address_finishes_with_a_recovery_code_on_its_challenge(
    client: AsyncClient,
) -> None:
    """The second step neither asks the address's count nor feeds it."""
    _secret, recovery = await _complete_setup(client)
    client.cookies.clear()
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": USERNAME, "password": PASSWORD},
        headers={"X-Forwarded-For": X},
    )
    assert resp.status_code == 200, resp.text
    challenge = resp.json()["challenge"]
    for _ in range(_share()):
        assert await _login(client, X, WRONG) == 401
    assert await _login(client, X, WRONG) == 429

    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": challenge, "recovery_code": recovery[0]},
        headers={"X-Forwarded-For": X},
    )
    assert resp.status_code == 200, resp.text


async def test_a_refused_address_signs_in_with_a_passkey(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        webauthn,
        "verify_authentication_response",
        lambda **_: SimpleNamespace(
            new_sign_count=2,
            credential_device_type=CredentialDeviceType.MULTI_DEVICE,
            credential_backed_up=True,
        ),
    )
    await _complete_setup(client)
    await _add_passkey(db_session)
    client.cookies.clear()
    for _ in range(_share()):
        assert await _login(client, X, WRONG) == 401
    assert await _login(client, X, WRONG) == 429

    headers = {"X-Forwarded-For": X}
    options = await client.post("/api/v1/auth/webauthn/login/options", headers=headers)
    assert options.status_code == 200, options.text
    resp = await client.post(
        "/api/v1/auth/webauthn/login/verify",
        json={"challenge_id": options.json()["challenge_id"], "credential": {"id": CREDENTIAL_ID}},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
