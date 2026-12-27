"""A past day's budget money is the net-worth history's balances (#1743, point 3; #1728).

TWO ANCHORS. `budget_money_as_of` rolled today's accounts total back over what was booked after the
day, while `net_worth_history` walks an account back from the balance the bank sent with a booking
(#1635) and values each day at that day's rates (#1688). Where the two differ, a past month's Ready
to assign and the net-worth line gave two amounts for one day. Measured on the ledger below: the
bank said 1500 after a booking of -200, the balance today is 1000, and twelve days back the budget
read 1200 where the history reads 1700.

THE RATE (#1728, merged into #1743; #2826, APP-16). The history values a dollar balance at its
day's rate. The pool walks the same dollars and values them at the board's one conversion, today's:
its envelopes are valued there too, and one subtraction at two rates moved the pool with the rate.

Money stays Float (ADR-0003): every comparison of a figure is within `MONEY_EPSILON`.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.transaction import Transaction
from app.services import budget_rollover, net_worth_history
from app.services.net_worth_history import NetWorthDay

pytestmark = pytest.mark.asyncio


def _value(day: NetWorthDay) -> float | None:
    """The day's exact figure as a number, None where it is withheld (#1849)."""
    return None if day.figure is None else float(day.figure.amount)


def _account(account_id: str, balance: float, currency: str) -> Account:
    return Account(id=account_id, iban=f"NL00ANKR{account_id[-6:]:0>10}", name=account_id,
                   balance=balance, currency=currency, is_active=True, is_manual=False,
                   is_own_account=True, manual_account_kind="checking", balance_source="provider")


async def _anchored(db: AsyncSession) -> date:
    """Balance 1000 today; -100 twenty days back; -200 ten days back, after which the bank said the
    balance was 1500."""
    today = today_local()
    db.add(_account("acc_1743_anchor", 1000.0, "EUR"))
    await db.flush()
    db.add_all([
        Transaction(id="t_1743_first", account_id="acc_1743_anchor",
                    booking_date=today - timedelta(days=20), amount=-100.0, currency="EUR",
                    raw_payload={"status": "BOOK"}),
        Transaction(id="t_1743_stated", account_id="acc_1743_anchor",
                    booking_date=today - timedelta(days=10), amount=-200.0, currency="EUR",
                    raw_payload={"status": "BOOK", "balance_after_transaction": {
                        "amount": "1500.00", "currency": "EUR"}}),
    ])
    await db.commit()
    return today


async def test_a_past_month_reads_the_balance_the_bank_stated(db_session: AsyncSession) -> None:
    today = await _anchored(db_session)
    day = today - timedelta(days=12)
    history = await net_worth_history.net_worth_on(db_session, day)
    money = await budget_rollover.budget_money_as_of(db_session, on=day)

    assert _value(history) == pytest.approx(1700.0, abs=MONEY_EPSILON)
    assert float(money.total.amount) == pytest.approx(_value(history), abs=MONEY_EPSILON)
    assert money.accounts == 1


async def test_after_the_banks_last_figure_both_walk_from_today(db_session: AsyncSession) -> None:
    """The control: past the newest balance the bank sent, today's is the anchor for both."""
    today = await _anchored(db_session)
    day = today - timedelta(days=5)
    history = await net_worth_history.net_worth_on(db_session, day)
    money = await budget_rollover.budget_money_as_of(db_session, on=day)

    assert _value(history) == pytest.approx(1000.0, abs=MONEY_EPSILON)
    assert float(money.total.amount) == pytest.approx(1000.0, abs=MONEY_EPSILON)


async def _dollars(db: AsyncSession) -> date:
    """A dollar account at 1000 today, +200 booked ten days back; EUR 0.625 a dollar until three
    days back, 0.80 since and now: the inverses of the quotes 1.6 and 1.25, which the exact readers
    read back (#1849)."""
    today = today_local()
    db.add(_account("acc_1743_usd", 1000.0, "USD"))
    db.add_all([
        ExchangeRate(currency="USD", rate=0.80),
        ExchangeRateHistory(currency="USD", day=today - timedelta(days=40), rate=0.625, source="test"),
        ExchangeRateHistory(currency="USD", day=today - timedelta(days=3), rate=0.80, source="test"),
    ])
    await db.flush()
    db.add(Transaction(id="t_1743_usd", account_id="acc_1743_usd",
                       booking_date=today - timedelta(days=10), amount=200.0, currency="USD",
                       raw_payload={"status": "BOOK"}))
    await db.commit()
    return today


async def test_a_dollar_balance_is_the_historys_at_the_boards_rate(
    db_session: AsyncSession,
) -> None:
    """The same 1000 dollars on the day of the booking: the history at that day's 0.625, the pool
    at the board's 0.80 (#2826, APP-16)."""
    today = await _dollars(db_session)
    booked = today - timedelta(days=10)
    money = await budget_rollover.budget_money_as_of(db_session, on=booked)
    history = await net_worth_history.net_worth_on(db_session, booked)

    assert float(money.total.amount) == pytest.approx(800.0, abs=MONEY_EPSILON)
    assert _value(history) == pytest.approx(625.0, abs=MONEY_EPSILON)
    assert money.unconvertible == frozenset()


async def test_the_day_before_walks_back_at_the_boards_rate_too(db_session: AsyncSession) -> None:
    """Before the booking the 800 dollars it left, at the board's 0.80: 640, not 500."""
    today = await _dollars(db_session)
    money = await budget_rollover.budget_money_as_of(
        db_session, on=today - timedelta(days=11)
    )
    assert float(money.total.amount) == pytest.approx(640.0, abs=MONEY_EPSILON)


async def test_today_is_still_the_live_total(db_session: AsyncSession) -> None:
    """Today is not a past day: today's balance at today's rate, as before."""
    today = await _dollars(db_session)
    money = await budget_rollover.budget_money_as_of(db_session, on=today)
    assert float(money.total.amount) == pytest.approx(800.0, abs=MONEY_EPSILON)
