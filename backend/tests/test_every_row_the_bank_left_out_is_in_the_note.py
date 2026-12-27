"""Every row the bank sent and the sync could not write is in the account's note (#1972).

A row without an id was skipped with a log line only: the status said nothing of it, and the
listing it came on was taken as read in full, so a pending row whose booking arrived without an id
was hidden as no longer listed. And the note held one thing: the gap a refused window left pushed
the count of unreadable rows out of it. Now a row without an id counts as a row the listing left
out, as an unreadable one does (#1776), and the gap and the rows share the one note.
"""

from __future__ import annotations

import copy
from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.services import sync_service
from tests.sync_harness import CHECKING, run_sync, wire_balance
from tests.test_a_refused_window_is_a_gap_in_the_history import UID as GAP_UID
from tests.test_a_refused_window_is_a_gap_in_the_history import (
    _Bank,
    _client_for,
    _linked_for_a_reload,
)
from tests.test_a_refused_window_is_a_gap_in_the_history import _sync as _sync_over_the_wire
from tests.test_import_no_duplicates import _eb, _visible

pytestmark = pytest.mark.asyncio

UID = CHECKING["uid"]


def _without_id(row: dict) -> dict:
    row = copy.deepcopy(row)
    del row["entry_reference"]
    return row


def _unreadable(row: dict) -> dict:
    row = copy.deepcopy(row)
    row["transaction_amount"]["amount"] = None
    return row


async def test_a_row_without_an_id_is_counted_in_the_note(db_session: AsyncSession) -> None:
    day = (today_local() - timedelta(days=2)).isoformat()
    kept = _eb("kept", (day, "-3.10", "Kiosk", None))
    nameless = _without_id(_eb("x", (day, "-86.20", "Hotel Krasnapolsky", None)))

    await run_sync(db_session, [CHECKING], {UID: wire_balance("100.00")}, pages={UID: [[kept, nameless]]})

    assert [row.id for row in await _visible(db_session, UID)] == ["kept"]
    note = sync_service.get_sync_status().account_errors.get(UID, "")
    assert note.startswith("transactions_missing:"), note
    assert "1 transaction(s) without an id" in note, note
    assert "readable amount" not in note, "a row with an id and an amount is not counted as unreadable"
    assert "86" not in note and "Krasnapolsky" not in note, note


async def test_a_hold_whose_booking_arrives_without_an_id_is_not_hidden(db_session: AsyncSession) -> None:
    day = (today_local() - timedelta(days=2)).isoformat()
    hold = _eb("hold", (day, "-86.20", "Hotel Krasnapolsky", None), status="PDNG")
    booked = _without_id(_eb("booked", (day, "-86.20", "Hotel Krasnapolsky", None)))
    balances = {UID: wire_balance("100.00")}

    await run_sync(db_session, [CHECKING], balances, pages={UID: [[hold]]})
    await run_sync(db_session, [CHECKING], balances, pages={UID: [[booked]]})

    assert [row.id for row in await _visible(db_session, UID)] == ["hold"], (
        "the hold was hidden for want of a booking the bank did send"
    )


async def test_the_unreadable_rows_and_the_rows_without_an_id_are_both_counted(db_session: AsyncSession) -> None:
    day = (today_local() - timedelta(days=2)).isoformat()
    rows = [
        _unreadable(_eb("u-1", (day, "-1.00", "A", None))),
        _without_id(_eb("x", (day, "-2.00", "B", None))),
        _without_id(_eb("y", (day, "-3.00", "C", None))),
    ]

    await run_sync(db_session, [CHECKING], {UID: wire_balance("100.00")}, pages={UID: [rows]})

    note = sync_service.get_sync_status().account_errors.get(UID, "")
    assert note == (
        "transactions_missing: the bank sent 1 transaction(s) without a readable amount or date and "
        "2 transaction(s) without an id; they were not written."
    ), note


async def test_the_gap_and_the_rows_left_out_share_the_note(db_session: AsyncSession) -> None:
    """The bank refuses the window and lists from 89 days back, and on that listing are a row
    without a readable amount and one without an id: the note names the gap AND both rows."""
    today = today_local()
    old = _eb("b-old", ((today - timedelta(days=120)).isoformat(), "-12.00", "Bakker Jansen", None))
    recent_day = (today - timedelta(days=5)).isoformat()
    bank = _Bank()
    bank.listing = [old]
    await _sync_over_the_wire(db_session, bank)

    bank.listing = [
        old,
        _unreadable(_eb("u-1", (recent_day, "-1.00", "A", None))),
        _without_id(_eb("x", (recent_day, "-2.00", "B", None))),
    ]
    bank.refuses_older_than_90_days = True
    status = await _sync_over_the_wire(db_session, bank)

    shortened = today - timedelta(days=89)
    note = status.account_errors.get(GAP_UID, "")
    assert note.startswith("transactions_missing:"), note
    assert "gap" in note and shortened.isoformat() in note, note
    assert "1 transaction(s) without a readable amount or date" in note, note
    assert "1 transaction(s) without an id" in note, note


async def test_a_reload_counts_the_rows_without_an_id_beside_the_gap(db_session: AsyncSession) -> None:
    """The reload on the row menu (`force_sync_account`) writes the same note."""
    today = today_local()
    recent_day = (today - timedelta(days=5)).isoformat()
    bank = _Bank()
    bank.listing = [_eb("b-new", (recent_day, "-3.10", "Kiosk", None))]
    await _sync_over_the_wire(db_session, bank)
    await _linked_for_a_reload(db_session)

    bank.listing.append(_without_id(_eb("x", (recent_day, "-2.00", "B", None))))
    bank.refuses_older_than_90_days = True
    with patch("app.services.sync_service.EnableBankingClient", _client_for(bank)):
        await sync_service.force_sync_account(
            db_session, session_id="session-1711", account_uid=GAP_UID, from_date=today - timedelta(days=120)
        )

    note = sync_service.get_sync_status().account_errors.get(GAP_UID, "")
    assert note.startswith("transactions_missing:"), note
    assert "gap" in note and (today - timedelta(days=89)).isoformat() in note, note
    assert "1 transaction(s) without an id" in note, note
