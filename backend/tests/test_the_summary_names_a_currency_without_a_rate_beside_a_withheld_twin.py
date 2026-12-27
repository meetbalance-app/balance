"""The summary names a currency without a rate even when a row in it has no twin (#2148, item 3).

`unconvertible_currencies` promises the currencies in the selection with no rate. It asked the
currency's total whether it converts, and skipped a currency whose total was already withheld by a
row without its minor-unit twin (#2107): a selection in dollars, with no dollar rate and one dollar
row without its twin, answered null totals and named no currency, so the reader was told nothing
of the missing rate. A twin withheld in a currency that HAS a rate still names nothing.
"""
from __future__ import annotations

from datetime import date

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction


async def _dollars_without_a_twin(db: AsyncSession) -> dict[str, str]:
    db.add(Account(id="acc_usd_2148", iban="NL00USDS0000002148", name="Dollars", balance=0.0,
                   currency="USD", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all([
        Transaction(id="txn_usd_in_2148", account_id="acc_usd_2148", booking_date=date(2026, 9, 1),
                    amount=100.0, currency="USD", is_internal_transfer=False),
        Transaction(id="txn_usd_out_2148", account_id="acc_usd_2148", booking_date=date(2026, 9, 2),
                    amount=-40.0, currency="USD", is_internal_transfer=False),
    ])
    await db.commit()
    await db.execute(text("UPDATE transactions SET amount_minor = NULL WHERE id = 'txn_usd_out_2148'"))
    await db.commit()
    return {"account_id": "acc_usd_2148"}


async def test_a_currency_without_a_rate_is_named_beside_a_withheld_twin(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    params = await _dollars_without_a_twin(db_session)

    response = await client.get("/api/v1/transactions/summary", params=params)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["total_abs_base"], body["net_base"]) == (None, None)
    # Before: [], the withheld total skipped before the rate was asked.
    assert body["unconvertible_currencies"] == ["USD"]


async def test_a_currency_with_a_rate_is_not_named_beside_a_withheld_twin(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(ExchangeRate(currency="USD", rate=1.0 / 1.1, quote="1.1", source="ecb"))
    params = await _dollars_without_a_twin(db_session)

    body = (await client.get("/api/v1/transactions/summary", params=params)).json()

    assert (body["total_abs_base"], body["net_base"]) == (None, None)
    assert body["unconvertible_currencies"] == [], "the rate is there; only the row's twin is missing"
