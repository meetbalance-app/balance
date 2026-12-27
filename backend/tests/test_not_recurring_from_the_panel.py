"""A charge the reader marks as not recurring leaves at once, and comes back the same way (#2059).

The transaction panel's "Not recurring" sets `is_recurring_override` to false on the one payment the
reader opened, and the detector drops every payment to that counterparty. Two things kept it on
screen: the detector's answer is cached for ten minutes and the PATCH cleared that cache only on a
new category, so `/recurring`, the forecast and Safe to spend's bills answered from the cache; and
the rows' stored `is_subscription` / `is_fixed_cost`, which light the panel's two type chips and the
list's subscription filter, were rewritten only by a sync. Each payment is on the 10th of the twelve
months before the running one, every day from `today_local()`, so each charge is due this month.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.recurring_expenses import _refresh_flags

pytestmark = pytest.mark.asyncio

_STOPPED = "NL00SPOT0000002059"
_CONTROL = "NL00GYMS0000002059"
#: The payment the reader opens: the last one to the charge that stopped.
_OPENED = "txn_2059_SPOT_1"


def _tenth(months_back: int) -> date:
    first = today_local().replace(day=1)
    for _ in range(months_back):
        first = (first - timedelta(days=1)).replace(day=1)
    return first.replace(day=10)


async def _ledger(db: AsyncSession) -> None:
    db.add(Account(id="acc_2059", iban="NL00CURR0000002059", name="Current", balance=5000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all([
        Transaction(
            id=f"txn_2059_{iban[4:8]}_{k}", account_id="acc_2059", booking_date=_tenth(k),
            value_date=_tenth(k), amount=-amount, currency="EUR", counterparty_name=name,
            counterparty_iban=iban, sepa_mandate_ref=f"MND-{iban[4:8]}", is_internal_transfer=False,
        )
        for name, iban, amount in (("Spotify", _STOPPED, 12.99), ("Fitclub", _CONTROL, 30.0))
        for k in range(1, 13)
    ])
    await db.commit()
    # The flags as the last sync left them.
    await _refresh_flags(db)
    await db.commit()


async def _where_it_stands(client: AsyncClient) -> tuple[set[str], set[str], set[str]]:
    """The charges in `/recurring` (the subscriptions card), the forecast and Safe to spend."""
    recurring = (await client.get("/api/v1/dashboard/recurring")).json()
    forecast = (await client.get("/api/v1/dashboard/forecast")).json()["upcoming_recurring"]
    bills = (await client.get("/api/v1/dashboard/safe-to-spend")).json()["bills"]
    return (
        {row["counterparty_iban"] for row in recurring},
        {row["label"] for row in forecast},
        {bill["label"] for bill in bills},
    )


async def _flags(db: AsyncSession, iban: str) -> set[tuple[bool, bool]]:
    """(is_subscription, is_fixed_cost) over every payment to ``iban``, read from the database."""
    rows = await db.execute(
        select(Transaction.is_subscription, Transaction.is_fixed_cost).where(
            Transaction.counterparty_iban == iban
        )
    )
    return {(bool(sub), bool(fixed)) for sub, fixed in rows.all()}


async def _mark(client: AsyncClient, value: bool | None) -> dict[str, object]:
    response = await client.patch(
        f"/api/v1/transactions/{_OPENED}", json={"is_recurring_override": value}
    )
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    assert body["is_recurring_override"] is value
    return body


async def test_the_charge_leaves_the_list_the_forecast_and_the_bills_at_once_and_comes_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    # Read once first, so the detector's answer is cached as it is on a dashboard already open.
    everything = ({_STOPPED, _CONTROL}, {"Spotify", "Fitclub"}, {"Spotify", "Fitclub"})
    assert await _where_it_stands(client) == everything

    await _mark(client, False)
    assert await _where_it_stands(client) == ({_CONTROL}, {"Fitclub"}, {"Fitclub"})

    await _mark(client, None)
    assert await _where_it_stands(client) == everything


async def test_the_panel_chips_and_the_list_filter_follow_the_mark_both_ways(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    assert await _flags(db_session, _STOPPED) == {(True, False)}
    control = await _flags(db_session, _CONTROL)
    assert control != {(False, False)}

    marked = await _mark(client, False)
    # The panel's two type chips read these off the answer.
    assert (marked["is_subscription"], marked["is_fixed_cost"]) == (False, False)
    # Every payment to the counterparty, not only the one marked: the list's filter reads them.
    assert await _flags(db_session, _STOPPED) == {(False, False)}
    assert await _flags(db_session, _CONTROL) == control

    back = await _mark(client, None)
    assert (back["is_subscription"], back["is_fixed_cost"]) == (True, False)
    assert await _flags(db_session, _STOPPED) == {(True, False)}
