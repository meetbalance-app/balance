"""`_bank_facts` reads the bank's own figures exactly as its docstring says (#3036).

Its one test (`test_json_readers_on_every_database.py`) reads one account's three rows, so the
weekly mutation run left most of the function alive: which bookings are alone on their day, the
order of the anchors, the rows that anchor nothing, a pot of the card kind, and every edge of the
rule that tells a balance standing still. Each test here reads `_bank_facts` itself:

* anchors: a row without a status, a running balance that is no number and one in another
  currency before a good one, a booking and its merged duplicate, two accounts booking on one
  day, a day with two bookings, and a hand-kept pot of the card kind whose bank states its balance;
* standing still: booking days with a daily row written on each of the five days around them
  (three before to one after), standing or moving, against exactly five compared days, exactly
  half, a day whose bookings cancel out, a pending row, a day that nets to zero over two
  currencies, a booking whose twin is missing, and booking days without the rows around them,
  among them the one the set of moved days is read from first.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.transaction import Transaction
from app.services.net_worth_history import _bank_facts

pytestmark = pytest.mark.asyncio

_D = date(2026, 3, 1)


def _account(account_id: str, **extra: Any) -> Account:
    fields: dict[str, Any] = {
        "iban": f"XX00{account_id.upper()}",
        "name": account_id,
        "balance": 100.0,
        "currency": "EUR",
        "is_active": True,
        "is_manual": False,
        "is_own_account": True,
        "balance_source": "provider",
        "created_at": datetime(2025, 1, 1, 12, 0),
    }
    fields.update(extra)
    return Account(id=account_id, **fields)


def _txn(
    txn_id: str,
    account_id: str,
    day: date,
    *,
    amount: float = -5.0,
    currency: str = "EUR",
    payload: dict[str, Any] | None = None,
    **extra: Any,
) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id=account_id,
        booking_date=day,
        value_date=day,
        amount=amount,
        currency=currency,
        raw_payload=payload,
        **extra,
    )


def _after(amount: str, currency: str = "EUR", **extra: Any) -> dict[str, Any]:
    """A booked row's payload with the balance the bank left after it."""
    return {
        "status": "BOOK",
        "balance_after_transaction": {"amount": amount, "currency": currency},
        **extra,
    }


async def _facts(db: AsyncSession, *account_ids: str) -> tuple[dict[str, Any], set[str]]:
    accounts = [await db.get(Account, account_id) for account_id in account_ids]
    return await _bank_facts(db, accounts, "EUR")


async def test_anchors_are_the_booked_rows_alone_on_their_day_oldest_first(
    db_session: AsyncSession,
) -> None:
    """Account A, inserted newest first:

    * 1 March, a running balance that is no number; 2 March, one in dollars: neither anchors, and
      neither stops the read;
    * 5 March, alone on its day and with no status at all: an anchor;
    * 8 March, a booking with its merged duplicate beside it: the survivor alone anchors;
    * 12 March, two bookings: no anchor, though B is alone that day.

    Account B books once on 5 March, alongside A, and once on 12 March: each is alone on its own
    account's day. Pot C is hand-kept, of the card kind, with money on it and its balance stated by
    the bank: a figure it may count, so it anchors.
    """
    db_session.add_all(
        [
            _account("bf_a"),
            _account("bf_b"),
            _account("bf_c", is_manual=True, manual_account_kind="card", balance=50.0),
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            _txn("bf_a12x", "bf_a", date(2026, 3, 12), payload=_after("70.00")),
            _txn("bf_a12y", "bf_a", date(2026, 3, 12), payload=_after("65.00")),
            _txn("bf_a8", "bf_a", date(2026, 3, 8), payload=_after("80.00")),
            _txn("bf_a5", "bf_a", date(2026, 3, 5), payload={"balance_after_transaction": "90.00"}),
            _txn("bf_a2", "bf_a", date(2026, 3, 2), payload=_after("95.00", "USD")),
            _txn(
                "bf_a1",
                "bf_a",
                date(2026, 3, 1),
                payload={"status": "BOOK", "balance_after_transaction": ""},
            ),
            _txn("bf_b5", "bf_b", date(2026, 3, 5), payload=_after("40.00")),
            _txn("bf_b12", "bf_b", date(2026, 3, 12), payload=_after("30.00")),
            _txn("bf_c3", "bf_c", date(2026, 3, 3), payload=_after("50.00")),
        ]
    )
    await db_session.flush()
    db_session.add(
        _txn("bf_a8dup", "bf_a", date(2026, 3, 8), payload=_after("75.00"), duplicate_of_id="bf_a8")
    )
    await db_session.commit()

    anchors, still = await _facts(db_session, "bf_a", "bf_b", "bf_c")

    assert anchors == {
        "bf_a": ((date(2026, 3, 5), 9000), (date(2026, 3, 8), 8000)),
        "bf_b": ((date(2026, 3, 5), 4000), (date(2026, 3, 12), 3000)),
        "bf_c": ((date(2026, 3, 3), 5000),),
    }
    assert still == set()


def _window(account_id: str, booking_day: date, *, stands: bool) -> list[AccountBalanceSnapshot]:
    """The daily rows from three days before `booking_day` to the day after, each written on its own
    day: all 100, or the last one 95."""
    rows = []
    for offset in range(-3, 2):
        day = booking_day + timedelta(days=offset)
        balance = 95.0 if offset == 1 and not stands else 100.0
        rows.append(
            AccountBalanceSnapshot(
                account_id=account_id,
                snapshot_date=day,
                balance=balance,
                created_at=datetime(day.year, day.month, day.day, 12, 0),
            )
        )
    return rows


