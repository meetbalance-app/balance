"""A debit the bank has not booked yet is off the balance at once (#2005, the owner's decision of
4 October 2026).

The balance the sync stores is the bank's booked balance first (#1612), and a row the bank lists as
pending (`PDNG`) or on hold (`HOLD`) is not in it. The spending side has no status: an envelope and
the recurring detector count such a row as paid at once. So Ready to assign rose by every pending
debit (the envelope had it, the accounts still held it), Safe to spend and the forecast's balance
did not take it off, and a pending rent left the bills while its money stayed in the buffer.

The owner's decision: subtract it from the booked balance, in the buffer (and so in Safe to spend
and the forecast's balance) and in today's budget money (Ready to assign). Once: a pending row that
comes back as a booking under another id is counted by the booking alone, whether the sync has
hidden it behind its booking yet or the bank still lists both.

The issue's numbers: booked 3,000, an envelope of 400 and a pending debit of 80 from it give Ready to
assign 300, not 380, and Safe to spend 2,920; a pending rent of 1,000 on a booked 2,000 gives Safe
to spend 1,000. Ready to assign is 300 before the payment only when 2,700 is assigned in all, so
the 400 envelope stands beside one of 2,300 that the issue does not name.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_rollover, exact_figures, same_booking
from app.services import buffer as buffer_service
from app.services.recurring_expenses import invalidate_recurring_cache

pytestmark = pytest.mark.asyncio

ACCOUNT = "acc_2005_current"
SAVINGS = "acc_2005_savings"
CARD = "acc_2005_card"
ISSUER = "NL02ISSU0000002005"
GROCERIES = "cat_2005_groceries"
HOUSING = "cat_2005_housing"


def _value(figure: Any) -> float | None:
    """An exact figure (`Money`) as a number for the tolerance comparisons; None where withheld."""
    return None if figure is None else float(figure.amount)


async def _account(db: AsyncSession, *, balance: float, aid: str = ACCOUNT, kind: str = "checking",
                   manual: bool = False, settlement: str | None = None) -> None:
    db.add(Account(id=aid, iban=f"NL20PEND{aid[-10:].rjust(10, '0')}", name=aid, balance=balance,
                   currency="EUR", is_active=True, is_manual=manual, is_own_account=True,
                   manual_account_kind=kind, balance_source="user" if manual else "provider",
                   settlement_iban=settlement))
    await db.flush()


def _row(tid: str, amount: float, day: date, *, status: str = "PDNG", account: str = ACCOUNT,
         currency: str = "EUR", category: str | None = None, party: str = "Supermarket") -> Transaction:
    """A row as the sync writes it: no `imp_`/`manual_` prefix, the bank's status on its payload."""
    return Transaction(id=tid, account_id=account, booking_date=day, value_date=day, amount=amount,
                       currency=currency, category_id=category, counterparty_name=party,
                       description=party, is_internal_transfer=False, raw_payload={"status": status})


async def _buffer(db: AsyncSession):
    return await buffer_service.compute_buffer_in_base(db, *await exact_figures.conversion(db))


async def _budget_money(db: AsyncSession) -> float | None:
    return _value((await budget_rollover.budget_money_as_of(db, on=today_local())).total)


async def _clear_budgets(db: AsyncSession) -> None:
    """The test database ships budgeted categories; a board holding them measures theirs too."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    await db.flush()


async def test_the_issues_numbers_ready_to_assign_300_and_safe_to_spend_2920(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Booked 3,000; 400 for groceries and 2,300 for housing; a pending 80 at the supermarket."""
    await _clear_budgets(db_session)
    await _account(db_session, balance=3000.0)
    db_session.add_all([Category(id=GROCERIES, name="Groceries 2005", monthly_budget=400.0),
                        Category(id=HOUSING, name="Housing 2005", monthly_budget=2300.0)])
    await db_session.flush()
    db_session.add(_row("eb_2005_pending", -80.0, today_local(), category=GROCERIES))
    await db_session.commit()

    month = today_local().strftime("%Y-%m")
    board = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    invalidate_recurring_cache()
    card = await client.get("/api/v1/dashboard/safe-to-spend")

    assert board.status_code == 200, board.text
    assert card.status_code == 200, card.text
    assert board.json()["ready_to_assign"] == pytest.approx(300.0, abs=MONEY_EPSILON)
    assert board.json()["accounts_total"] == pytest.approx(2920.0, abs=MONEY_EPSILON)
    assert card.json()["buffer"] == pytest.approx(2920.0, abs=MONEY_EPSILON)
    assert card.json()["safe_to_spend"] == pytest.approx(2920.0, abs=MONEY_EPSILON)


