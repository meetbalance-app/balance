"""The copilot's biggest change sets this month against last month only when the ledger reached it
(#2147, item 3).

`biggest_change` compared this month with the whole month before, with no floor: on a ledger that
began on the 10th of this month every category's "change" was a delta against last month's measured
nothing, and the answer ranked this month's spending as the change. `compare_spending` (#1538) and
the compare tool (#2108) withhold that side from the cashflow's first whole month on
(`observed_months.first_whole_month`); this answer now does too. The clock stands at noon on 12
October 2026; the first case was red on the code before the change.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantAnswer, AssistantQuery
from app.services import assistant

pytestmark = pytest.mark.asyncio

NOW = "2026-10-12 12:00:00"
ACCOUNT = "acc_2147_change"


async def _ledger(db: AsyncSession, *rows: tuple[str, date, float]) -> None:
    db.add(Account(id=ACCOUNT, iban="NL91ABNA0000021472", name="Payment 2147c", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all([
        Transaction(id=txn_id, account_id=ACCOUNT, booking_date=day, value_date=day, amount=amount,
                    currency="EUR", category_id="cat_groceries", counterparty_name="Shop 2147c",
                    is_internal_transfer=False)
        for txn_id, day, amount in rows
    ])
    await db.commit()


async def _biggest_change(db: AsyncSession) -> AssistantAnswer:
    return await assistant.execute_query(
        db,
        AssistantQuery(intent="biggest_change", period_label="this_month",
                       date_from=date(2026, 10, 1), date_to=date(2026, 10, 12)),
        source="test",
    )


@time_machine.travel(NOW, tick=False)
async def test_a_ledger_that_began_this_month_has_no_change_to_name(db_session: AsyncSession) -> None:
    await _ledger(db_session, ("t2147_c1", date(2026, 10, 10), -40.0))

    answer = await _biggest_change(db_session)

    assert answer.understood is True
    assert answer.value is None
    assert answer.rows == []


@time_machine.travel(NOW, tick=False)
async def test_a_ledger_that_reached_last_month_names_the_change(db_session: AsyncSession) -> None:
    await _ledger(db_session, ("t2147_c2", date(2026, 9, 1), -30.0), ("t2147_c3", date(2026, 10, 10), -40.0))

    answer = await _biggest_change(db_session)

    assert answer.value == Money(Decimal(10), "EUR")
    assert [(row.label, row.amount) for row in answer.rows] == [("Boodschappen", Money(Decimal(10), "EUR"))]
