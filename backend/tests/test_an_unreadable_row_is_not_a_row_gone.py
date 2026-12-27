"""A row the bank sends without a readable amount is not a row it stopped listing (#1776).

The sync skipped such a row with a log line only, and the status said nothing. The check after the
pages then read the listing without it: a pending row that arrived so was missing from it, and was
replaced by a booking it is not, or hidden as no longer listed; a pending row whose booking arrived
so had no booking to replace it, and was hidden too. Now a row that could not be read counts as
listed, a listing with one is not taken as read in full, and the account's note counts the rows,
with no amount or name in it. (A pending row with nothing beside it that arrives unreadable is a
case of `test_every_bank_failure_through_the_sync`.)
"""

from __future__ import annotations

import copy
from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.services import sync_service
from tests.sync_harness import CHECKING, run_sync, wire_balance
from tests.test_import_no_duplicates import _eb, _visible

pytestmark = pytest.mark.asyncio

UID = CHECKING["uid"]


def _unreadable(row: dict) -> dict:
    row = copy.deepcopy(row)
    row["transaction_amount"]["amount"] = None
    return row


async def test_a_hold_whose_booking_arrives_unreadable_is_not_hidden(db_session: AsyncSession) -> None:
    day = (today_local() - timedelta(days=2)).isoformat()
    hold = _eb("hold", (day, "-86.20", "Hotel Krasnapolsky", None), status="PDNG")
    booked = _unreadable(_eb("booked", (day, "-86.20", "Hotel Krasnapolsky", None)))
    balances = {UID: wire_balance("100.00")}

    await run_sync(db_session, [CHECKING], balances, pages={UID: [[hold]]})
    assert [row.id for row in await _visible(db_session, UID)] == ["hold"]

    await run_sync(db_session, [CHECKING], balances, pages={UID: [[booked]]})

    assert [row.id for row in await _visible(db_session, UID)] == ["hold"], (
        "the hold was hidden for want of a booking the bank did send"
    )
    note = sync_service.get_sync_status().account_errors.get(UID, "")
    assert note.startswith("transactions_missing:") and "1 transaction" in note, note
    assert "86" not in note and "Krasnapolsky" not in note, note


async def test_a_hold_listed_unreadably_is_not_replaced_by_another_booking(db_session: AsyncSession) -> None:
    """The hold arrives without a readable amount beside the night the hotel booked before it, a
    booking that could replace it: listed, however unreadably, it is no candidate at all."""
    today = today_local()
    hold = _eb("hold", ((today - timedelta(days=1)).isoformat(), "-86.20", "Hotel Krasnapolsky", None),
               status="PDNG")
    night = _eb("night", ((today - timedelta(days=2)).isoformat(), "-86.20", "Hotel Krasnapolsky", None))
    balances = {UID: wire_balance("100.00")}

    await run_sync(db_session, [CHECKING], balances, pages={UID: [[hold, night]]})
    assert sorted(row.id for row in await _visible(db_session, UID)) == ["hold", "night"]

    await run_sync(db_session, [CHECKING], balances, pages={UID: [[_unreadable(hold), night]]})

    assert sorted(row.id for row in await _visible(db_session, UID)) == ["hold", "night"], (
        "the hold was taken for settled while the bank still listed it"
    )


async def test_a_row_without_an_amount_is_unreadable_not_a_zero(db_session: AsyncSession) -> None:
    """An amount the bank left out, `transaction_amount: {}` or no amount at all, was read as 0.0
    (#1776): a new row was written as a booking of nothing, and a stored one had its amount
    overwritten with zero. Both are rows without a readable amount now."""
    day = (today_local() - timedelta(days=2)).isoformat()
    hold = _eb("hold", (day, "-86.20", "Hotel Krasnapolsky", None), status="PDNG")
    balances = {UID: wire_balance("100.00")}
    await run_sync(db_session, [CHECKING], balances, pages={UID: [[hold]]})

    emptied = copy.deepcopy(hold)
    emptied["transaction_amount"] = {"currency": "EUR"}
    no_amount = _eb("fee", (day, "-1.00", "Bank", None))
    del no_amount["transaction_amount"]
    await run_sync(db_session, [CHECKING], balances, pages={UID: [[emptied, no_amount]]})

    rows = {row.id: row for row in await _visible(db_session, UID)}
    assert set(rows) == {"hold"}, "a row without an amount was written"
    assert rows["hold"].amount == pytest.approx(-86.20), "the stored amount was overwritten"
    note = sync_service.get_sync_status().account_errors.get(UID, "")
    assert note.startswith("transactions_missing:") and "2 transaction" in note, note


async def test_a_hold_sent_without_a_date_is_unreadable_not_gone(db_session: AsyncSession) -> None:
    """A row with no date the sync can file it on was skipped with a log line only (#1776): a
    pending row sent so was hidden as no longer listed, and the status said nothing."""
    today = today_local()
    hold = _eb("hold", ((today - timedelta(days=1)).isoformat(), "-86.20", "Hotel Krasnapolsky", None),
               status="PDNG")
    balances = {UID: wire_balance("100.00")}
    await run_sync(db_session, [CHECKING], balances, pages={UID: [[hold]]})

    undated = copy.deepcopy(hold)
    undated["booking_date"] = "not a date"
    del undated["value_date"]
    await run_sync(db_session, [CHECKING], balances, pages={UID: [[undated]]})

    assert [row.id for row in await _visible(db_session, UID)] == ["hold"], (
        "the hold was hidden while the bank still listed it"
    )
    note = sync_service.get_sync_status().account_errors.get(UID, "")
    assert note.startswith("transactions_missing:") and "1 transaction" in note, note
