"""A card payment the bank has not booked leaves the totals once the bank stops listing it (#1606).

WHAT THIS PINS. The check that recognised a pending card payment in its later booking
(`services/same_booking.py`) looked once, at the bookings of the one sync that brought them, within
two cents, and never at a pending row the bank simply stopped listing. Every row it missed stayed
for good as a payment of its own, in spending, the budgets and safe-to-spend. One test per failure
input, each through the real sync:

  (a) a pending amount that books a little higher: a tip, a payment abroad;
  (b) a pending row the bank listed beside its booking, and dropped a sync later;
  (c) a reservation booked for far less: a fuel station;
  (d) a payment the bank rejected or cancelled;
  (e) a hold the bank stopped listing, pending or on hold.

Then the edges the fix brings with it: one booking replaces one pending row across syncs; a row
the reader edited is still listed; a row the sync hid comes back when the bank lists it again, and
one the reader put back stays; a listing cut at a cap hides nothing for being missing; a hold older
than the overlap is still asked about; and the reload of one account reads the rows it just wrote.
"""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.models.transaction import Transaction
from app.services import sync_service
from tests.test_import_no_duplicates import Booking, _eb, _rows, _sync, _visible

pytestmark = pytest.mark.asyncio


async def _spent(db: AsyncSession, account_id: str) -> float:
    """What the visible rows spent: the figure every total reads."""
    return sum(-row.amount for row in await _visible(db, account_id) if row.amount < 0)


# ── one test per failure input ───────────────────────────────────────────────────────────────────


async def test_a_pending_amount_that_books_a_little_higher_is_replaced_by_its_booking(
    db_session: AsyncSession,
) -> None:
    """(a) EUR 45.12 pending at a hotel books two days later as EUR 45.37 under a new id: a tip, a
    payment abroad at that day's rate. Outside the two-cent band the pending row stayed beside its
    booking, EUR 90.49 of spending; within a fifth of the amount the booking now replaces it."""
    uid, iban = "acc-1606-drift", "NL01TEST0016060101"
    await _sync(db_session, uid, iban, [_eb("p-1", ("2026-05-20", "-45.12", "Hotel X", None), status="PDNG")])
    await _sync(db_session, uid, iban, [_eb("b-1", ("2026-05-22", "-45.37", "Hotel X", None))])
    rows = {row.id: row for row in await _rows(db_session, uid)}
    assert rows["p-1"].duplicate_of_id == "b-1", "hidden behind the booking that replaced it"
    assert await _spent(db_session, uid) == pytest.approx(45.37)


async def test_a_pending_row_listed_beside_its_booking_goes_when_the_bank_drops_it(
    db_session: AsyncSession,
) -> None:
    """(b) The bank lists the booking one sync before it drops the pending row. The check compared a
    pending row only with the bookings of the sync that dropped it, which here brought nothing new,
    so both stayed: EUR 19.98 for one EUR 9.99 payment. It now compares with every booking."""
    uid, iban = "acc-1606-beside", "NL01TEST0016060201"
    shop: Booking = ("2026-05-20", "-9.99", "Bol.com", None)
    await _sync(db_session, uid, iban, [_eb("p-1", shop, status="PDNG")])
    await _sync(db_session, uid, iban, [_eb("b-1", shop, day="2026-05-21"), _eb("p-1", shop, status="PDNG")])
    assert len(await _visible(db_session, uid)) == 2, "both listed: the bank still holds both"
    await _sync(db_session, uid, iban, [_eb("b-1", shop, day="2026-05-21")])
    rows = {row.id: row for row in await _rows(db_session, uid)}
    assert rows["p-1"].duplicate_of_id == "b-1", "replaced by a booking an earlier sync brought"
    assert await _spent(db_session, uid) == pytest.approx(9.99)


async def test_a_reservation_booked_for_far_less_counts_once(db_session: AsyncSession) -> None:
    """(c) A fuel station reserves EUR 100 and books EUR 63.40 under a new id: no band a booking
    drifts by covers that, so nothing replaces the reservation. But the bank no longer lists it,
    and it goes, as its own survivor. It used to count beside the booking: EUR 163.40."""
    uid, iban = "acc-1606-fuel", "NL01TEST0016060301"
    fuel = _eb("b-2", ("2026-05-21", "-63.40", "Shell", None))
    await _sync(db_session, uid, iban, [_eb("p-1", ("2026-05-20", "-100.00", "Shell", None), status="PDNG")])
    await _sync(db_session, uid, iban, [fuel])
    await _sync(db_session, uid, iban, [fuel])
    rows = {row.id: row for row in await _rows(db_session, uid)}
    assert rows["p-1"].duplicate_of_id == "p-1", "hidden as its own survivor, reversibly"
    payload = rows["p-1"].raw_payload or {}
    assert payload["_balance_sync_context"]["hidden_by_sync"] == "lapsed", "and says the sync did it"
    assert await _spent(db_session, uid) == pytest.approx(63.40)


