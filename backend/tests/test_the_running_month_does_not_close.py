"""A month closes once it has ended, never while it runs (#1978).

`close_month` refused a month while an OLDER one was open, and nothing else: `POST
/budgets/envelopes/close-month` closed the running month, or one still to come, on request. Its
spend is still arriving, so the close took a figure that is not final, wrote its rollover into the
next month's opening balance, and the closed rows stopped following the bookings after it. The
scheduled close only ever takes the month that ended and `scripts.close_stuck_months` never the
running one; the route now refuses it too, with the reason. The month that just ended still closes.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes

pytestmark = pytest.mark.asyncio

RUNNING = budget_envelopes.month_key_for_date(today_local())


async def _a_planned_month(db: AsyncSession, month: str) -> None:
    """Groceries budgeted 200 with 50 spent on the month's first day, and the month's plan written."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 200.0 if category.id == "cat_groceries" else 0.0
    db.add(
        Account(
            id="acc_running_month", iban="NL91ABNA0417164302", name="Running month account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    first = date(int(month[:4]), int(month[5:]), 1)
    db.add(
        Transaction(
            id=f"txn_running_{month}", account_id="acc_running_month", booking_date=first,
            value_date=first, amount=-50.0, currency="EUR", category_id="cat_groceries",
        )
    )
    await db.commit()
    await budget_envelopes.record_month_plan(db, month)
    await db.commit()


async def _statuses(db: AsyncSession, month: str) -> set[str]:
    db.expire_all()
    rows = await db.execute(select(BudgetEnvelope.status).where(BudgetEnvelope.month_key == month))
    return set(rows.scalars().all())


@pytest.mark.parametrize("ahead", [0, 1], ids=["running", "to-come"])
async def test_a_month_that_has_not_ended_is_refused(
    client: AsyncClient, db_session: AsyncSession, ahead: int
) -> None:
    month = budget_envelopes.shift_month_key(RUNNING, ahead)
    await _a_planned_month(db_session, month)
    assert await _statuses(db_session, month) == {"open"}

    close = await client.post(
        "/api/v1/budgets/envelopes/close-month", json={"month_key": month, "carry_deficit": True}
    )

    assert close.status_code == 422, close.text
    assert "has not ended" in close.json()["detail"]
    assert await _statuses(db_session, month) == {"open"}, "nothing closed"


async def test_the_month_that_just_ended_still_closes(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    ended = budget_envelopes.shift_month_key(RUNNING, -1)
    await _a_planned_month(db_session, ended)

    close = await client.post(
        "/api/v1/budgets/envelopes/close-month", json={"month_key": ended, "carry_deficit": True}
    )

    assert close.status_code == 200, close.text
    assert await _statuses(db_session, ended) == {"closed"}
