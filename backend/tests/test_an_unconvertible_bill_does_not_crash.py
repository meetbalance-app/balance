"""A recurring bill whose amount could not be converted is withheld, never a crash (#1349).

`detect_recurring_expenses` reports such a group with `average_amount = None`. The copilot digest and
the copilot's safe-to-spend answer called `float(g.average_amount)` on it and raised, so one bill in a
currency without a rate took the whole digest — and the answer — down.
"""
from __future__ import annotations

import math
from datetime import timedelta

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.schemas.assistant import AssistantQuery
from app.services import assistant, copilot_digest, recurring_expenses
from app.services.recurring_expenses import RecurringExpenseGroup

pytestmark = pytest.mark.asyncio


def _unconvertible_bill() -> RecurringExpenseGroup:
    today = today_local()
    return RecurringExpenseGroup(
        key_kind="name", key_value="streaming", label="Streaming", counterparty_iban=None,
        category_id=None, category_name=None, cadence="monthly", occurrences=4,
        first_date=today - timedelta(days=120),
        last_date=today - timedelta(days=27), next_expected_date=today + timedelta(days=3), is_active=True,
        amount_trend=None, confidence=0.9, is_subscription=True, is_fixed_cost=False,
        unconvertible_currency="XYZ",
    )


@pytest.fixture
def _one_unconvertible_bill(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(*_args: object, **_kwargs: object) -> list[RecurringExpenseGroup]:
        return [_unconvertible_bill()]

    monkeypatch.setattr(recurring_expenses, "detect_recurring_expenses", fake)


@pytest.mark.usefixtures("_one_unconvertible_bill")
async def test_the_digest_counts_the_bill_and_withholds_the_total(db_session: AsyncSession) -> None:
    result = await copilot_digest.build_digest(db_session, period="week")
    assert result.facts["upcoming_bills_count"] == 1
    assert result.facts["upcoming_bills_total"] is None


# THE CLOCK STANDS MID-MONTH. The bill falls due three days from today, and safe to spend counts the
# bills of THIS month: from the 28th on it fell into the next one, the month had no unconvertible
# bill, and the answer was a confident 0.0 (measured 28 September 2026, CI of #1691).
@time_machine.travel("2026-09-15 12:00:00", tick=False)
@pytest.mark.usefixtures("_one_unconvertible_bill")
async def test_safe_to_spend_is_withheld_not_raised(db_session: AsyncSession) -> None:
    today = today_local()
    answer = await assistant.execute_query(
        db_session, AssistantQuery(intent="safe_to_spend", date_from=today.replace(day=1), date_to=today), source="test"
    )
    assert answer.value is None or math.isnan(answer.value)
