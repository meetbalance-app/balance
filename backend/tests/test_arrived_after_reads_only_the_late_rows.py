"""`arrived_after` answers with exactly the rows that reached Balance after the snapshot (#3034).

The statement of net worth reads it where its composed day and the stored snapshot disagree
(#2899): when these sums are the whole difference, its lines stand. A row it counts too many, or
too few, turns a withheld statement into a printed one, or the other way round. The statement's
own tests (`test_rpt6_statement_as_of.py`) see its answer only through that one comparison, so the
weekly mutation run left most of its edges alive. Each test here asks it directly, on one edge:
the moment the snapshot's day ends in the installation's timezone, a period out of the totals, a
closing day, an account created after the snapshot, a row without its twin, and the pot's side of a
move the transfer pass made.

The snapshot is of 20 December 2025 and the day asked is 31 December: its local day ends at
2025-12-20 23:00 UTC (Amsterdam, winter time), the naive UTC the columns hold.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_hide_period import AccountHidePeriod
from app.models.transaction import Transaction
from app.services.net_worth_history import arrived_after

pytestmark = pytest.mark.asyncio

_STORED = date(2025, 12, 20)
_DAY = date(2025, 12, 31)
# The first moment of 21 December in Amsterdam, as naive UTC.
_ARRIVED = datetime(2025, 12, 20, 23, 0)
_HELD = datetime(2025, 1, 1, 12)
_LATE = datetime(2026, 1, 2, 9)


def _account(account_id: str, *, created: datetime = _HELD, **kwargs: object) -> Account:
    fields: dict[str, object] = {
        "iban": f"NL00LATE{account_id}",
        "name": account_id,
        "balance": 1000.0,
        "currency": "EUR",
        "is_active": True,
        "is_manual": False,
        "is_own_account": True,
        "manual_account_kind": "checking",
        "created_at": created,
    }
    fields.update(kwargs)
    return Account(id=account_id, **fields)


def _row(row_id: str, account_id: str, booked: date, amount: float, *,
         created: datetime = _LATE, **kwargs: object) -> Transaction:
    fields: dict[str, object] = {"currency": "EUR"}
    fields.update(kwargs)
    return Transaction(id=row_id, account_id=account_id, booking_date=booked, amount=amount,
                       created_at=created, **fields)


async def _store(db: AsyncSession, accounts: list[Account], rows: list[Transaction],
                 periods: Sequence[AccountHidePeriod] = ()) -> None:
    db.add_all(accounts)
    await db.flush()
    db.add_all([*rows, *periods])
    await db.commit()


def _read(moved: Sequence[Any]) -> list[tuple[str, str] | None]:
    """Each sum as (amount, currency), None where withheld, in one order: the SQL groups have none."""
    out = [None if money is None else (str(money.amount), money.currency) for money in moved]
    return sorted(out, key=lambda item: ("", "") if item is None else (item[1], item[0]))


async def test_the_late_rows_of_a_held_account_count_per_currency(db_session: AsyncSession) -> None:
    """On an account Balance held at the snapshot every row that arrived later and is booked by the
    day counts, whatever day it is booked: each currency summed apart, a row with an empty currency
    in the base. A row that arrived before, one booked after the day and a merged duplicate do not."""
    await _store(
        db_session,
        [_account("held")],
        [
            _row("early_booked", "held", date(2025, 12, 15), -50.0),
            _row("on_the_day", "held", _DAY, -20.0, currency=""),
            _row("dollars", "held", date(2025, 12, 28), 10.0, currency="USD"),
            _row("after_the_day", "held", _DAY + timedelta(days=1), -1.0),
            _row("arrived_before", "held", date(2025, 12, 10), -2.0, created=_HELD),
            _row("merged", "held", _DAY, -999.0, duplicate_of_id="early_booked"),
        ],
    )

    assert _read(await arrived_after(db_session, _DAY, _STORED)) == [
        ("-20.00", "EUR"), ("-50.00", "EUR"), ("10.00", "USD")
    ]


async def test_a_row_is_late_from_the_end_of_the_snapshots_local_day(db_session: AsyncSession) -> None:
    """The snapshot's day ends at midnight in the installation's timezone, not in UTC: a row created
    at that moment is late, one created a minute before it is not."""
    await _store(
        db_session,
        [_account("held")],
        [
            _row("at_midnight", "held", _DAY, -1.0, created=_ARRIVED),
            _row("a_minute_before", "held", _DAY, -2.0, created=_ARRIVED - timedelta(minutes=1)),
        ],
    )

    assert _read(await arrived_after(db_session, _DAY, _STORED)) == [("-1.00", "EUR")]


async def test_a_sum_over_a_row_without_its_twin_is_withheld(db_session: AsyncSession) -> None:
    """A row whose minor-unit twin is missing makes its currency's sum None, on the account's side
    and on the pot's, even beside a row that has one."""
    await _store(
        db_session,
        [_account("held"), _account("pot", is_manual=True, manual_account_kind="savings")],
        [
            _row("whole", "held", _DAY, -1.0),
            _row("gone", "held", _DAY, -2.0),
            _row("to_pot", "held", _DAY, -4.0, currency="USD", moved_manual_account_id="pot"),
            _row("to_pot_gone", "held", _DAY, -8.0, currency="USD", moved_manual_account_id="pot"),
        ],
    )
    await db_session.execute(
        text("UPDATE transactions SET amount_minor = NULL WHERE id IN ('gone', 'to_pot_gone')")
    )
    await db_session.commit()

    assert _read(await arrived_after(db_session, _DAY, _STORED)) == [None, None, None]


