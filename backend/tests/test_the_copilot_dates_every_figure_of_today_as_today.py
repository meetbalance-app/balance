"""Every answer that is today's figure whatever was asked is dated so (#2168, item 2).

#2147 dated seven such answers as today or the running month, and the compare tool refuses two
periods whose answers come back dated the same. Eight more answers ignore the period they are asked
for as well, the monthly burn, the goals, the recurring costs and counts, the biggest subscription and
the account list, but carried the asked period, so "my recurring costs this month against last
month" set the same figure against itself under two labels and the compare tool reported a change of
0. They are now in `assistant._TODAYS_FIGURES`. The clock stands at noon on 12 October 2026; each case
was red on the code before the change.
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import assistant
from tests.test_the_copilot_compares_no_figure_that_is_only_todays import _compare

pytestmark = pytest.mark.asyncio

NOW = "2026-10-12 12:00:00"
TODAY = date(2026, 10, 12)


async def _ledger(db: AsyncSession) -> None:
    """A payment account whose ledger reaches last month's 1st, and a savings account with a goal."""
    db.add_all([
        Account(id="acc_2168_today", iban="NL91ABNA0000021682", name="Payment 2168", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_2168_goal", iban="NL91ABNA0000021683", name="Savings 2168", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="savings", savings_goal=5000.0),
    ])
    await db.flush()
    db.add_all([
        Transaction(id=txn_id, account_id="acc_2168_today", booking_date=day, value_date=day, amount=-40.0,
                    currency="EUR", category_id="cat_groceries", counterparty_name="Shop 2168",
                    is_internal_transfer=False)
        for txn_id, day in (("t2168_a", date(2026, 9, 1)), ("t2168_b", date(2026, 10, 10)))
    ])
    await db.commit()


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize(("intent", "label", "start"), [
    ("average_spend", "this_month", date(2026, 10, 1)),
    ("goal_progress", "today", TODAY),
    ("time_to_goal", "today", TODAY),
    ("recurring_cost", "this_month", date(2026, 10, 1)),
    ("recurring_count", "this_month", date(2026, 10, 1)),
    ("recurring_expense_count", "this_month", date(2026, 10, 1)),
    ("biggest_subscription", "this_month", date(2026, 10, 1)),
    ("account_list", "today", TODAY),
])
async def test_todays_figure_is_dated_today_whatever_was_asked(
    db_session: AsyncSession, intent: str, label: str, start: date
) -> None:
    await _ledger(db_session)

    answer = await assistant.execute_query(
        db_session,
        AssistantQuery(intent=intent, period_label="last_month",
                       date_from=date(2026, 9, 1), date_to=date(2026, 9, 30)),
        source="test",
    )

    assert answer.understood is True
    assert (answer.period_label, answer.date_from, answer.date_to) == (label, start, TODAY)


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize("intent", ["recurring_cost", "average_spend", "recurring_count", "account_list"])
async def test_two_periods_of_todays_figure_are_refused(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, intent: str
) -> None:
    await _ledger(db_session)

    cmp = await _compare(db_session, monkeypatch, {
        "intent": intent, "period_a": "this_month", "period_b": "last_month",
    })

    assert "refused" in cmp
    assert "delta" not in cmp and "pct" not in cmp
