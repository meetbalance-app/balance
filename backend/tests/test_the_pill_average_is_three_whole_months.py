"""The pill's "above average" is taken over whole months the ledger saw from their 1st (#1568).

The window opened 90 days before the 1st of the running month, so on 20 May it began on 31 January:
that one day entered the average as a month of its own. A ledger begun in the middle of a month did
the same with its first days. Both pulled the average down, and the pill up.
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


def _groceries(day: date, amount: float) -> Transaction:
    return Transaction(id=f"t1568_{day.isoformat()}", account_id="acc_1568", booking_date=day,
                       amount=-amount, currency="EUR", category_id="cat_groceries")


@pytest.mark.parametrize(
    "history",
    [
        # 400 in each of February to April; the 20 on 31 January is a day of January, no month.
        [(date(2026, 1, 10), 400.0), (date(2026, 1, 31), 20.0), (date(2026, 2, 10), 400.0),
         (date(2026, 3, 10), 400.0), (date(2026, 4, 10), 400.0)],
        # Begun on 20 February: February is no month the ledger saw, March and April are.
        [(date(2026, 2, 20), 100.0), (date(2026, 3, 10), 400.0), (date(2026, 4, 10), 400.0)],
    ],
    ids=["a-day-of-january", "begun-mid-february"],
)
@time_machine.travel("2026-05-20 12:00:00", tick=False)
async def test_the_average_is_whole_months_the_ledger_saw(
    client: AsyncClient, db_session: AsyncSession, history: list[tuple[date, float]]
) -> None:
    """May's 500 against 400 a month is 25 % above average, whichever of the two ledgers."""
    db_session.add(Account(id="acc_1568", iban="NL00PILL0000015681", name="Current", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False))
    await db_session.flush()
    db_session.add_all([*(_groceries(day, amount) for day, amount in history),
                        _groceries(date(2026, 5, 10), 500.0)])
    await db_session.commit()
    body = (await client.get("/api/v1/dashboard/insights")).json()
    pills = [item for item in body if item["type"] == "avg_deviation"]
    assert [(p["params"]["category_id"], p["params"]["pct"]) for p in pills] == [("cat_groceries", 25)]
    assert pills[0]["params"]["avg"] == pytest.approx(400.0)