async def test_a_payment_the_bank_rejected_or_cancelled_is_not_counted(db_session: AsyncSession) -> None:
    """(d) A payment the bank did not carry out is not a transaction, and a rejected row was stored
    as spending. Now it is not written; a pending row the bank then lists as cancelled goes, and so
    does a rejected row an earlier version stored, once the bank lists it again."""
    uid, iban = "acc-1606-refused", "NL01TEST0016060401"
    energy: Booking = ("2026-05-20", "-45.00", "Energie BV", None)
    shop: Booking = ("2026-05-20", "-19.95", "Webwinkel", None)
    await _sync(db_session, uid, iban, [_eb("r-1", energy, status="RJCT"), _eb("c-1", shop, status="PDNG")])
    assert [row.id for row in await _rows(db_session, uid)] == ["c-1"], "the rejected one is not written"

    db_session.add(
        Transaction(
            id="r-old", account_id=uid, booking_date=date(2026, 5, 21), amount=-45.0, currency="EUR",
            counterparty_name="Energie BV", description="Energie BV", raw_payload={"status": "RJCT"},
            is_manual_override=False, is_internal_transfer=False,
        )
    )
    await db_session.commit()
    await _sync(
        db_session,
        uid,
        iban,
        [
            _eb("r-1", energy, status="RJCT"),
            _eb("c-1", shop, status="CNCL"),
            _eb("r-old", energy, status="RJCT", day="2026-05-21"),
        ],
    )
    assert await _visible(db_session, uid) == []
    assert sorted(row.id for row in await _rows(db_session, uid)) == ["c-1", "r-old"], "hidden, not deleted"


@pytest.mark.parametrize("status", ["PDNG", "HOLD"])
async def test_a_hold_the_bank_stops_listing_leaves_the_totals(db_session: AsyncSession, status: str) -> None:
    """(e) A hotel holds EUR 150 and releases it: the bank stops listing the row and never books
    it. The check ran only when a booking arrived, so the hold stayed for good, and a row on HOLD
    was not even taken for unbooked. Either goes now, once the bank no longer lists it."""
    uid = f"acc-1606-hold-{status.lower()}"
    iban = {"PDNG": "NL01TEST0016060501", "HOLD": "NL01TEST0016060502"}[status]
    await _sync(db_session, uid, iban, [_eb("h-1", ("2026-05-20", "-150.00", "Hotel X", None), status=status)])
    assert len(await _visible(db_session, uid)) == 1
    await _sync(db_session, uid, iban)  # an empty listing: the bank shows nothing any more
    assert await _visible(db_session, uid) == []


# ── the edges the fix brings with it ────────────────────────────────────────────────────────────


async def test_a_booking_replaces_one_pending_row_across_syncs(db_session: AsyncSession) -> None:
    """One to one holds across syncs. Two pending payments alike, one booked: the booking replaced
    the first in one sync, so when the bank drops the second a sync later, that booking is taken and
    the second goes as its own survivor, not behind a booking that stands for another payment."""
    uid, iban = "acc-1606-one-to-one", "NL01TEST0016060202"
    shop: Booking = ("2026-05-20", "-9.99", "Bol.com", None)
    await _sync(db_session, uid, iban, [_eb("p-1", shop, status="PDNG"), _eb("p-2", shop, status="PDNG")])
    await _sync(db_session, uid, iban, [_eb("b-1", shop, day="2026-05-21"), _eb("p-2", shop, status="PDNG")])
    await _sync(db_session, uid, iban, [_eb("b-1", shop, day="2026-05-21")])
    rows = {row.id: row for row in await _rows(db_session, uid)}
    assert (rows["p-1"].duplicate_of_id, rows["p-2"].duplicate_of_id) == ("b-1", "p-2")


async def test_a_pending_row_the_reader_edited_is_still_listed(db_session: AsyncSession) -> None:
    """The sync skips a row the reader edited, so it was never noted as listed. With a row the bank
    stops listing now hidden, that would hide a payment the bank still shows: it counts as listed."""
    uid, iban = "acc-1606-edited", "NL01TEST0016060601"
    coffee = _eb("p-1", ("2026-05-20", "-4.20", "Coffee Shop", None), status="PDNG")
    await _sync(db_session, uid, iban, [coffee])
    edited = await db_session.get(Transaction, "p-1")
    assert edited is not None
    edited.is_manual_override = True
    await db_session.commit()
    await _sync(db_session, uid, iban, [coffee])
    assert [row.id for row in await _visible(db_session, uid)] == ["p-1"]


