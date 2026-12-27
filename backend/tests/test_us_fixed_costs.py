"""A car payment, a student loan and the property tax are fixed costs; card interest and fees are not (#1879).

The owner's decision of 1 October 2026 (V10 of the night run): in an American installation the car
payment, the student loan and the property tax are fixed costs, and card interest and fees are
not, because they swing. Two places carry "fixed cost": the category flag the screens read
(`CategoryRead.is_fixed_cost`, from `core.constants.FIXED_COST_CATEGORY_IDS`) and the recurring
group's own `is_fixed_cost` (`recurring_expenses`), which decides the Fixed costs tab, the salary
cycle's bar and the copilot's fixed-cost figures. The first was red: none of the three was on the
list. The second already held, decided by amount and rhythm, and is pinned here. Safe to spend and
the forecast subtract every recurring bill still due either way; what this decides is under which
heading a bill stands. A Dutch installation has none of these categories, so nothing there moves.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import categories as categories_endpoint
from app.core.constants import FIXED_COST_CATEGORY_IDS
from app.data.shipped_categories import SHIPPED_IDS
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.recurring_expenses import detect_recurring_expenses
from app.services.regional_categories import ensure_regional_categories
from tests.test_engine import _account

REFERENCE = date(2026, 9, 20)
FIXED = ("cat_car_payment", "cat_student_loan", "cat_property_tax")


async def _us_tree(db: AsyncSession) -> None:
    """An American installation: its own categories, and dollars as its base (#1851)."""
    db.add(AppSetting(key="BASE_CURRENCY", value="USD"))
    if await db.get(Category, "cat_wonen") is None:
        db.add(Category(id="cat_wonen", name="Housing", monthly_budget=0.0, is_system=True))
        await db.flush()
    await ensure_regional_categories(db, country="US")
    await db.flush()


def _bill(i: int, name: str, amount: float, day: date, category: str) -> Transaction:
    return Transaction(
        id=f"us_{category}_{i}", account_id="us1", booking_date=day, amount=amount, currency="USD",
        counterparty_name=name, description="Payment", category_id=category, is_manual_override=True,
        is_locked_by_user=True, is_internal_transfer=False,
    )


async def test_the_three_are_fixed_cost_categories_and_card_fees_are_not(db_session: AsyncSession) -> None:
    await _us_tree(db_session)
    for cid in (*FIXED, "cat_card_fees"):
        category = await db_session.get(Category, cid)
        assert category is not None, cid
        [read] = await categories_endpoint._reads(db_session, [category])
        assert read.is_fixed_cost is (cid in FIXED), cid


async def test_their_recurring_payments_stand_under_fixed_costs_and_the_fees_do_not(db_session: AsyncSession) -> None:
    await _us_tree(db_session)
    account = _account("us1", "US00TEST0000000001")
    account.currency = "USD"
    db_session.add(account)
    await db_session.flush()
    months = [date(2026, m, 15) for m in range(3, 10)]
    fees = [-18.3, -22.1, -19.9, -25.4, -17.8, -21.0, -23.6]
    for i, day in enumerate(months):
        db_session.add(_bill(i, "Toyota Financial Services", -385.0, day, "cat_car_payment"))
        db_session.add(_bill(i, "Nelnet", -250.0, day, "cat_student_loan"))
        db_session.add(_bill(i, "Chase Card Services", fees[i], day.replace(day=3), "cat_card_fees"))
    for i, day in enumerate([date(2025, 12, 1), date(2026, 3, 1), date(2026, 6, 1), date(2026, 9, 1)]):
        db_session.add(_bill(i, "Travis County Tax Office", -1240.0, day, "cat_property_tax"))
    await db_session.flush()

    groups = {g.category_id: g for g in await detect_recurring_expenses(db_session, reference=REFERENCE)}

    for cid in FIXED:
        assert cid in groups, f"{cid} is not detected as recurring"
        assert groups[cid].is_fixed_cost and not groups[cid].is_subscription, cid
    if "cat_card_fees" in groups:
        assert not groups["cat_card_fees"].is_fixed_cost


def test_a_dutch_installation_carries_none_of_them() -> None:
    assert not set(FIXED) & SHIPPED_IDS
    assert "cat_card_fees" not in FIXED_COST_CATEGORY_IDS
