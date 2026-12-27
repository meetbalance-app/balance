"""The balance the bookings add up to is summed per currency, then converted (#1727).

`GET /accounts/{id}/reconcile` sets the stored balance, in the account's currency, beside what the
account's bookings add up to. A booking is in its OWN currency, which need not be the account's,
and a raw SUM counted 400 USD on a euro account as EUR 400. The comparison was off by the rate,
and `POST` would have written that figure as the balance.

A currency with no rate on file leaves the sum unanswerable: both routes refuse it rather than show
or write a figure nobody could work out.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction


async def _euro_account_with(db: AsyncSession, currency: str) -> None:
    day = today_local() - timedelta(days=3)
    db.add(
        Account(
            id="acc_rec_fx",
            iban="NL02RECF0000000002",
            name="Current",
            balance=300.0,
            balance_source="provider",
            currency="EUR",
            is_active=True,
            is_own_account=True,
        )
    )
    await db.flush()
    db.add_all(
        [
            Transaction(id="t_rec_fx_eur", account_id="acc_rec_fx", booking_date=day, amount=100.0,
                        currency="EUR", description="salary"),
            Transaction(id="t_rec_fx_other", account_id="acc_rec_fx", booking_date=day, amount=400.0,
                        currency=currency, description="refund"),
            ExchangeRate(currency="USD", rate=0.5, source="test"),
        ]
    )
    await db.commit()


@pytest.mark.asyncio
async def test_a_booking_in_another_currency_is_converted_before_it_is_added(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _euro_account_with(db_session, "USD")

    check = await client.get("/api/v1/accounts/acc_rec_fx/reconcile")

    assert check.status_code == 200, check.text
    body = check.json()
    assert body["derived_balance"] == pytest.approx(300.0), "400 USD was added to the euro sum as EUR 400"
    assert body["difference"] == pytest.approx(0.0)
    assert body["transaction_count"] == 2


@pytest.mark.asyncio
async def test_a_currency_with_no_rate_is_refused_and_nothing_is_written(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _euro_account_with(db_session, "JPY")

    check = await client.get("/api/v1/accounts/acc_rec_fx/reconcile")
    applied = await client.post("/api/v1/accounts/acc_rec_fx/reconcile")

    assert check.status_code == 409, check.text
    assert applied.status_code == 409, applied.text
    assert "exchange rate" in applied.json()["detail"]
    stored = await db_session.get(Account, "acc_rec_fx")
    assert stored is not None
    await db_session.refresh(stored)
    assert stored.balance == pytest.approx(300.0)
    assert stored.balance_as_of is None
