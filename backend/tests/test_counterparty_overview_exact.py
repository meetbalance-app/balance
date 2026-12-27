"""`GET /counterparties/{name}` in exact money, in the installation's base (#1849, ADR-0045).

The page converted each row to euros as a float and added the floats: a dollar base was answered
in euros, and a figure on half a cent went where the binary product fell (20 yen at 160 a euro are
0.125 euros, which `round` took to 0.12). Each figure is now its rows' minor-unit twins, each
currency's total converted once into the base. With EUR and with USD as the base.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio


async def test_a_counterpartys_figures_are_each_currency_total_converted_once(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    today = today_local()
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db_session.add(ExchangeRate(currency="JPY", rate=1.0 / 160, quote="160", source="ecb"))
    db_session.add_all(
        Transaction(
            id=id_, account_id=None, booking_date=when, value_date=when, amount=amount,
            currency=currency, counterparty_name="Yen Shop", category_id="cat_groceries",
            categorization_source="dictionary", is_internal_transfer=False,
            is_manual_override=False,
        )
        for id_, when, amount, currency in (
            ("yen_1", today, -20.0, "JPY"),
            ("yen_2", today, 12.34, "EUR"),
        )
    )
    await db_session.commit()
    resp = await client.get("/api/v1/counterparties/Yen%20Shop")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # 20 yen: 0.125 euros (0.13) or 0.15625 dollars (0.16); 12.34 euros: 15.425 dollars (15.43).
    paid, received = {"EUR": (0.13, 12.34), "USD": (0.16, 15.43)}[base_currency.code]
    assert (body["paid_total"], body["received_total"]) == (paid, received)
    month = next(m for m in body["months"] if m["month"] == today.strftime("%Y-%m"))
    assert (month["paid"], month["received"]) == (paid, received)
    groceries = next(c for c in body["categories"] if c["category_id"] == "cat_groceries")
    # The category's net: 12.34 euros less 20 yen, each currency's total converted once.
    assert groceries["amount"] == {"EUR": 12.21, "USD": 15.27}[base_currency.code]
    assert body["unconvertible_currencies"] == []
    assert date.fromisoformat(body["first_date"]) == today
