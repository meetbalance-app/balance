"""#2825 TIME-9 follow-ups: the scheduled report's wait reads each bank's own data edge.

Section 24's rule waits up to three days for a period's last bank data (`is_subscription_due`).
The data edge was ONE maximum over every row of every account, so:
- a row typed by hand or imported (`manual_`, `imp_`, no payload) dated today ended the wait,
  although the comment beside it says only what the bank booked counts;
- a quick bank's row on the period's last day ended the wait for a slow bank whose last days
  were still on their way.
The edge is now each linked account's newest booked day (`same_booking.latest_booked`), and the
report waits for the slowest of them.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.services import report_subscriptions as subscription_service
from app.services.report_mailer import ReportMailDelivery
from tests.test_report_schedule_delivery import _morning, _no_frontend, _schedule
from tests.test_report_templates import _seed_account, _txn

pytestmark = pytest.mark.asyncio


async def _first_send(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> date | None:
    _no_frontend(monkeypatch)

    async def _mail_server_took_it(**_kwargs: object) -> ReportMailDelivery:
        return ReportMailDelivery(provider="smtp", mocked=False)

    monkeypatch.setattr(subscription_service, "send_report_email", _mail_server_took_it)
    await _schedule(db, "a13edge", day_of_month=1)
    await db.commit()
    day = date(2026, 11, 1)
    while day <= date(2026, 11, 5):
        with _morning(day):
            stats = await subscription_service.dispatch_due_report_subscriptions(db)
        if stats["sent"]:
            return day
        day += timedelta(days=1)
    return None


def _row(txn_id: str, account_id: str, day: date) -> object:
    return _txn(txn_id=txn_id, account_id=account_id, booking_date=day, amount=-12.0,
                category_id=None, counterparty_name="Shop")


@pytest.mark.parametrize("prefix", ["manual_", "imp_"])
async def test_a_row_typed_or_imported_today_does_not_end_the_wait(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    bank = await _seed_account(db_session, account_id="acc_edge_bank")
    # The bank has delivered October up to the 28th.
    db_session.add(_row("edge_bank_28", bank.id, date(2026, 10, 28)))
    # The reader typed (or imported) a payment of today's date on the same account.
    db_session.add(_row(f"{prefix}edge_today", bank.id, date(2026, 11, 1)))
    await db_session.commit()

    sent = await _first_send(db_session, monkeypatch)

    assert sent == date(2026, 11, 4), f"a {prefix} row dated the due day ended the wait: sent {sent}"


async def test_a_quick_bank_does_not_end_the_wait_for_a_slow_one(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    quick = await _seed_account(db_session, account_id="acc_edge_quick", account_iban="NL91TEST0000000092")
    slow = await _seed_account(db_session, account_id="acc_edge_slow", account_iban="NL91TEST0000000093")
    db_session.add(_row("edge_quick_31", quick.id, date(2026, 10, 31)))
    db_session.add(_row("edge_slow_28", slow.id, date(2026, 10, 28)))
    await db_session.commit()

    sent = await _first_send(db_session, monkeypatch)

    assert sent == date(2026, 11, 4), (
        f"one bank delivered through 31 October and the other only through the 28th; the report left "
        f"on {sent}, carrying the slow bank's October without its last three days"
    )


async def test_control_every_bank_through_the_period_sends_on_the_day(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await _seed_account(db_session, account_id="acc_edge_one", account_iban="NL91TEST0000000094")
    second = await _seed_account(db_session, account_id="acc_edge_two", account_iban="NL91TEST0000000095")
    db_session.add(_row("edge_one_31", first.id, date(2026, 10, 31)))
    db_session.add(_row("edge_two_01", second.id, date(2026, 11, 1)))
    # Neither a linked account with no booked row yet, nor a hand-kept one (whose hand-typed row is
    # older than every bank's), nor one the reader hid holds the report back.
    await _seed_account(db_session, account_id="acc_edge_new", account_iban="NL91TEST0000000096")
    db_session.add(Account(id="acc_edge_cash", iban="MANUAL-EDGE-CASH", name="Cash", balance=0.0,
                           currency="EUR", is_active=True, is_manual=True))
    hidden = await _seed_account(db_session, account_id="acc_edge_hidden", account_iban="NL91TEST0000000097")
    hidden.hidden_by_user = True
    db_session.add(_row("edge_hidden_20", hidden.id, date(2026, 10, 20)))
    await db_session.flush()
    db_session.add(_row("edge_cash_typed", "acc_edge_cash", date(2026, 10, 2)))
    # Review cases: a closed account and one left out of the totals stopped where they stopped, and
    # a savings account booked nothing in October; none of them is a bank that is late.
    closed = await _seed_account(db_session, account_id="acc_edge_closed", account_iban="NL91TEST0000000098")
    closed.closed_on = date(2026, 6, 30)
    db_session.add(_row("edge_closed_30", closed.id, date(2026, 6, 30)))
    left_out = await _seed_account(db_session, account_id="acc_edge_out", account_iban="NL91TEST0000000099")
    left_out.counts_in = False
    db_session.add(_row("edge_out_15", left_out.id, date(2026, 10, 15)))
    savings = await _seed_account(db_session, account_id="acc_edge_savings", account_iban="NL91TEST0000000100")
    db_session.add(_row("edge_savings_30", savings.id, date(2026, 9, 30)))
    await db_session.commit()

    assert await _first_send(db_session, monkeypatch) == date(2026, 11, 1)


async def test_with_every_bank_quiet_since_the_period_began_the_newest_still_waits(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Nothing of October has arrived from either bank: the newest booked day, 30 September, is the
    # edge, as the one edge always was, and the report waits its three days.
    first = await _seed_account(db_session, account_id="acc_edge_q1", account_iban="NL91TEST0000000101")
    second = await _seed_account(db_session, account_id="acc_edge_q2", account_iban="NL91TEST0000000102")
    db_session.add(_row("edge_q1_30", first.id, date(2026, 9, 30)))
    db_session.add(_row("edge_q2_20", second.id, date(2026, 9, 20)))
    await db_session.commit()

    assert await _first_send(db_session, monkeypatch) == date(2026, 11, 4)
