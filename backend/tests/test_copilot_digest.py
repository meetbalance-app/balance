"""The digest compares with a window the ledger reaches, or with nothing (#1983).

"Spending is up X% versus the previous month" was set against the window before, whatever the
ledger held there. A ledger begun on 23 September sent, on 1 November, October against eight days of
September: a rise that measured the start of the ledger, not the spending. The KPI band has withheld
that side since #1538 ("a window the ledger does not reach is not one of zero"); the digest now does
too, for its percentage and for its movers, in a month and in a week.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import local_tz
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import copilot_digest

pytestmark = pytest.mark.asyncio

# When the scheduler sends the monthly report: the 1st at 08:30 (`monthly_report` in `main.py`).
_THE_FIRST = datetime(2026, 11, 1, 8, 30, tzinfo=local_tz())


async def _ledger(db: AsyncSession, rows: list[tuple[date, float, str]]) -> None:
    db.add(Account(id="acc_1983", iban="NL00DGST000001983", name="Current", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all(
        Transaction(id=f"t1983_{n}", account_id="acc_1983", booking_date=day, value_date=day,
                    amount=amount, currency="EUR", category_id=category)
        for n, (day, amount, category) in enumerate(rows)
    )
    await db.flush()


#: October spends 1,600; September spends 200, from the 23rd on.
_BEGUN_ON_THE_23RD = [
    (date(2026, 9, 23), -100.0, "cat_groceries"),
    (date(2026, 9, 28), -100.0, "cat_groceries"),
    (date(2026, 10, 5), -1200.0, "cat_fixed_costs"),
    (date(2026, 10, 10), -400.0, "cat_groceries"),
]


@time_machine.travel(_THE_FIRST, tick=False)
async def test_a_previous_month_before_the_first_booking_gives_no_rise(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The audit's probe: a ledger begun on 23 September, the report of 1 November. October stands
    on its own; September is not compared, so no percentage, no previous total and no movers."""
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: None)
    await _ledger(db_session, _BEGUN_ON_THE_23RD)

    digest = await copilot_digest.build_digest(db_session, period="month", closed=True)

    assert (digest.facts["from"], digest.facts["to"]) == ("2026-10-01", "2026-10-31")
    assert digest.facts["expenses"] == pytest.approx(1600.0)
    assert digest.facts["expense_change_pct"] is None
    assert digest.facts["prev_expenses"] is None
    assert digest.facts["movers"] == []
    assert "versus the previous month" not in digest.body


@time_machine.travel(_THE_FIRST, tick=False)
async def test_a_previous_month_the_ledger_reaches_from_its_first_is_compared(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same ledger with a booking on 1 September reaches the whole month: 1,600 against 300."""
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: None)
    await _ledger(db_session, [(date(2026, 9, 1), -100.0, "cat_groceries"), *_BEGUN_ON_THE_23RD])

    digest = await copilot_digest.build_digest(db_session, period="month", closed=True)

    assert digest.facts["prev_expenses"] == pytest.approx(300.0)
    assert digest.facts["expense_change_pct"] == pytest.approx(433.3)
    assert [mover["category"] for mover in digest.facts["movers"]] == ["Vaste Lasten", "Boodschappen"]
    assert "Spending is up 433% versus the previous month." in digest.body


@time_machine.travel(_THE_FIRST, tick=False)
async def test_a_previous_week_before_the_first_booking_gives_no_rise(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The weekly digest sets the last seven days against the seven before. A ledger begun inside
    those seven did not see all of them, so the week is not compared either."""
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: None)
    today = _THE_FIRST.date()
    await _ledger(
        db_session,
        [(today - timedelta(days=9), -50.0, "cat_groceries"), (today - timedelta(days=2), -500.0, "cat_groceries")],
    )

    digest = await copilot_digest.build_digest(db_session, period="week")

    assert digest.facts["expenses"] == pytest.approx(500.0)
    assert digest.facts["expense_change_pct"] is None
    assert digest.facts["prev_expenses"] is None
    assert digest.facts["movers"] == []
