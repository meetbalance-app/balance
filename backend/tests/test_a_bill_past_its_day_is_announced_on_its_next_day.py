"""A bill whose day passed unpaid is announced on its next day (#2991).

The upcoming-bill alert read only a bill's next date. Once that day had passed unpaid, Safe to spend
still set the bill aside on its next day, but the alert never announced it, even inside its window.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.alerts import upcoming_bill_alerts
from app.services.recurring_expenses import bills_due, detect_recurring_expenses, projected_bill
from tests.test_engine import _account, _txn

pytestmark = pytest.mark.asyncio

# 7.99 on the 1st, June 2025 to April 2026; 1 May passes without it.
_MONTHLY = [(date(2025, m, 1), "7.99") for m in range(6, 13)] + [(date(2026, m, 1), "7.99") for m in range(1, 5)]


async def _series(db: AsyncSession, tag: str, iban: str, rows: list[tuple[date, str]]) -> None:
    account = _account(f"acc_2991a_{tag}", f"NL00TEST2991A{tag}")
    db.add(account)
    await db.flush()
    for i, (booked, amount) in enumerate(rows):
        db.add(
            _txn(
                f"{tag}_2991a_{i}", account.id, amount=-float(amount), booking_date=booked,
                counterparty_iban=iban, counterparty_name="Streaming",
            )
        )
    await db.flush()


async def _due(db: AsyncSession, iban: str, today: date, until: date) -> list[tuple[date, Decimal]]:
    """Each day Safe to spend sets this payee aside for up to ``until``, at its price."""
    due: list[tuple[date, Decimal]] = []
    for group in await detect_recurring_expenses(db, reference=today, active_only=True):
        if group.key_value != iban:
            continue
        for bill, day in bills_due(group, today=today, until=until):
            price = projected_bill(bill, has_profile=False)
            assert price is not None
            due.append((day, price.amount))
    return sorted(due)


async def _alerts(db: AsyncSession, iban: str, today: date) -> list[tuple[date | None, Decimal | None]]:
    return [(a.deadline, a.amount.amount if a.amount else None) for a in await upcoming_bill_alerts(db, today) if iban in a.id]


async def test_a_bill_whose_day_passed_unpaid_is_announced_on_its_next_day(db_session):
    iban = "NL11PLAN2991A01"
    await _series(db_session, "a", iban, _MONTHLY)
    today = date(2026, 5, 29)

    # Still owed for 1 May, and due again on 1 June, which lies in the alert's window.
    assert await _due(db_session, iban, today, today + timedelta(days=3)) == [
        (date(2026, 5, 1), Decimal("7.99")),
        (date(2026, 6, 1), Decimal("7.99")),
    ]
    # Announced once, on the day ahead: not on the day that passed.
    assert await _alerts(db_session, iban, today) == [(date(2026, 6, 1), Decimal("7.99"))]


async def test_a_bill_whose_day_passed_is_not_announced_before_its_window(db_session):
    # Guard: its next day, 1 June, lies past the three-day window on 20 May; nothing is announced.
    iban = "NL11PLAN2991A02"
    await _series(db_session, "b", iban, _MONTHLY)
    today = date(2026, 5, 20)

    assert await _alerts(db_session, iban, today) == []


async def test_a_bill_paid_on_time_is_announced_once_as_before(db_session):
    # Guard: with 1 May paid, the next date is 1 June and the alert names it once, as on main.
    iban = "NL11PLAN2991A03"
    await _series(db_session, "c", iban, [*_MONTHLY, (date(2026, 5, 1), "7.99")])
    today = date(2026, 5, 29)

    assert await _alerts(db_session, iban, today) == [(date(2026, 6, 1), Decimal("7.99"))]
