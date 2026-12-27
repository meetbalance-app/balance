"""The copilot's monthly chart draws no month before the ledger's first row (#2147, item 5).

For a flow (spending, income, the net, a shop, a category) every month in the range was filled with
zero when nothing was booked in it, the months before the first transaction too, so "the last 30
months" on a one-year ledger drew a row of measured zeros nobody measured. The net-worth branch has
started at the first day its history knows since #1559; the flows now start at the month of the
ledger's first booking. A month after it with nothing booked is still a zero. The clock stands at
noon on 5 October 2026; each case was red on the code before the change.
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import to_minor
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import assistant, exact_figures

pytestmark = pytest.mark.asyncio

NOW = "2026-10-05 12:00:00"
ACCOUNT = "acc_2147_chart"


async def _ledger(db: AsyncSession) -> None:
    """A ledger whose first row is 15 October 2025, and nothing booked in December 2025."""
    db.add(Account(id=ACCOUNT, iban="NL91ABNA0000021474", name="Payment 2147s", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all([
        Transaction(id=txn_id, account_id=ACCOUNT, booking_date=day, value_date=day, amount=amount,
                    currency="EUR", category_id=category_id, counterparty_name="Shop 2147s",
                    is_internal_transfer=False)
        for txn_id, day, amount, category_id in (
            ("t2147_s1", date(2025, 10, 15), -40.0, "cat_groceries"),
            ("t2147_s2", date(2025, 11, 3), -25.0, "cat_groceries"),
            ("t2147_s3", date(2026, 1, 8), 1500.0, "cat_income_other"),
            ("t2147_s4", date(2026, 9, 9), -30.0, "cat_groceries"),
        )
    ])
    await db.commit()


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize(("intent", "entity"), [
    ("expense_total", None),
    ("cashflow", None),
    ("income_total", None),
    ("spend_at_merchant", "Shop 2147s"),
    ("spend_by_category", "Boodschappen"),
])
async def test_no_month_before_the_first_row_is_drawn(
    db_session: AsyncSession, intent: str, entity: str | None
) -> None:
    await _ledger(db_session)

    points = await assistant.build_monthly_series(
        db_session, intent=intent, entity=entity, date_from=date(2024, 1, 1), date_to=date(2026, 10, 5),
        filters=await assistant._cashflow_filters(db_session),
        conversion=await exact_figures.conversion(db_session),
    )

    labels = [label for label, _value in points]
    assert labels[0] == "2025-10"
    assert labels[-1] == "2026-10"
    assert len(labels) == 13


@time_machine.travel(NOW, tick=False)
async def test_a_month_after_the_first_row_with_nothing_booked_is_zero(db_session: AsyncSession) -> None:
    await _ledger(db_session)

    points = dict(await assistant.build_monthly_series(
        db_session, intent="expense_total", entity=None, date_from=date(2024, 1, 1), date_to=date(2026, 10, 5),
        filters=await assistant._cashflow_filters(db_session),
        conversion=await exact_figures.conversion(db_session),
    ))

    assert points["2025-12"] is not None and to_minor(points["2025-12"]) == 0
    assert points["2025-11"] is not None and to_minor(points["2025-11"]) == 2500


@time_machine.travel(NOW, tick=False)
async def test_a_range_wholly_before_the_ledger_draws_nothing(db_session: AsyncSession) -> None:
    await _ledger(db_session)

    points = await assistant.build_monthly_series(
        db_session, intent="expense_total", entity=None, date_from=date(2024, 1, 1), date_to=date(2024, 12, 31),
        filters=await assistant._cashflow_filters(db_session),
        conversion=await exact_figures.conversion(db_session),
    )

    assert points == []
