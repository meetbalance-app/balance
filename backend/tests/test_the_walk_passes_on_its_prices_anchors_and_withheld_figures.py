"""What `derived_months_for_categories` hands the walk, and what the standing-budget reader does with a
withheld balance past the walk's horizon (#3036).

The weekly mutation run left four of its edges alive. Each test here holds one:

* a spend in a coin is converted at the coin's price the caller passed, not withheld;
* a category with no row reads every month on its own, so a refund in an earlier month it is asked
  about does not carry into a later one (the anchors reach the walk);
* past `PLAN_AHEAD_MONTHS` the standing-budget reader adds the plan to the walk's balance, and a
  balance the walk withholds stays withheld there instead of failing the read.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_rollover
from app.services.exact_figures import Conversion

pytestmark = pytest.mark.asyncio

_JAN, _MAR = "2026-01", "2026-03"
_TODAY = "2026-03-20 12:00:00"
_SHOP = "cat_groceries"
_REFUND = "cat_3036_no_row"
_ACCOUNT = "acc_3036"


def _txn(
    txn_id: str, day: date, amount: float, category_id: str, currency: str = "EUR"
) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id=_ACCOUNT,
        booking_date=day,
        value_date=day,
        amount=amount,
        currency=currency,
        category_id=category_id,
    )


async def _seed(db: AsyncSession, *bookings: Transaction) -> Category:
    """Groceries alone budgeted, at 300 a month, with no envelope row; one account; the bookings."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    groceries = await db.get(Category, _SHOP)
    assert groceries is not None
    groceries.monthly_budget = 300.0
    groceries.target_amount = None
    groceries.is_archived = False
    groceries.is_hidden_from_budgets = False
    groceries.parent_id = None
    db.add(
        Account(
            id=_ACCOUNT,
            iban="NL91ABNA0417164300",
            name="Walk inputs test account",
            balance=2000.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    await db.flush()
    db.add_all(bookings)
    await db.commit()
    return groceries


async def test_a_spend_in_a_coin_is_converted_at_the_price_passed_in(
    db_session: AsyncSession,
) -> None:
    """Half a coin at 100 EUR is 50 spent and 250 left of the plan's 300, not a withheld month."""
    groceries = await _seed(db_session, _txn("txn_3036_coin", date(2026, 3, 4), -0.5, _SHOP, "BTC"))
    conversion = Conversion("EUR", {"EUR": Decimal(1)}, {"BTC": Decimal(100)})
    with time_machine.travel(_TODAY, tick=False):
        march = (
            await budget_rollover.derived_months_for_categories(
                db_session, [groceries], month_keys=[_MAR], conversion=conversion
            )
        )[_MAR][_SHOP]
    assert march.spent_amount is not None and march.spent_amount.amount == Decimal("50")
    assert march.available is not None and march.available.amount == Decimal("250")


async def test_a_category_without_a_row_reads_each_month_asked_on_its_own(
    db_session: AsyncSession,
) -> None:
    """A refund of 40 in January, on a category that never had a row or a plan: January holds 40,
    and March, read in the same walk, opens at 0, as March read alone does -- it is anchored at
    March, so nothing of January reaches it."""
    db_session.add(Category(id=_REFUND, name="Refund without a row", monthly_budget=0.0))
    await db_session.flush()
    await _seed(db_session, _txn("txn_3036_refund", date(2026, 1, 9), 40.0, _REFUND))
    refunds = await db_session.get(Category, _REFUND)
    assert refunds is not None
    conversion = Conversion("EUR", {"EUR": Decimal(1)}, {})
    with time_machine.travel(_TODAY, tick=False):
        both = await budget_rollover.derived_months_for_categories(
            db_session, [refunds], month_keys=[_JAN, _MAR], conversion=conversion
        )
        alone = await budget_rollover.derived_months_for_categories(
            db_session, [refunds], month_keys=[_MAR], conversion=conversion
        )
    january, march = both[_JAN][_REFUND], both[_MAR][_REFUND]
    assert january.available is not None and january.available.amount == Decimal("40")
    assert march.opening_balance is not None and march.opening_balance.amount == 0
    assert march.available is not None and march.available.amount == 0
    assert alone[_MAR][_REFUND] == march


async def test_a_withheld_balance_stays_withheld_past_the_walks_horizon(
    db_session: AsyncSession,
) -> None:
    """A coin with no price in March withholds the balance from March on. Past `PLAN_AHEAD_MONTHS`
    the standing-budget reader still draws the plan's 300 assigned, and keeps the balance withheld
    rather than adding the plan to a figure nobody can count."""
    await _seed(db_session, _txn("txn_3036_unpriced", date(2026, 3, 4), -0.5, _SHOP, "BTC"))
    conversion = Conversion("EUR", {"EUR": Decimal(1)}, {})
    far = budget_rollover.shift_month_key(_MAR, budget_rollover.PLAN_AHEAD_MONTHS + 1)
    with time_machine.travel(_TODAY, tick=False):
        walked = await budget_rollover.derived_board(
            db_session, month_key=far, conversion=conversion
        )
        standing = await budget_rollover.board_with_standing_budgets(
            db_session, month_key=far, conversion=conversion
        )
    assert walked[_SHOP].available is None
    assert not walked[_SHOP].from_plan
    read = standing[_SHOP]
    assert read.budgeted_amount is not None and read.budgeted_amount.amount == Decimal("300")
    assert read.available is None