async def test_a_row_the_sync_hid_comes_back_when_listed_again_and_one_put_back_stays(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A bank can leave a row out of one listing and show it again in the next: the row the sync
    hid stands again. A row the reader put back after the sync hid it is theirs and stays; a row the
    reader hid by hand stays hidden when the bank lists it again (#1234)."""
    uid, iban = "acc-1606-back", "NL01TEST0016060701"
    hold = _eb("h-1", ("2026-05-20", "-150.00", "Hotel X", None), status="PDNG")
    await _sync(db_session, uid, iban, [hold])
    await _sync(db_session, uid, iban)
    assert await _visible(db_session, uid) == []
    await _sync(db_session, uid, iban, [hold])
    assert [row.id for row in await _visible(db_session, uid)] == ["h-1"], "listed again: back"

    await _sync(db_session, uid, iban)
    put_back = await client.post("/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": ["h-1"]})
    assert put_back.status_code == 200, put_back.text
    await _sync(db_session, uid, iban)
    assert [row.id for row in await _visible(db_session, uid)] == ["h-1"], "put back: the reader's"

    bread = _eb("b-1", ("2026-05-21", "-3.10", "Bakker Jansen", None))
    await _sync(db_session, uid, iban, [bread])
    hidden = await client.post("/api/v1/transactions/b-1/hide")
    assert hidden.status_code == 200, hidden.text
    await _sync(db_session, uid, iban, [bread])
    assert [row.id for row in await _visible(db_session, uid)] == ["h-1"], "hidden by hand: stays"


async def test_a_listing_cut_at_a_cap_hides_nothing_for_being_missing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sync that stops at a cap has not read every page: a pending row missing from what it read
    may sit on a page it never fetched. It stays until a listing read in full leaves it out."""
    uid, iban = "acc-1606-cut", "NL01TEST0016060801"
    hold = _eb("h-1", ("2026-05-20", "-150.00", "Hotel X", None), status="PDNG")
    bread = _eb("b-1", ("2026-05-21", "-3.10", "Bakker Jansen", None))
    await _sync(db_session, uid, iban, [hold])
    monkeypatch.setattr(sync_service, "_MAX_BUFFERED_TRANSACTIONS", 1)
    await _sync(db_session, uid, iban, [bread], [hold])  # stops after the first page
    assert [row.id for row in await _visible(db_session, uid)] == ["h-1", "b-1"]


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_a_hold_older_than_the_overlap_is_still_asked_about(db_session: AsyncSession) -> None:
    """A hotel holds EUR 200 for weeks, and newer bookings move the window a sync asks for (the
    latest booking minus the overlap) past the hold's day. The bank dropping it then went unseen for
    good. The window now reaches back to the oldest row the bank has not booked."""
    uid, iban = "acc-1606-long-hold", "NL01TEST0016060901"
    hold = _eb("h-1", ("2026-05-26", "-200.00", "Hotel X", None), status="HOLD")
    bread = _eb("b-1", ("2026-06-13", "-3.10", "Bakker Jansen", None))
    await _sync(db_session, uid, iban, [hold])
    await _sync(db_session, uid, iban, [hold, bread])
    assert len(await _visible(db_session, uid)) == 2, "still listed: still held"
    await _sync(db_session, uid, iban, [bread])
    assert [row.id for row in await _visible(db_session, uid)] == ["b-1"]


async def test_a_reload_replaces_a_pending_row_by_the_booking_it_brings(
    db_session: AsyncSession,
) -> None:
    """The reload of one account runs the same check, and now it reads the rows the reload wrote.
    It ran before they were flushed, so a booking the reload brought could not replace the pending
    row: that row was hidden on its own, and the note the reader gave it stayed behind with it."""
    uid, iban = "acc-1606-reload", "NL01TEST0016061001"
    db_session.add(EnableBankingSession(session_id="s-1606", authorized=True, closed=False))
    db_session.add(EnableBankingSessionAccount(session_id="s-1606", uid=uid, account_id=uid, iban=iban))
    db_session.add(Account(id=uid, iban=iban, name="Betaalrekening", balance=0.0, currency="EUR", is_manual=False))
    await db_session.commit()

    async def reload(page: list[dict]) -> None:
        client = AsyncMock()
        client.get_balances.return_value = []
        client.get_transactions.return_value = page
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=None)
        sync_service._is_syncing = False
        with patch("app.services.sync_service.EnableBankingClient", return_value=client):
            await sync_service.force_sync_account(
                db_session, session_id="s-1606", account_uid=uid, from_date=date(2026, 5, 1)
            )

    await reload([_eb("p-1", ("2026-05-20", "-45.12", "Hotel X", None), status="PDNG")])
    pending = await db_session.get(Transaction, "p-1")
    assert pending is not None
    pending.notes = "Weekend in Lyon"
    await db_session.commit()
    await reload([_eb("b-1", ("2026-05-22", "-45.37", "Hotel X", None))])
    rows = {row.id: row for row in await _rows(db_session, uid)}
    assert rows["p-1"].duplicate_of_id == "b-1", "replaced by the booking the reload brought"
    assert rows["b-1"].notes == "Weekend in Lyon", "and the reader's note went with it"