@pytest.mark.parametrize(("status", "booked"), [("PDNG", 2000.0), ("BOOK", 1000.0)])
async def test_a_pending_rent_is_set_aside_as_its_booking_will_be(
    client: AsyncClient, db_session: AsyncSession, status: str, booked: float
) -> None:
    """A rent of 1,000 paid on the 3rd for three months, and this month's on the 3rd still pending
    on a booked 2,000: Safe to spend 1,000, what it reads once the bank books it on a booked 1,000.
    The detector reads the pending rent as paid, so it is no bill; the buffer has to take it off."""
    with time_machine.travel(datetime(2026, 8, 4, 12, 0, tzinfo=ZoneInfo("Europe/Amsterdam")), tick=False):
        await _account(db_session, balance=booked)
        db_session.add_all([
            *(_row(f"eb_2005_rent_{m}", -1000.0, date(2026, m, 3), status="BOOK",
                   party="Woonstichting Oost") for m in (5, 6, 7)),
            _row("eb_2005_rent_8", -1000.0, date(2026, 8, 3), status=status,
                 party="Woonstichting Oost"),
        ])
        await db_session.commit()
        invalidate_recurring_cache()
        card = await client.get("/api/v1/dashboard/safe-to-spend")

    assert card.status_code == 200, card.text
    assert card.json()["bills"] == []
    assert card.json()["safe_to_spend"] == pytest.approx(1000.0, abs=MONEY_EPSILON)


async def test_the_forecast_balance_takes_it_off_too(db_session: AsyncSession) -> None:
    """The forecast card's balance, and the month-end balance built on it, start from the buffer."""
    from app.api.v1.endpoints._dashboard_helpers import build_month_forecast

    await _account(db_session, balance=3000.0)
    db_session.add(_row("eb_2005_pending", -80.0, today_local()))
    await db_session.commit()

    figures = await build_month_forecast(db_session, today_local())

    assert _value(figures.balance) == pytest.approx(2920.0, abs=MONEY_EPSILON)
    assert figures.exact.expected_net_remaining is not None
    assert _value(figures.projected) == pytest.approx(
        2920.0 + float(figures.exact.expected_net_remaining.amount), abs=MONEY_EPSILON
    )


async def test_a_pending_row_handed_over_to_its_booking_counts_once(db_session: AsyncSession) -> None:
    """The next sync brings the booking under its own id and the bank's balance without the 80, and
    no longer lists the pending row: the same-booking check hides it behind its booking (#1606)."""
    today = today_local()
    await _account(db_session, balance=3000.0)
    db_session.add(_row("eb_2005_pending", -80.0, today - timedelta(days=1)))
    await db_session.commit()
    assert _value((await _buffer(db_session))[0]) == pytest.approx(2920.0, abs=MONEY_EPSILON)

    account = await db_session.get(Account, ACCOUNT)
    assert account is not None
    account.balance = 2920.0
    db_session.add(_row("eb_2005_booked", -80.0, today, status="BOOK"))
    await db_session.flush()
    reconciled = await same_booking.reconcile_sync_arrivals(
        db_session, ACCOUNT,
        same_booking.SyncArrivals(dates={"eb_2005_booked": today}, new_booked={"eb_2005_booked"}),
        asked_from=today - timedelta(days=5),
    )
    await db_session.commit()

    assert reconciled.settled == {"eb_2005_pending": "eb_2005_booked"}
    assert _value((await _buffer(db_session))[0]) == pytest.approx(2920.0, abs=MONEY_EPSILON)
    assert await _budget_money(db_session) == pytest.approx(2920.0, abs=MONEY_EPSILON)


