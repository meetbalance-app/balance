"""An envelope with no row and a withheld ceiling is unmeasured in the health score (#2107, item 3).

The health score's budget part counts every envelope with a ceiling, the ones the category breakdown
has no row for included (#1578, `_usage_without_a_row`). That list kept an envelope only where its
ceiling was a figure above zero, so one whose ceiling the board withheld (last month spent yen
nobody has a rate for, so this month's carry-in is unknown) left the part silently, where a row with
such a ceiling is carried as a NaN usage and counted as unmeasured. It is a NaN usage now.
"""
from __future__ import annotations

import math
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.dashboard import _category_breakdown
from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_rollover
from app.services.budget_envelopes import month_key_for_date

pytestmark = pytest.mark.asyncio


async def _seed(db: AsyncSession) -> tuple[date, date]:
    """A quiet envelope of 400 whose carry-in is withheld, and one of 100 that spent 50 this month."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(Account(id="acc_2107_env", iban="NL91ENVL0000021071", name="Payment", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    db.add(Category(id="cat_2107_quiet", name="Quiet 2107", monthly_budget=400.0))
    db.add(Category(id="cat_2107_spent", name="Spent 2107", monthly_budget=100.0))
    await db.flush()
    today = today_local()
    first = today.replace(day=1)
    last_month = date(first.year - 1, 12, 1) if first.month == 1 else date(first.year, first.month - 1, 1)
    # The walk runs from the category's first envelope, so last month has one.
    db.add(BudgetEnvelope(id="env_2107_quiet", month_key=month_key_for_date(last_month),
                          category_id="cat_2107_quiet", budgeted_amount=400.0))
    db.add(Transaction(id="t2107_jpy", account_id="acc_2107_env", amount=-5000.0, currency="JPY",
                       booking_date=last_month, description="t2107_jpy", category_id="cat_2107_quiet"))
    db.add(Transaction(id="t2107_eur", account_id="acc_2107_env", amount=-50.0, currency="EUR",
                       booking_date=first, description="t2107_eur", category_id="cat_2107_spent"))
    await db.commit()
    board = await budget_rollover.board_with_standing_budgets(db, month_key=month_key_for_date(today))
    # THE INSTRUMENT: the board has no ceiling for the quiet envelope this month.
    assert board["cat_2107_quiet"].opening_balance is None
    return first, today


async def test_the_usage_of_an_envelope_without_a_row_and_a_withheld_ceiling_is_a_nan(
    db_session: AsyncSession,
) -> None:
    first, today = await _seed(db_session)
    breakdown, usages = await _category_breakdown(from_date=first, to_date=today, db=db_session)
    assert "cat_2107_quiet" not in {item.category_id for item in breakdown.items}
    # Before: [], the envelope left the list.
    assert len(usages) == 1 and math.isnan(usages[0])


async def test_the_health_score_counts_it_as_unmeasured(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    first, today = await _seed(db_session)
    body = (
        await client.get(
            "/api/v1/dashboard/financial-health",
            params={"from_date": first.isoformat(), "to_date": today.isoformat()},
        )
    ).json()
    budget = next(i for i in body["financial_health_trace"]["inputs"] if i["name"] == "budget")
    # Before: within 1 of 1 and nothing unmeasured, as if the quiet envelope had no ceiling.
    assert (budget["detail"]["within"], budget["detail"]["total"]) == (1, 1)
    assert budget["detail"]["unmeasured"] == 1
