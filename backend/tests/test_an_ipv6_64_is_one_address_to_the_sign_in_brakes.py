"""The sign-in brakes count an IPv6 address by its /64, as the waitlist does (#2080).

The per-address rate limit and the per-address brake on wrong passwords (#2124) counted the exact
address. One machine on IPv6 usually holds a whole /64, which is 2^64 addresses: a new one per try
and neither brake ever saw a second try, so the account's own lock was the only bound left. Now an
IPv6 address counts as its /64, an IPv4-mapped one as its IPv4 address, and an IPv4 address as
itself. Another /64 still has a budget of its own.

The addresses are what `resolve_client_ip` makes of `X-Forwarded-For` from the trusted loopback
peer the test client is, as behind the bundled proxy.
"""

from __future__ import annotations

import pyotp
import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

pytestmark = pytest.mark.asyncio

WRONG = "wrong-wrong-wrong"
ONE_64 = [f"2001:db8:5:6::{n:x}" for n in range(1, 40)]
OTHER_64 = "2001:db8:5:7::1"


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def _login(client: AsyncClient, address: str, password: str = PASSWORD) -> int:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": USERNAME, "password": password},
        headers={"X-Forwarded-For": address},
    )
    return resp.status_code


def _share() -> int:
    return (get_settings().LOGIN_MAX_FAILED_ATTEMPTS + 1) // 2


async def test_the_rate_limit_counts_a_64_as_one_address(client: AsyncClient) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    limit = auth_endpoints._LOGIN_RATE_LIMIT
    answers = [await _login(client, address) for address in ONE_64[: limit + 2]]

    assert answers == [200] * limit + [429, 429], answers
    assert await _login(client, OTHER_64) == 200


async def test_wrong_passwords_from_one_64_meet_the_address_brake(client: AsyncClient) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    answers = [await _login(client, address, WRONG) for address in ONE_64[: _share() + 1]]

    assert answers == [401] * _share() + [429], answers
    # Refused before the password is looked at, the right one from yet another address of it too.
    assert await _login(client, ONE_64[_share() + 1]) == 429
    assert await _login(client, OTHER_64) == 200


async def test_a_sign_in_from_the_64_clears_what_another_address_of_it_counted(
    client: AsyncClient,
) -> None:
    """A sign-in ends the /64's run of wrong passwords, not only its own exact address's: after it,
    another address of the same /64 has the whole share again."""
    secret, _ = await _complete_setup(client)
    client.cookies.clear()
    assert [await _login(client, ONE_64[0], WRONG) for _ in range(_share() - 1)] == [401] * (
        _share() - 1
    )

    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": USERNAME, "password": PASSWORD},
        headers={"X-Forwarded-For": ONE_64[1]},
    )
    assert resp.status_code == 200, resp.text
    resp = await client.post(
        "/api/v1/auth/login/totp",
        json={"challenge": resp.json()["challenge"], "code": pyotp.TOTP(secret).now()},
        headers={"X-Forwarded-For": ONE_64[1]},
    )
    assert resp.status_code == 200, resp.text
    client.cookies.clear()

    answers = [await _login(client, ONE_64[2 + n], WRONG) for n in range(_share() + 1)]
    assert answers == [401] * _share() + [429], answers


async def test_an_ipv4_mapped_address_counts_as_its_ipv4_address(client: AsyncClient) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    answers = [await _login(client, "203.0.113.40", WRONG) for _ in range(_share())]

    assert answers == [401] * _share(), answers
    assert await _login(client, "::ffff:203.0.113.40") == 429
