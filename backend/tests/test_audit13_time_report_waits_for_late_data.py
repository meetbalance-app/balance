"""Audit 13 (TIME-9): one forward-dated booking switches off the report's wait for late bank data.

Section 24's rule: a scheduled report waits up to three days for the period's last bank data, then
goes regardless (`is_subscription_due`, `LATE_DATA_GRACE_DAYS`). `dispatch_due_report_subscriptions`
measures the data edge as `max(booking_date)` over every row -- with no bound at today. A bank lists
a standing order or a scheduled debit ahead of its day (the suite's own
`test_recurring_future_dated.py` says such rows "arrive and are stored"), and that one row puts
"the last date the reader's transactions actually cover" in the future. The rule then reads the
period as complete and the October report leaves on 1 November without 29-31 October.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import report_subscriptions as subscription_service
from app.services.report_mailer import ReportMailDelivery
from tests.test_report_schedule_delivery import _morning, _no_frontend, _schedule
from tests.test_report_templates import _seed_account, _txn


async def _first_send(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    *,
    forward_dated: bool,
    ahead_on: date = date(2026, 11, 6),
    status: str | None = None,
) -> date | None:
    _no_frontend(monkeypatch)

    async def _mail_server_took_it(**_kwargs: object) -> ReportMailDelivery:
        return ReportMailDelivery(provider="smtp", mocked=False)

    monkeypatch.setattr(subscription_service, "send_report_email", _mail_server_took_it)
    await _schedule(db, "a13late", day_of_month=1)
    account = await _seed_account(db, account_id="acc_a13late")
    # The bank has delivered October up to the 28th; the 29th-31st are still on their way.
    db.add(_txn(txn_id="a13late1", account_id=account.id, booking_date=date(2026, 10, 28),
                amount=-12.0, category_id=None, counterparty_name="Shop"))
    if forward_dated:
        # A standing order the bank already lists for its own day, 6 November.
        ahead = _txn(txn_id="a13late2", account_id=account.id, booking_date=ahead_on,
                     amount=-650.0, category_id=None, counterparty_name="Landlord")
        if status is not None:
            # As the bank lists it before booking it (Enable Banking's status in the payload).
            ahead.raw_payload = {"status": status}
        db.add(ahead)
    await db.commit()

    day = date(2026, 11, 1)
    while day <= date(2026, 11, 5):
        with _morning(day):
            stats = await subscription_service.dispatch_due_report_subscriptions(db)
        if stats["sent"]:
            return day
        day += timedelta(days=1)
    return None


@pytest.mark.asyncio
async def test_control_a_late_october_waits_its_three_days(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    assert await _first_send(db_session, monkeypatch, forward_dated=False) == date(2026, 11, 4)


@pytest.mark.asyncio
async def test_a_forward_dated_booking_does_not_end_the_wait(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    sent = await _first_send(db_session, monkeypatch, forward_dated=True)
    assert sent == date(2026, 11, 4), (
        f"October's data ends on the 28th; with one standing order listed for 6 November the report "
        f"left on {sent} (no wait), carrying an October without its last three days, where the rule "
        f"waits until 2026-11-04"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["PDNG", "SCHD"])
async def test_a_row_the_bank_has_not_booked_on_the_due_day_does_not_end_the_wait(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    # Rent on the 1st, listed by the bank but not booked yet, with the schedule on the 1st (#2825).
    sent = await _first_send(
        db_session, monkeypatch, forward_dated=True, ahead_on=date(2026, 11, 1), status=status
    )
    assert sent == date(2026, 11, 4), f"a {status} row dated the due day ended the wait: sent {sent}"
