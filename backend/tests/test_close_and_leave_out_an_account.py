"""Close, reopen and leave out an account through `PATCH /accounts/{id}` (#1078, F21 and F41).

The reader's two words beside hiding. Both keep the account in `GET /accounts`, which is where the
accounts panel draws its rows: a closed account and one left out stay in the list (the owner's
decision of 4 October 2026), only a hidden one leaves it. Both take it out of today's totals, so
each opens a period out (`AccountHidePeriod`, #1974) that the history reads, and closes it when
the reader takes the word back. A closing day after today is refused, and a change that does not
name the closing day leaves it as it was.
"""
from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_hide_period import AccountHidePeriod
from app.schemas.account import CLOSED_AFTER_TODAY

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 9, 20, 10, 0, tzinfo=UTC)
TODAY = date(2026, 9, 20)
ACCOUNT = "acc_1078_api"


async def _account(db: AsyncSession) -> None:
    db.add(
        Account(
            id=ACCOUNT, iban="NL00CLSE0000001078", name="Old savings", balance=250.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="savings", balance_source="provider",
        )
    )
    await db.commit()


async def _listed(client: AsyncClient) -> dict[str, dict]:
    response = await client.get("/api/v1/accounts")
    assert response.status_code == 200, response.text
    return {row["id"]: row for row in response.json()}


async def _periods(db: AsyncSession) -> list[tuple[date, date | None]]:
    rows = await db.execute(
        select(AccountHidePeriod.hidden_on, AccountHidePeriod.restored_on)
        .where(AccountHidePeriod.account_id == ACCOUNT)
        .order_by(AccountHidePeriod.id)
    )
    return [tuple(row) for row in rows.all()]


@time_machine.travel(NOW, tick=False)
async def test_a_closed_account_stays_in_the_list_and_reopens(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    closed = await client.patch(f"/api/v1/accounts/{ACCOUNT}", json={"closed_on": "2026-09-12"})
    assert closed.status_code == 200, closed.text
    assert closed.json()["closed_on"] == "2026-09-12"
    assert (await _listed(client))[ACCOUNT]["closed_on"] == "2026-09-12"
    assert await _periods(db_session) == [(TODAY, None)]

    # A rename names no closing day, and leaves it.
    renamed = await client.patch(f"/api/v1/accounts/{ACCOUNT}", json={"name": "Old savings 2"})
    assert renamed.json()["closed_on"] == "2026-09-12"

    reopened = await client.patch(f"/api/v1/accounts/{ACCOUNT}", json={"closed_on": None})
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["closed_on"] is None
    assert await _periods(db_session) == [(TODAY, TODAY)]
    summary = (await client.get("/api/v1/accounts/summary")).json()
    assert summary["total_base"] == pytest.approx(250.0)


@time_machine.travel(NOW, tick=False)
async def test_a_closing_day_after_today_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    response = await client.patch(f"/api/v1/accounts/{ACCOUNT}", json={"closed_on": "2026-09-21"})

    assert response.status_code == 422, response.text
    assert CLOSED_AFTER_TODAY in response.text
    stored = await db_session.get(Account, ACCOUNT)
    assert stored is not None and stored.closed_on is None
    # Today itself is a closing day.
    assert (
        await client.patch(f"/api/v1/accounts/{ACCOUNT}", json={"closed_on": TODAY.isoformat()})
    ).status_code == 200


@time_machine.travel(NOW, tick=False)
async def test_an_account_left_out_stays_in_the_list_and_counts_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    left = await client.patch(f"/api/v1/accounts/{ACCOUNT}", json={"counts_in": False})
    assert left.status_code == 200, left.text
    assert left.json()["counts_in"] is False
    assert (await _listed(client))[ACCOUNT]["counts_in"] is False
    assert (await client.get("/api/v1/accounts/summary")).json()["total_base"] == pytest.approx(0)
    assert await _periods(db_session) == [(TODAY, None)]

    back = await client.patch(f"/api/v1/accounts/{ACCOUNT}", json={"counts_in": True})
    assert back.json()["counts_in"] is True
    assert await _periods(db_session) == [(TODAY, TODAY)]
    assert (await client.get("/api/v1/accounts/summary")).json()["total_base"] == pytest.approx(
        250.0
    )


@time_machine.travel(NOW, tick=False)
async def test_a_hidden_account_still_leaves_the_list(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The control: hiding is the one word that takes an account off the list."""
    await _account(db_session)
    await client.patch(f"/api/v1/accounts/{ACCOUNT}", json={"hidden_by_user": True})

    assert ACCOUNT not in await _listed(client)
    response = await client.get("/api/v1/accounts", params={"include_hidden": True})
    assert ACCOUNT in {row["id"] for row in response.json()}
