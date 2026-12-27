"""The setup wizard's wrong passwords count per address, as the sign-in's do (#2146, item 1).

After `scripts/reset_2fa` both wizard steps ask for the account's own password and counted every
wrong one straight on the account (#1978), so one address that knew the username could keep the
owner out of setup with the account's limit of wrong passwords, the fault #2124 fixed for the
sign-in. They then went through the sign-in's share, one address putting at most half the limit,
rounded up, on the account. Since #2625 they put nothing on the account's lock at all: the
address is refused (429) for the lockout's minutes once it has sent that share, and another
address still sets up. Guesses from many addresses that add up past the limit meet the account's
setup brake, a wait and never a lock (#2628, `test_setup_after_a_2fa_reset_asks_for_the_password.py`).

The addresses are what `resolve_client_ip` makes of `X-Forwarded-For` from the trusted loopback
peer the test client is, as behind the bundled proxy.
"""
from __future__ import annotations

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.auth import AuthUser
from tests.test_setup_after_a_2fa_reset_asks_for_the_password import (
    PASSWORD,
    STRANGER,
    USERNAME,
    _reset_2fa,
    _set_up,
)

pytestmark = pytest.mark.asyncio

X = "203.0.113.41"
Y = "203.0.113.42"


def _limit() -> int:
    return get_settings().LOGIN_MAX_FAILED_ATTEMPTS


def _share() -> int:
    return (_limit() + 1) // 2


async def _begin(client: AsyncClient, address: str, password: str) -> int:
    resp = await client.post(
        "/api/v1/auth/setup",
        json={"username": USERNAME, "password": password},
        headers={"X-Forwarded-For": address},
    )
    return resp.status_code


async def _confirm(client: AsyncClient, address: str, password: str, code: str = "123456") -> int:
    resp = await client.post(
        "/api/v1/auth/setup/confirm",
        json={"username": USERNAME, "password": password, "code": code},
        headers={"X-Forwarded-For": address},
    )
    return resp.status_code


async def _failures(db: AsyncSession) -> int:
    return (await db.execute(select(AuthUser.failed_attempts))).scalar_one()


async def _owner_sets_up_from(client: AsyncClient, address: str) -> None:
    resp = await client.post(
        "/api/v1/auth/setup",
        json={"username": USERNAME, "password": PASSWORD},
        headers={"X-Forwarded-For": address},
    )
    assert resp.status_code == 200, resp.text
    code = pyotp.TOTP(resp.json()["secret"]).now()
    assert await _confirm(client, address, PASSWORD, code) == 200


async def test_the_accounts_limit_on_setup_from_one_address_leaves_another_setting_up(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The issue's sentence: the account's limit of wrong passwords on /setup from one address,
    then the right password from another starts setup. Before, that answered 423. The account's
    setup brake counts only the ones whose password was checked, the address's share, which stays
    below the brake's free limit (#2625, #2628)."""
    await _set_up(client)
    await _reset_2fa(client, db_session, monkeypatch)

    answers = [await _begin(client, X, STRANGER) for _ in range(_limit())]
    counted = await _failures(db_session)

    await _owner_sets_up_from(client, Y)
    status = (await client.get("/api/v1/auth/status")).json()
    assert status["setup_complete"] is True and status["authenticated"] is True
    assert answers == [401] * _share() + [429] * (_limit() - _share()), answers
    assert counted == _share()


async def test_the_confirm_step_counts_against_the_same_share(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Wrong passwords on either step are one address's share between them: the confirm step
    from the same address is refused at the share, the right password included, and the account's
    setup brake counts only the share whose password was checked (#2625, #2628)."""
    await _set_up(client)
    await _reset_2fa(client, db_session, monkeypatch)

    answers = []
    for attempt in range(_limit()):
        if attempt % 2:
            answers.append(await _confirm(client, X, STRANGER))
        else:
            answers.append(await _begin(client, X, STRANGER))

    assert answers == [401] * _share() + [429] * (_limit() - _share()), answers
    assert await _confirm(client, X, PASSWORD) == 429
    assert await _begin(client, X, PASSWORD) == 429
    assert await _failures(db_session) == _share()
    await _owner_sets_up_from(client, Y)
