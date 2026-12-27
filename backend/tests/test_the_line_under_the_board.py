"""The line under the board: what a month spent in categories no envelope reaches (#1079, F29).

The designer's answer of 20 September 2026 puts one line under the board, a count of the
categories that spent without an envelope and what they spent together, with a route to them. The
board sends both; these cases pin what counts, each one a quicker build gets wrong. A subcategory
of a budgeted category is inside that envelope. The parent above a budgeted child is not. A refund
nets as it does on Spent. A booking with no category, the uncategorized category and the
internal-transfer category are no categories to budget. A category put aside on the board still
spends. A currency with no rate withholds the sum rather than counting as zero.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"
_FOOD = "cat_line_groceries"
_BAKERY = "cat_line_bakery"
_HOBBY = "cat_line_hobby"
_GIFTS = "cat_line_gifts"
_RETURNS = "cat_line_returns"
_HOME = "cat_line_home"
_GARDEN = "cat_line_garden"


def _envelope(category_id: str, budgeted: float) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_{category_id}_{_MONTH}", month_key=_MONTH, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0,
        rollover_in=0.0, rollover_out=0.0, closing_balance=0.0, status="open",
    )


async def _seed(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_line", iban="NL91SPNLINE00001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    # The seed's own budgets off, so the board and the line are this file's alone.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add_all([
        Category(id=_FOOD, name="Groceries", monthly_budget=300.0),
        Category(id=_BAKERY, name="Bakery", parent_id=_FOOD, monthly_budget=0.0),
        Category(id=_HOBBY, name="Hobby", monthly_budget=0.0),
        Category(id=_GIFTS, name="Gifts", monthly_budget=0.0),
        Category(id=_RETURNS, name="Returns", monthly_budget=0.0),
    ])
    await db.flush()
    db.add(_envelope(_FOOD, 300.0))
    await db.commit()


def _txn(tid: str, amount: float, category: str | None, *, currency: str = "EUR") -> Transaction:
    day = date(2026, 6, 10)
    return Transaction(
        id=tid, account_id="acc_line", booking_date=day, value_date=day,
        amount=amount, currency=currency, category_id=category,
        counterparty_name="Shop", is_internal_transfer=False,
    )


async def _board(client: AsyncClient) -> dict:
    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_line_counts_what_reached_no_envelope_and_what_it_spent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Groceries and its Bakery are one envelope; Hobby and Gifts are outside, Hobby net of its refund."""
    await _seed(db_session)
    db_session.add_all([
        _txn("t_food", -100.0, _FOOD),
        _txn("t_bakery", -20.0, _BAKERY),
        _txn("t_hobby", -45.0, _HOBBY),
        _txn("t_hobby_back", 5.0, _HOBBY),
        _txn("t_gifts", -30.0, _GIFTS),
    ])
    await db_session.commit()

    board = await _board(client)

    assert sorted(board["outside_category_ids"]) == [_GIFTS, _HOBBY]
    assert board["outside_spent"] == pytest.approx(70.0)
    # The branch stays in its envelope: Bakery's 20 is on the Groceries row and not on the line.
    food = next(item for item in board["items"] if item["category_id"] == _FOOD)
    assert food["spent_amount"] == pytest.approx(120.0)


async def test_the_parent_above_a_budgeted_child_is_outside_the_childs_envelope(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Garden carries the budget; what is booked on Home itself reaches no envelope."""
    await _seed(db_session)
    db_session.add_all([
        Category(id=_HOME, name="Home", monthly_budget=0.0),
        Category(id=_GARDEN, name="Garden", parent_id=_HOME, monthly_budget=100.0),
    ])
    await db_session.flush()
    db_session.add_all([
        _envelope(_GARDEN, 100.0),
        _txn("t_home", -25.0, _HOME),
        _txn("t_garden", -30.0, _GARDEN),
    ])
    await db_session.commit()

    board = await _board(client)

    assert board["outside_category_ids"] == [_HOME]
    assert board["outside_spent"] == pytest.approx(25.0)


async def test_a_category_put_aside_on_the_board_counts_outside(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Hiding stops the envelope, not the spending: what the category spends still leaves."""
    await _seed(db_session)
    hobby = await db_session.get(Category, _HOBBY)
    assert hobby is not None
    hobby.monthly_budget = 50.0
    hobby.is_hidden_from_budgets = True
    db_session.add(_txn("t_hobby", -45.0, _HOBBY))
    await db_session.commit()

    board = await _board(client)

    assert board["outside_category_ids"] == [_HOBBY]
    assert board["outside_spent"] == pytest.approx(45.0)


async def test_what_is_no_category_to_budget_is_not_on_the_line(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """No category, the uncategorized one, internal transfers, and a category a refund brought back."""
    await _seed(db_session)
    db_session.add_all([
        _txn("t_nowhere", -60.0, None),
        _txn("t_uncategorized", -15.0, "cat_uncategorized"),
        _txn("t_internal", -200.0, "cat_internal"),
        _txn("t_returns_out", -10.0, _RETURNS),
        _txn("t_returns_back", 25.0, _RETURNS),
    ])
    await db_session.commit()

    board = await _board(client)

    assert board["outside_category_ids"] == []
    assert board["outside_spent"] == pytest.approx(0.0)


async def test_a_currency_without_a_rate_keeps_the_category_and_withholds_the_sum(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    db_session.add_all([
        _txn("t_gifts", -30.0, _GIFTS),
        _txn("t_hobby_xts", -40.0, _HOBBY, currency="XTS"),  # a code no rate is ever kept for
    ])
    await db_session.commit()

    board = await _board(client)

    assert sorted(board["outside_category_ids"]) == [_GIFTS, _HOBBY]
    assert board["outside_spent"] is None