def _day(k: int) -> date:
    """The k-th booking day: ten days apart, so no two windows share a day."""
    return _D + timedelta(days=10 * k)


async def _windows(db: AsyncSession, stands: list[bool], *, first: int = 0) -> None:
    """Account S, a window and a booking on `_day(first + k)` for each entry of `stands`."""
    for k, standing in enumerate(stands, start=first):
        db.add_all(_window("bf_s", _day(k), stands=standing))
        db.add(_txn(f"bf_s_{k}", "bf_s", _day(k)))


async def test_five_compared_days_that_stood_are_enough_and_days_without_rows_are_not_compared(
    db_session: AsyncSession,
) -> None:
    """Five booking days with their five rows around them, all standing: still. Five more booking
    days lie among them with no full set of rows around them, and are not compared."""
    db_session.add(_account("bf_s"))
    await db_session.flush()
    await _windows(db_session, [True] * 5)
    for k, offset in enumerate((-1, 5, 15, 25, 35)):
        db_session.add(_txn(f"bf_s_gap_{k}", "bf_s", _D + timedelta(days=offset)))
    await db_session.commit()

    assert (await _facts(db_session, "bf_s"))[1] == {"bf_s"}


async def test_half_the_compared_days_standing_is_not_still(db_session: AsyncSession) -> None:
    """Six compared days, three standing: not more than half."""
    db_session.add(_account("bf_s"))
    await db_session.flush()
    await _windows(db_session, [True, False, True, False, True, False])
    await db_session.commit()

    assert (await _facts(db_session, "bf_s"))[1] == set()


async def test_a_day_whose_bookings_cancel_and_a_pending_day_moved_nothing(
    db_session: AsyncSession,
) -> None:
    """Five compared days, three standing: still. Two more moving windows are no compared day: one
    whose two bookings cancel out, one whose only row is pending."""
    db_session.add(_account("bf_s"))
    await db_session.flush()
    await _windows(db_session, [True, False, True, False, True])
    db_session.add_all(_window("bf_s", _day(5), stands=False))
    db_session.add(_txn("bf_s_out", "bf_s", _day(5), amount=-5.0))
    db_session.add(_txn("bf_s_in", "bf_s", _day(5), amount=5.0))
    db_session.add_all(_window("bf_s", _day(6), stands=False))
    db_session.add(_txn("bf_s_pending", "bf_s", _day(6), payload={"status": "PDNG"}))
    await db_session.commit()

    assert (await _facts(db_session, "bf_s"))[1] == {"bf_s"}


async def test_a_day_moved_in_two_currencies_or_without_a_twin_is_compared(
    db_session: AsyncSession,
) -> None:
    """Three standing days, then two more: one whose 5 euro out and 5 dollars in net to zero only
    when the currencies are added raw, one whose booking has no twin. Both moved the balance, so
    five days are compared and the account stands still."""
    db_session.add(_account("bf_s"))
    await db_session.flush()
    await _windows(db_session, [True] * 3)
    db_session.add_all(_window("bf_s", _day(3), stands=True))
    db_session.add(_txn("bf_s_eur", "bf_s", _day(3), amount=-5.0))
    db_session.add(_txn("bf_s_usd", "bf_s", _day(3), amount=5.0, currency="USD"))
    db_session.add_all(_window("bf_s", _day(4), stands=True))
    db_session.add(_txn("bf_s_lost", "bf_s", _day(4)))
    await db_session.commit()
    await db_session.execute(
        text("UPDATE transactions SET amount_minor = NULL WHERE id = 'bf_s_lost'")
    )
    await db_session.commit()

    assert (await _facts(db_session, "bf_s"))[1] == {"bf_s"}


class _Rows:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.rows = rows

    def all(self) -> list[tuple[Any, ...]]:
        return self.rows


class _Session:
    """What `_bank_facts` reads, in the order it reads it: the candidate anchors, the daily rows,
    the moved days."""

    def __init__(self, *answers: list[tuple[Any, ...]]) -> None:
        self.answers = list(answers)

    async def execute(self, _statement: object) -> _Rows:
        return _Rows(self.answers.pop(0))


async def test_a_day_without_its_rows_read_first_is_passed_over() -> None:
    """The moved days are a set, read in the order the hashes of this process give. The same days
    added in the same order make the same set, so its first day is known here: that one gets no
    rows around it and the other five do. The day read first is passed over and the five after it
    are still compared: still. In this order, a read that stopped at it would compare none."""
    booking_days = [_D + timedelta(days=10 * k) for k in range(6)]
    read_order: set[date] = set()
    for day in booking_days:
        read_order.add(day)
    first = next(iter(read_order))
    daily = [
        ("bf_s", day, 10000, datetime(day.year, day.month, day.day, 12, 0))
        for booked in booking_days
        if booked != first
        for day in (booked + timedelta(days=offset) for offset in range(-3, 2))
    ]
    moved = [("bf_s", day, -500, 0) for day in booking_days]

    _anchors, still = await _bank_facts(
        _Session([], daily, moved), [SimpleNamespace(id="bf_s")], "EUR"
    )

    assert still == {"bf_s"}
