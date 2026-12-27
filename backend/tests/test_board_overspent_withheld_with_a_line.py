"""What the envelopes are short is withheld when an envelope's figure is (#2011).

THE DEFECT. `total_overspent` summed the envelopes in the red and skipped every line whose
available was withheld, so a board with one envelope in a currency without a rate printed the
other envelopes' shortfall as the whole of it, beside a Ready to assign withheld on that same
envelope. An envelope not measured may be short as well: the sum is withheld on the condition that
withholds `total_available`, and with it the pool.
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

_MONTH = "2026-08"
_DAY = date(2026, 8, 10)
# August is the month we are in, where Food stands at its plan of 50: a recorded past month without
# its row reads 0 assigned (#2260).
_TODAY = "2026-08-20 12:00:00"


async def _seed(db: AsyncSession, *, unconvertible: bool) -> None:
    db.add_all(
        [
            Category(id="cat_ow_food", name="Food", color="#71717a", monthly_budget=50.0),
            Category(id="cat_ow_trip", name="Trip", color="#71717a", monthly_budget=100.0),
            Account(
                id="acc_ow", iban="NL00OWAC0000000001", name="Overspent", balance=2000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
        ]
    )
    await db.flush()
    db.add_all(
        [
            # Food is 30 in the red, in euros.
            Transaction(id="ow_food", account_id="acc_ow", booking_date=_DAY, amount=-80.0,
                        currency="EUR", category_id="cat_ow_food", is_internal_transfer=False),
            # The trip's spend, in dollars, with no dollar rate loaded when `unconvertible`.
            Transaction(id="ow_trip", account_id="acc_ow", booking_date=_DAY, amount=-40.0,
                        currency="USD" if unconvertible else "EUR", category_id="cat_ow_trip",
                        is_internal_transfer=False),
        ]
    )
    await db.commit()


async def _board(client: AsyncClient) -> dict:
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_a_withheld_envelope_withholds_what_the_envelopes_are_short(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, unconvertible=True)
    board = await _board(client)
    assert board["total_available"] is None
    assert board["ready_to_assign"] is None
    assert board["total_overspent"] is None


@pytest.mark.asyncio
@time_machine.travel(_TODAY, tick=False)
async def test_every_envelope_measured_publishes_the_shortfall(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # The same board with the trip in euros: Food's 30 is the whole of it, and the pool stands.
    await _seed(db_session, unconvertible=False)
    board = await _board(client)
    food = next(i for i in board["items"] if i["category_id"] == "cat_ow_food")
    assert food["available_amount"] == pytest.approx(-30.0)
    assert board["total_overspent"] == pytest.approx(30.0)
    assert board["ready_to_assign"] is not None