async def test_a_booking_listed_beside_its_pending_row_counts_once(db_session: AsyncSession) -> None:
    """A bank may list the booking a run before it drops the pending row (#1606): both stand, and
    the booked balance already holds the booking. The pending row is the booking's, by the test the
    sync settles it with, so it is not taken off a second time; a second pending debit is."""
    today = today_local()
    await _account(db_session, balance=2920.0)
    db_session.add_all([
        _row("eb_2005_pending", -80.0, today - timedelta(days=1)),
        _row("eb_2005_booked", -80.0, today, status="BOOK"),
        _row("eb_2005_bakery", -12.5, today, party="Bakkerij Noord"),
    ])
    await db_session.commit()

    assert _value((await _buffer(db_session))[0]) == pytest.approx(2907.5, abs=MONEY_EPSILON)
    assert await _budget_money(db_session) == pytest.approx(2907.5, abs=MONEY_EPSILON)


@pytest.mark.parametrize("left_out", ["credit", "hidden", "lapsed"])
async def test_what_is_not_a_pending_debit_on_the_list_is_left_alone(
    db_session: AsyncSession, left_out: str
) -> None:
    """A pending credit is left alone (only a debit is decided); a pending row the reader hid is not
    on the list; one the sync hid as gone and the reader put back is no longer pending at the bank."""
    await _account(db_session, balance=3000.0)
    row = _row("eb_2005_other", 500.0 if left_out == "credit" else -80.0, today_local())
    if left_out == "hidden":
        row.duplicate_of_id = row.id
    if left_out == "lapsed":
        row.raw_payload = {"status": "PDNG", "_balance_sync_context": {"hidden_by_sync": "lapsed"}}
    db_session.add(row)
    await db_session.commit()

    assert _value((await _buffer(db_session))[0]) == pytest.approx(3000.0, abs=MONEY_EPSILON)
    assert await _budget_money(db_session) == pytest.approx(3000.0, abs=MONEY_EPSILON)


async def test_a_pending_debit_on_savings_is_budget_money_but_no_buffer(db_session: AsyncSession) -> None:
    """Each figure takes the pending debits off the accounts it counts: savings are budget money and
    no part of the buffer."""
    await _account(db_session, balance=3000.0)
    await _account(db_session, balance=1000.0, aid=SAVINGS, kind="savings")
    db_session.add(_row("eb_2005_savings", -50.0, today_local(), account=SAVINGS, status="HOLD"))
    await db_session.commit()

    assert _value((await _buffer(db_session))[0]) == pytest.approx(3000.0, abs=MONEY_EPSILON)
    assert await _budget_money(db_session) == pytest.approx(3950.0, abs=MONEY_EPSILON)


async def test_a_pending_debit_with_no_rate_withholds_rather_than_counting_nothing(
    db_session: AsyncSession,
) -> None:
    """A pending debit in a currency with no quote is not valued at nothing: both figures are
    withheld, and the buffer's trace names the currency."""
    await _account(db_session, balance=3000.0)
    db_session.add(_row("eb_2005_abroad", -80.0, today_local(), currency="ISK"))
    await db_session.commit()

    figure, trace = await _buffer(db_session)

    assert figure is None
    assert "ISK" in str(trace.model_dump())
    assert await _budget_money(db_session) is None


async def test_the_buffer_trace_names_the_pending_debits_and_still_adds_up(
    db_session: AsyncSession,
) -> None:
    """A step of its own, so the panel says why the buffer is under the accounts' balance."""
    await _account(db_session, balance=3000.0)
    db_session.add_all([_row("eb_2005_pending", -80.0, today_local()),
                        _row("eb_2005_bakery", -12.5, today_local(), party="Bakkerij Noord")])
    await db_session.commit()

    figure, trace = await _buffer(db_session)

    steps = {step.op: step for step in trace.steps}
    assert steps["unbooked_debits"].result == pytest.approx(-92.5, abs=MONEY_EPSILON)
    assert steps["unbooked_debits"].count == 2
    assert steps["buffer_eur"].count == 1
    assert _value(figure) == pytest.approx(2907.5, abs=MONEY_EPSILON)
    assert trace.reconciles()


