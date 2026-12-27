"""A row stored with a code that names no currency still takes a split or a new amount (#1870).

Before #1886 a statement import kept what a currency cell held, upper-cased and cut to three
characters: "€", or "202" from a date under a "Valuta" header. The grid check of #1870 asked the
money core for that code's grid, the core reads none off such a code, and so every split and every
new amount on such a row came back 422 ("a currency is a three-letter ISO 4217 code in capitals"),
whatever the amount. The check now reads the code a row holds as the twins' triggers do
(`money_minor_triggers.scale_sql`): in capitals, and at a hundredth where it names no currency. An
amount on that grid is taken and one off it is still refused; a code stored in small letters meets
the grid of its capitals.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

ROW = "tx_stored_code"


async def _a_row(db: AsyncSession, currency: str, total: float) -> Transaction:
    row = Transaction(id=ROW, account_id=None, booking_date=date(2026, 5, 15), amount=total, currency=currency)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


def _splits(parts: list[float]) -> dict[str, object]:
    return {"splits": [{"category_id": "cat_groceries", "amount": part} for part in parts]}


@pytest.mark.parametrize("stored", ["€", "202", "€€€"], ids=["euro-sign", "date-digits", "fuzzer-code"])
async def test_a_split_on_a_row_in_no_currency_is_taken_on_a_hundredth(
    client: AsyncClient, db_session: AsyncSession, stored: str
) -> None:
    row = await _a_row(db_session, stored, -100.0)
    # The grid the triggers write this row's twin at: a hundredth.
    assert row.amount_minor == -10000

    taken = await client.patch(f"/api/v1/transactions/{ROW}", json=_splits([-33.33, -66.67]))
    assert taken.status_code == 200, taken.text

    refused = await client.patch(f"/api/v1/transactions/{ROW}", json=_splits([-33.333, -66.667]))
    assert refused.status_code == 422 and "more decimals than" in refused.text, refused.text


async def test_a_code_stored_in_small_letters_meets_the_grid_of_its_capitals(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    row = await _a_row(db_session, "jpy", -1000.0)
    # The triggers read "jpy" as yen: whole units.
    assert row.amount_minor == -1000

    refused = await client.patch(f"/api/v1/transactions/{ROW}", json=_splits([-333.5, -666.5]))
    assert refused.status_code == 422 and "more decimals than JPY has" in refused.text, refused.text
    taken = await client.patch(f"/api/v1/transactions/{ROW}", json=_splits([-333, -667]))
    assert taken.status_code == 200, taken.text
