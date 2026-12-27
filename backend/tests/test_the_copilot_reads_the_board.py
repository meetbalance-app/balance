"""The copilot's budget answers are the envelope board's figures (#1334).

Measured before the change: Groceries budgeted 400, 300 spent in a subcategory. The board said 100
available; the copilot said 400 left and 0 % used, because it took `monthly_budget` minus the gross
outflows filed on exactly that category — synced accounts only, no subcategory, no refund, no split,
nothing the month carried in. Now `budget_status`, `remaining_budget` and `save_tips` read
`budget_rollover.derived_board`, and `upcoming_bills` prices a bill with the rule the dashboard uses.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import assistant
from app.services.budget_envelopes import month_key_for_date
from app.services.recurring_expenses import RecurringExpenseGroup, projected_bill

pytestmark = pytest.mark.asyncio



def _number(figure):
    """A figure (`Money`, a plain number, or None where withheld) as a number (#1849)."""
    return float(figure.amount) if isinstance(figure, Money) else figure

async def _seed(db: AsyncSession) -> None:
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(Account(id="acc_board", iban="NL91BOAR0000013341", name="Payment", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    db.add(Category(id="cat_groc_1334", name="Groceries 1334", monthly_budget=400.0))
    await db.flush()
    db.add(Category(id="cat_groc_1334_child", name="Market 1334", parent_id="cat_groc_1334", monthly_budget=0.0))
    await db.flush()
    today = today_local()
    db.add(Transaction(id="t1334", account_id="acc_board", amount=-300.0, currency="EUR",
                       booking_date=date(today.year, today.month, 1), description="market",
                       category_id="cat_groc_1334_child"))
    await db.flush()


def _query(intent: str, **kw) -> AssistantQuery:
    today = today_local()
    return AssistantQuery(intent=intent, date_from=today.replace(day=1), date_to=today, **kw)


async def test_the_board_itself_says_100_available(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)
    board = (
        await client.get("/api/v1/budgets/envelopes", params={"month_key": month_key_for_date(today_local())})
    ).json()
    row = next(r for r in board["items"] if r["category_id"] == "cat_groc_1334")
    assert row["available_amount"] == pytest.approx(100.0)


async def test_remaining_budget_for_the_category_is_the_board_available(db_session: AsyncSession) -> None:
    await _seed(db_session)
    answer = await assistant.execute_query(db_session, _query("remaining_budget", entity="Groceries 1334"), source="test")
    assert _number(answer.value) == pytest.approx(100.0)


async def test_remaining_budget_in_total_is_the_boards_sum(db_session: AsyncSession) -> None:
    await _seed(db_session)
    answer = await assistant.execute_query(db_session, _query("remaining_budget"), source="test")
    assert _number(answer.value) == pytest.approx(100.0)
    assert [row.label for row in answer.rows] == ["Groceries 1334"]


async def test_budget_status_counts_the_subcategory(db_session: AsyncSession) -> None:
    await _seed(db_session)
    answer = await assistant.execute_query(db_session, _query("budget_status"), source="test")
    assert _number(answer.value) == pytest.approx(75.0)
    assert answer.rows[0].amount == pytest.approx(75.0)


async def test_save_tips_name_an_envelope_in_the_red_by_the_boards_figure(db_session: AsyncSession) -> None:
    await _seed(db_session)
    today = today_local()
    db_session.add(Transaction(id="t1334b", account_id="acc_board", amount=-250.0, currency="EUR",
                               booking_date=date(today.year, today.month, 1), description="market again",
                               category_id="cat_groc_1334_child"))
    await db_session.flush()
    answer = await assistant.execute_query(db_session, _query("save_tips"), source="test")
    over = [row for row in answer.rows if row.label == "Groceries 1334"]
    assert over and _number(over[0].amount) == pytest.approx(150.0)


def _group(average: float | None, last: float | None = None) -> RecurringExpenseGroup:
    from tests.recurring_stub import figures

    group = RecurringExpenseGroup.__new__(RecurringExpenseGroup)
    group.figures = figures(average, last)
    return group


def test_a_bill_is_priced_by_one_rule() -> None:
    def euros(text: str) -> Money:
        return Money(Decimal(text), "EUR")

    assert projected_bill(_group(40.0, 40.0), has_profile=False) == euros("40")
    assert projected_bill(_group(40.0, 45.0), has_profile=False) == euros("45")
    assert projected_bill(_group(40.0, 35.0), has_profile=True) == euros("35")
    assert projected_bill(_group(None), has_profile=False) is None