@pytest.mark.parametrize(
    ("days_back", "left"),
    [(same_booking.UNBOOKED_REACH_DAYS, 2920.0), (same_booking.UNBOOKED_REACH_DAYS + 1, 3000.0)],
)
async def test_a_pending_debit_past_the_syncs_reach_is_left_alone(
    db_session: AsyncSession, days_back: int, left: float
) -> None:
    """The sync asks the bank about a row it has not booked for as long as its reach lasts, and
    hides one the bank no longer lists. Nothing asks about an older one, such as a row stored before
    the sync hid any, so nothing says the bank still lists it: it is not taken off."""
    await _account(db_session, balance=3000.0)
    db_session.add(_row("eb_2005_old", -80.0, today_local() - timedelta(days=days_back)))
    await db_session.commit()

    assert _value((await _buffer(db_session))[0]) == pytest.approx(left, abs=MONEY_EPSILON)
    assert await _budget_money(db_session) == pytest.approx(left, abs=MONEY_EPSILON)


@pytest.mark.parametrize(("owed", "due", "safe"), [(1000.0, 0.0, 2000.0), (0.0, 0.0, 2000.0),
                                                   (1500.0, 500.0, 1500.0)])
async def test_a_pending_card_repayment_counts_once(
    client: AsyncClient, db_session: AsyncSession, owed: float, due: float, safe: float
) -> None:
    """Booked 3,000 and a linked card owing 1,000, repaid by a 1,000 still pending on the current
    account: off the buffer at once and off the card too, so Safe to spend and budget money read
    2,000, what they read once both sides book. Never below nothing: a card that booked the
    repayment first (owing 0) reads the same, and one owing 1,500 still owes 500."""
    await _account(db_session, balance=3000.0)
    await _account(db_session, balance=-owed, aid=CARD, kind="card", settlement=ISSUER)
    repayment = _row("eb_2005_repay", -1000.0, today_local(), party="Card issuer")
    repayment.counterparty_iban = ISSUER
    db_session.add(repayment)
    await db_session.commit()

    invalidate_recurring_cache()
    card = await client.get("/api/v1/dashboard/safe-to-spend")

    assert card.status_code == 200, card.text
    assert card.json()["buffer"] == pytest.approx(2000.0, abs=MONEY_EPSILON)
    assert card.json()["card_balances_due"] == pytest.approx(due, abs=MONEY_EPSILON)
    assert card.json()["safe_to_spend"] == pytest.approx(safe, abs=MONEY_EPSILON)
    assert await _budget_money(db_session) == pytest.approx(safe, abs=MONEY_EPSILON)


async def test_a_hand_kept_card_is_not_lowered_twice(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A hand-kept card owing 1,500 moved to 500 with the pending repayment itself (its pot move,
    #1566), so the repayment is not taken off it a second time."""
    await _account(db_session, balance=3000.0)
    await _account(db_session, balance=-500.0, aid=CARD, kind="card", manual=True, settlement=ISSUER)
    repayment = _row("eb_2005_repay", -1000.0, today_local(), party="Card issuer")
    repayment.counterparty_iban = ISSUER
    repayment.moved_manual_account_id = CARD
    db_session.add(repayment)
    await db_session.commit()

    invalidate_recurring_cache()
    card = await client.get("/api/v1/dashboard/safe-to-spend")

    assert card.status_code == 200, card.text
    assert card.json()["card_balances_due"] == pytest.approx(500.0, abs=MONEY_EPSILON)
    assert card.json()["safe_to_spend"] == pytest.approx(1500.0, abs=MONEY_EPSILON)
    assert await _budget_money(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)


@pytest.mark.parametrize(("manual", "savings"), [(False, 1000.0), (True, 1500.0)])
async def test_a_pending_move_to_savings_leaves_budget_money_where_it_was(
    db_session: AsyncSession, manual: bool, savings: float
) -> None:
    """500 on its way from the current account to savings: off the buffer at once, savings being no
    part of it, while budget money holds both and does not move. A linked savings account books it
    later; a hand-kept one moved at once with the pending row (its pot move), so there it comes off."""
    await _account(db_session, balance=3000.0)
    await _account(db_session, balance=savings, aid=SAVINGS, kind="savings", manual=manual)
    target = await db_session.get(Account, SAVINGS)
    assert target is not None
    move = _row("eb_2005_to_savings", -500.0, today_local(), party="Own savings")
    move.counterparty_iban = target.iban
    db_session.add(move)
    await db_session.commit()

    assert _value((await _buffer(db_session))[0]) == pytest.approx(2500.0, abs=MONEY_EPSILON)
    assert await _budget_money(db_session) == pytest.approx(4000.0, abs=MONEY_EPSILON)
