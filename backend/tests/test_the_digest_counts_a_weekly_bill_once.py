"""The weekly digest counts a bill once, however often it falls due in the next two weeks (#2147,
item 7).

The digest counted one entry per day a bill is due, so a weekly cleaner due twice in the horizon
was "2 bills", while the copilot's upcoming-bills answer groups it as one row (#2116). It now counts
the bills by their key, as that answer does; the total still holds every payment. The clock stands at
noon on 10 June 2026; the first case was red on the code before the change.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import copilot_digest, recurring_expenses
from app.services.recurring_expenses import RecurringExpenseGroup
from tests.recurring_stub import figures

pytestmark = pytest.mark.asyncio

NOW = "2026-06-10 12:00:00"
TODAY = date(2026, 6, 10)


def _bill(label: str, *, cadence: str, last: date, due: date) -> RecurringExpenseGroup:
    return RecurringExpenseGroup(
        key_kind="name", key_value=label.lower(), label=label, counterparty_iban=None,
        category_id=None, category_name=None, cadence=cadence, occurrences=8,
        first_date=last - timedelta(days=60), last_date=last, next_expected_date=due,
        is_active=True, amount_trend=None, confidence=0.9, is_subscription=False, is_fixed_cost=True,
        unconvertible_currency=None, figures=figures(30.0),
    )


async def _digest(db: AsyncSession, monkeypatch: pytest.MonkeyPatch, bills: list[RecurringExpenseGroup]) -> dict:
    async def detected(*_args: object, **_kwargs: object) -> list[RecurringExpenseGroup]:
        return bills

    monkeypatch.setattr(recurring_expenses, "detect_recurring_expenses", detected)
    result = await copilot_digest.build_digest(db, period="week")
    return {"facts": result.facts, "body": result.body}


@time_machine.travel(NOW, tick=False)
async def test_a_weekly_bill_due_twice_is_one_bill(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    cleaner = _bill("Cleaner", cadence="weekly", last=TODAY - timedelta(days=4), due=TODAY + timedelta(days=3))
    assert len(recurring_expenses.bills_due(cleaner, today=TODAY, until=TODAY + timedelta(days=14))) == 2

    digest = await _digest(db_session, monkeypatch, [cleaner])

    assert digest["facts"]["upcoming_bills_count"] == 1
    assert digest["facts"]["upcoming_bills_total"] == 60.0
    assert "1 bill (" in digest["body"]


@time_machine.travel(NOW, tick=False)
async def test_two_bills_are_two(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    digest = await _digest(db_session, monkeypatch, [
        _bill("Cleaner", cadence="weekly", last=TODAY - timedelta(days=4), due=TODAY + timedelta(days=3)),
        _bill("Water", cadence="monthly", last=date(2026, 5, 15), due=date(2026, 6, 15)),
    ])

    assert digest["facts"]["upcoming_bills_count"] == 2
    assert digest["facts"]["upcoming_bills_total"] == 90.0
    assert "2 bills (" in digest["body"]