async def test_an_account_out_of_the_totals_between_the_snapshot_and_the_day_explains_nothing(
    db_session: AsyncSession,
) -> None:
    """A period out that holds any day from the snapshot's to the asked day drops the account's rows:
    one opened on the day itself and still open. One restored on the snapshot's day, one opened after
    the day and one over before the snapshot leave it in."""
    await _store(
        db_session,
        [_account(name) for name in ("out_on_the_day", "back_on_the_snapshot", "out_later", "out_before")],
        [
            _row("r1", "out_on_the_day", _DAY, -1.0),
            _row("r2", "back_on_the_snapshot", _DAY, -2.0),
            _row("r4", "out_later", _DAY, -4.0),
            _row("r8", "out_before", _DAY, -8.0),
        ],
        [
            AccountHidePeriod(account_id="out_on_the_day", hidden_on=_DAY, restored_on=None),
            AccountHidePeriod(account_id="back_on_the_snapshot", hidden_on=date(2025, 12, 1),
                              restored_on=_STORED),
            AccountHidePeriod(account_id="out_later", hidden_on=date(2026, 1, 5), restored_on=None),
            AccountHidePeriod(account_id="out_before", hidden_on=date(2025, 6, 1),
                              restored_on=date(2025, 7, 1)),
        ],
    )

    assert _read(await arrived_after(db_session, _DAY, _STORED)) == [("-14.00", "EUR")]


async def test_an_account_closed_before_the_day_explains_nothing(db_session: AsyncSession) -> None:
    """An account closed on the day still counts on it; one closed the day before does not."""
    await _store(
        db_session,
        [_account("closed_on_the_day", closed_on=_DAY),
         _account("closed_the_day_before", closed_on=_DAY - timedelta(days=1))],
        [_row("r1", "closed_on_the_day", _DAY, -1.0), _row("r2", "closed_the_day_before", _DAY, -2.0)],
    )

    assert _read(await arrived_after(db_session, _DAY, _STORED)) == [("-1.00", "EUR")]


async def test_an_account_created_after_the_snapshot_counts_only_what_it_booked_after_it(
    db_session: AsyncSession,
) -> None:
    """An account created from the end of the snapshot's day on was in no snapshot: the series values
    it on that day itself, so only its rows booked after the snapshot's day are late. One created a
    second before that end was held, and all its late rows count. One that does not count in the
    totals explains nothing."""
    await _store(
        db_session,
        [
            _account("held_just", created=_ARRIVED - timedelta(seconds=1)),
            _account("new_at_midnight", created=_ARRIVED),
            _account("new_later", created=datetime(2025, 12, 25, 12)),
            _account("new_switched_off", created=datetime(2025, 12, 25, 12), is_active=False),
        ],
        [
            _row("r1", "held_just", _STORED, -1.0),
            _row("r2", "new_at_midnight", _STORED, -2.0),
            _row("r4", "new_at_midnight", _STORED + timedelta(days=1), -4.0),
            _row("r8", "new_later", _STORED, -8.0),
            _row("r16", "new_later", _DAY, -16.0),
            _row("r32", "new_switched_off", _DAY, -32.0),
        ],
    )

    assert _read(await arrived_after(db_session, _DAY, _STORED)) == [("-21.00", "EUR")]


async def test_a_late_move_into_a_hand_kept_pot_counts_on_the_pots_side(db_session: AsyncSession) -> None:
    """The transfer pass moved a pot for a late row, so that move is late too, as the pot's walk reads
    it: the move it kept, in the pot's own currency (the base where the pot has none), else the
    row's amount in the row's currency (the base where it is empty), turned to the pot's side. Not into a pot whose balance the
    bank states, not for a row merged into another, and not for a row that was on file already."""
    pot = {"is_manual": True, "manual_account_kind": "savings"}
    await _store(
        db_session,
        [
            _account("current"),
            _account("pot_usd", currency="USD", **pot),
            _account("pot_typed", currency=None, balance_source="user", **pot),
            _account("pot_bank", balance_source="provider", **pot),
            _account("pot_plain", **pot),
        ],
        [
            _row("kept_usd", "current", _DAY, -10.0, moved_manual_account_id="pot_usd",
                 moved_manual_minor_units=-900),
            _row("kept_typed", "current", _DAY, -20.0, moved_manual_account_id="pot_typed",
                 moved_manual_minor_units=-2000),
            _row("kept_bank", "current", _DAY, -40.0, moved_manual_account_id="pot_bank",
                 moved_manual_minor_units=-4000),
            _row("on_file", "current", date(2025, 12, 1), -5.0, created=_HELD,
                 moved_manual_account_id="pot_usd", moved_manual_minor_units=-500),
            _row("kept_merged", "current", _DAY, -3.0, moved_manual_account_id="pot_usd",
                 moved_manual_minor_units=-300, duplicate_of_id="kept_usd"),
            _row("plain", "current", _DAY, -80.0, currency="", moved_manual_account_id="pot_plain"),
            _row("plain_usd", "current", _DAY, -1.0, currency="USD", moved_manual_account_id="pot_plain"),
            _row("plain_merged", "current", _DAY, -160.0, moved_manual_account_id="pot_plain",
                 duplicate_of_id="plain"),
        ],
    )

    assert _read(await arrived_after(db_session, _DAY, _STORED)) == [
        ("-70.00", "EUR"), ("-80.00", "EUR"), ("20.00", "EUR"), ("80.00", "EUR"),
        ("-1.00", "USD"), ("1.00", "USD"), ("9.00", "USD"),
    ]
