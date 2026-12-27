"""The bill that withholds the copilot's upcoming-bills total is on the list it shows (#2147, item 6).

The answer ranks the bills by amount and shows five; an amount nobody could convert ranks last. With
five priced bills and one without a rate the total was withheld while the bill that withheld it was
cut off, so the reader could not see which bill it was. The withheld bill now always keeps its row.
The clock stands at noon on 10 June 2026; the first case was red on the code before the change.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.assistant import AssistantAnswer, AssistantQuery
from app.services import assistant, recurring_expenses
from app.services.recurring_expenses import RecurringExpenseGroup
from tests.recurring_stub import figures

pytestmark = pytest.mark.asyncio

NOW = "2026-06-10 12:00:00"
TODAY = date(2026, 6, 10)


def _bill(label: str, amount: float | None) -> RecurringExpenseGroup:
    """A monthly bill due on the 20th; ``amount`` None is one held in a currency without a rate."""
    due = date(2026, 6, 20)
    return RecurringExpenseGroup(
        key_kind="name", key_value=label.lower(), label=label, counterparty_iban=None,
        category_id=None, category_name=None, cadence="monthly", occurrences=6,
        first_date=due - timedelta(days=180), last_date=date(2026, 5, 20), next_expected_date=due,
        is_active=True, amount_trend=None, confidence=0.9, is_subscription=False, is_fixed_cost=True,
        unconvertible_currency=None if amount is not None else "GBP", figures=figures(amount),
    )


async def _upcoming_bills(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, bills: list[RecurringExpenseGroup]
) -> AssistantAnswer:
    async def detected(*_args: object, **_kwargs: object) -> list[RecurringExpenseGroup]:
        return bills

    monkeypatch.setattr(recurring_expenses, "detect_recurring_expenses", detected)
    return await assistant.execute_query(
        db,
        AssistantQuery(intent="upcoming_bills", period_label="this_month",
                       date_from=date(2026, 6, 1), date_to=TODAY),
        source="test",
    )


@time_machine.travel(NOW, tick=False)
async def test_the_withheld_bill_is_shown_beside_the_five_largest(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    priced = [_bill(f"Bill {n}", 100.0 + n) for n in range(5)]

    answer = await _upcoming_bills(db_session, monkeypatch, [*priced, _bill("Streaming UK", None)])

    assert answer.value is None
    shown = {row.label: row.amount for row in answer.rows}
    assert "Streaming UK" in shown and shown["Streaming UK"] is None
    assert {f"Bill {n}" for n in range(5)} <= set(shown)


@time_machine.travel(NOW, tick=False)
async def test_with_every_bill_priced_the_list_stays_five(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = await _upcoming_bills(db_session, monkeypatch, [_bill(f"Bill {n}", 100.0 + n) for n in range(6)])

    assert [row.label for row in answer.rows] == [f"Bill {n}" for n in (5, 4, 3, 2, 1)]
