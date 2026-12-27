"""#1707 — every reader that splits a row leaves an excluded category out PER PART, as the board does.

The owner's decision of 28 September 2026: #1580 holds, exclusion per part is the rule. The board
and the budget dataset of the report builder already read that way; the report builder's category
blocks, the dashboard's category card and the copilot's spending-velocity insight did not:

- the report builder split a row without skipping an excluded part, so the part stood in the
  report as spending, and a counted part under an excluded parent was missing;
- the dashboard's card kept the clause on the parent row beside the exclusion per part, so a
  counted part under an excluded parent was missing, and the excluded part came back as
  "Uncategorized" in the remainder against the Expenses KPI;
- `insights._category_trend` passed no exclusion at all.

The issue's own example, Business left out of the totals:
- row A, filed under Groceries, -150: Groceries -90 and Business -60;
- row B, filed under Business, -100: Business -30 and Groceries -70.
The board says Groceries 160, and so must every reader below, with no line for Business or
Uncategorized.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def _spent(db: AsyncSession, month: str, category_ids: list[str]) -> dict[str, float]:
    """The board's spend per envelope at the conversion the database holds, as numbers to compare
    (`_sum_spending_for_month_in_base`, #1849); NaN where it is withheld."""
    from app.services import budget_envelopes, exact_figures

    exact = await budget_envelopes._sum_spending_for_month_in_base(
        db, month, category_ids, *await exact_figures.conversion(db)
    )
    return {cid: math.nan if spent is None else float(spent.amount) for cid, spent in exact.items()}

GROC = "cat_groc_1707"
BUSINESS = "cat_business_1707"
GROC_NAME = "Groceries 1707"
BUSINESS_NAME = "Business 1707"


def _month_start(months_back: int) -> date:
    first = today_local().replace(day=1)
    for _ in range(months_back):
        first = (first - timedelta(days=1)).replace(day=1)
    return first


def _split(tid: str, day: date, parent: str, parts: list[tuple[str, float]]) -> Transaction:
    return Transaction(
        id=tid, account_id="acc_1707", booking_date=day, currency="EUR", category_id=parent,
        amount=sum(amount for _, amount in parts),
        splits=[{"category_id": cid, "amount": amount} for cid, amount in parts],
    )


async def _seed(db: AsyncSession) -> None:
    """Rows A and B in each of the last three months; in the three before them a split that the
    spending-velocity insight reads as the earlier level: Groceries 100, and Business 20."""
    db.add(Account(
        id="acc_1707", iban="NL00SPLT0000017071", name="Current", balance=0.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True,
    ))
    db.add(Category(id=GROC, name=GROC_NAME, monthly_budget=400.0))
    db.add(Category(id=BUSINESS, name=BUSINESS_NAME, is_excluded_from_cashflow=True))
    await db.flush()
    for back in (6, 5, 4):
        day = _month_start(back) + timedelta(days=14)
        db.add(_split(f"t_1707_p{back}", day, GROC, [(GROC, -100.0), (BUSINESS, -20.0)]))
    for back in (3, 2, 1):
        day = _month_start(back) + timedelta(days=14)
        db.add(_split(f"t_1707_a{back}", day, GROC, [(GROC, -90.0), (BUSINESS, -60.0)]))
        db.add(_split(f"t_1707_b{back}", day, BUSINESS, [(BUSINESS, -30.0), (GROC, -70.0)]))
    await db.commit()


async def test_every_category_reader_counts_what_the_board_counts(db_session: AsyncSession) -> None:
    from app.api.v1.endpoints.dashboard import _category_breakdown
    from app.services import assistant, exact_figures
    from app.services.budget_envelopes import month_key_for_date
    from app.services.insights import _category_trend
    from app.services.report_planner import _dataset_for_widget, _gross_by_category
    from app.services.report_scope import scope_for_datasource

    await _seed(db_session)
    month_from = _month_start(1)
    month_to = today_local().replace(day=1) - timedelta(days=1)

    board = await _spent(db_session, month_key_for_date(month_from), [GROC, BUSINESS])
    gross = await _gross_by_category(
        db_session, month_from, month_to,
        scoped=await scope_for_datasource(db_session, "profit_loss"),
    )
    top = await _dataset_for_widget(
        db=db_session, datasource_key="top_categories_by_spend", from_date=month_from,
        to_date=month_to, dimensions=["category"], metrics=["expense"], merged_filters={},
    )
    breakdown, _usage = await _category_breakdown(
        from_date=month_from, to_date=month_to, db=db_session
    )
    trend = await _category_trend(
        db_session, today=today_local(), conversion=await exact_figures.conversion(db_session),
        filters=await assistant._cashflow_filters(db_session), first_whole=_month_start(6),
    )

    names = {GROC: GROC_NAME, BUSINESS: BUSINESS_NAME}
    readers: dict[str, dict[str, float]] = {
        "the board": {names[cid]: spent for cid, spent in board.items() if abs(spent) > MONEY_EPSILON},
        "report _gross_by_category": {
            name: float(expense.amount) for name, (_income, expense) in gross.items() if expense
        },
        "report _split_part_records (top categories)": {
            str(row["category"]): float(row["expense"]) for row in top
        },
        "dashboard _category_breakdown": {
            **{
                item.category_name: float(item.total.amount)
                for item in breakdown.items
                if item.total is not None and item.total.amount > 0
            },
            **(
                {"Uncategorized": float(breakdown.uncategorized_total.amount)}
                if breakdown.uncategorized_total is not None
                and breakdown.uncategorized_total.amount > 0
                else {}
            ),
        },
        # The insight's own reading of the recent months: 160 a month against 100 before.
        "insights _category_trend": {
            str(item.category_name): float(item.evidence["recent_monthly"]) for item in trend
        },
    }
    wrong = {
        reader: figures
        for reader, figures in readers.items()
        if figures.keys() != {GROC_NAME} or abs(figures[GROC_NAME] - 160.0) > MONEY_EPSILON
    }
    assert wrong == {}
