"""A bank that refuses the window asked of it leaves a gap, and the sync says so (#1711).

WHAT THIS PINS. Many banks list only the last 90 days without a fresh authorisation and answer a
wider window with 422 WRONG_TRANSACTIONS_PERIOD. The client then asks again from 89 days back, and
used to do so silently: the sync still took the listing for one of the whole window it had asked
about, so a pending row dated before the shortened window, absent from a listing that never covered
its day, was hidden as "no longer listed". And the next run starts at the latest booking minus the
overlap, so the bookings before the shortened window never arrive, with nothing to say they are
missing. The shortening now goes through `on_truncation` with its own reason: the listing counts
from the shortened day and is not read in full, and the account carries a note about the gap.

The bank is a fake transport behind the REAL client (`httpx.MockTransport`), so the 422 travels the
same path it does on the wire. Nothing reaches the network.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.models.transaction import Transaction
from app.services import sync_service
from app.services.enable_banking import EnableBankingClient
from app.services.same_booking import HIDDEN_BY_SYNC_KEY
from tests.sync_harness import wire_balance
from tests.test_import_no_duplicates import _eb, _rows

pytestmark = pytest.mark.asyncio

UID = "acc-1711-gap"
ACCOUNT = {
    "uid": UID,
    "id": UID,
    "name": "Betaalrekening",
    "currency": "EUR",
    "cash_account_type": "CACC",
    "account_id": {"iban": "NL01TEST0017110001"},
}
REFUSED = {
    "code": 422,
    "message": "Wrong transactions period requested",
    "error": "WRONG_TRANSACTIONS_PERIOD",
}


class _Bank:
    """One bank on the wire: the pages it lists, and whether it still lists more than 90 days."""

    def __init__(self) -> None:
        self.listing: list[dict] = []
        self.refuses_older_than_90_days = False
        self.asked_from: list[date] = []

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/sessions/"):
            return httpx.Response(
                200, json={"accounts": [ACCOUNT], "access": {"valid_until": "2099-11-15T00:00:00Z"}}
            )
        if path == f"/accounts/{UID}/balances":
            return httpx.Response(200, json={"balances": wire_balance("100.00")})
        if path == f"/accounts/{UID}/transactions":
            asked = date.fromisoformat(request.url.params["date_from"])
            self.asked_from.append(asked)
            if self.refuses_older_than_90_days and (today_local() - asked).days > 90:
                return httpx.Response(422, json=REFUSED)
            listed = [row for row in self.listing if date.fromisoformat(row["booking_date"]) >= asked]
            return httpx.Response(200, json={"transactions": listed})
        return httpx.Response(404, json={"code": "NOT_FOUND"})


def _client_for(bank: _Bank) -> type[EnableBankingClient]:
    class _ClientOverTheFakeBank(EnableBankingClient):
        """The real client, its HTTP handed to the fake bank: no certificate, no network."""

        def __init__(self) -> None:
            self._base_url = "https://api.enablebanking.test"
            self._app_id = "app-1711"
            self._private_key = b""
            self._client = None

        def _headers(self) -> dict[str, str]:
            return {"Accept": "application/json"}

        async def __aenter__(self) -> EnableBankingClient:
            self._client = httpx.AsyncClient(
                base_url=self._base_url, transport=httpx.MockTransport(bank.answer)
            )
            return self

    return _ClientOverTheFakeBank


async def _sync(db: AsyncSession, bank: _Bank) -> sync_service.SyncStatus:
    session_fixture = {
        "session_id": "session-1711",
        "access": {"valid_until": "2099-11-15T00:00:00Z"},
        "accounts": [ACCOUNT],
    }
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=[session_fixture])),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", _client_for(bank)),
    ):
        return await sync_service.sync_all_accounts(db)


async def _linked_for_a_reload(db: AsyncSession) -> None:
    """The session rows the reload on the row menu looks the account up by."""
    db.add(EnableBankingSession(session_id="session-1711", authorized=True, closed=False))
    db.add(
        EnableBankingSessionAccount(
            session_id="session-1711", uid=UID, account_id=UID, iban=ACCOUNT["account_id"]["iban"]
        )
    )
    await db.commit()


async def test_a_window_the_bank_refuses_is_a_gap_the_sync_notes_and_hides_nothing_in(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    today = today_local()
    old_booking = _eb("b-old", ((today - timedelta(days=120)).isoformat(), "-12.00", "Bakker Jansen", None))
    hold_in_the_gap = _eb(
        "p-gap", ((today - timedelta(days=110)).isoformat(), "-40.00", "Hotel X", None), status="PDNG"
    )
    recent = _eb("b-new", ((today - timedelta(days=5)).isoformat(), "-3.10", "Kiosk", None))

    # The first run, on a fresh authorisation: the bank lists the whole window.
    bank = _Bank()
    bank.listing = [old_booking, hold_in_the_gap]
    await _sync(db_session, bank)
    assert {row.id for row in await _rows(db_session, UID)} == {"b-old", "p-gap"}

    # Months later the bank lists 90 days at most. The run asks from the latest row minus the
    # overlap, more than 90 days back, is refused, and asks again from 89 days back.
    bank.listing = [old_booking, hold_in_the_gap, recent]
    bank.refuses_older_than_90_days = True
    bank.asked_from.clear()
    reconciled_with: list[dict[str, Any]] = []
    real_reconcile = sync_service.reconcile_sync_arrivals

    async def _recorded(*args: Any, **kwargs: Any) -> Any:
        reconciled_with.append(kwargs)
        return await real_reconcile(*args, **kwargs)

    monkeypatch.setattr(sync_service, "reconcile_sync_arrivals", _recorded)
    status = await _sync(db_session, bank)

    shortened = today - timedelta(days=89)
    assert bank.asked_from[-1] == shortened, "the client asked again from the shortened day"
    assert (today - bank.asked_from[0]).days > 90, "the first ask reached further back"
    assert [(call["asked_from"], call["listed_in_full"]) for call in reconciled_with] == [
        (shortened, False)
    ], "the listing counts from the shortened day, and was not read in full"

    note = status.account_errors.get(UID, "")
    # Not `incomplete_sync`, whose headline says "retried next run" (#1776): nothing asks again.
    assert note.startswith("transactions_missing:"), note
    assert "gap" in note and shortened.isoformat() in note, note

    rows = {row.id: row for row in await _rows(db_session, UID)}
    assert set(rows) == {"b-old", "p-gap", "b-new"}
    gap_row = rows["p-gap"]
    assert gap_row.duplicate_of_id is None, "a row in the gap was never asked about: it stays"
    assert HIDDEN_BY_SYNC_KEY not in (gap_row.raw_payload or {}).get("_balance_sync_context", {})


async def test_a_reload_whose_window_the_bank_refuses_notes_the_same_gap(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reload on the row menu (`force_sync_account`) reads the bank through `get_transactions`,
    which handed no `on_truncation` on (#1776): the client shortened the window there too, the
    reload reconciled from the day it had asked about, and the hold in the gap was hidden as no
    longer listed, with nothing in the status. It now reports the shortening as the sync does."""
    today = today_local()
    hold_in_the_gap = _eb(
        "p-gap", ((today - timedelta(days=110)).isoformat(), "-40.00", "Hotel X", None), status="PDNG"
    )
    recent = _eb("b-new", ((today - timedelta(days=5)).isoformat(), "-3.10", "Kiosk", None))

    bank = _Bank()
    bank.listing = [hold_in_the_gap, recent]
    await _sync(db_session, bank)
    await _linked_for_a_reload(db_session)

    bank.refuses_older_than_90_days = True
    bank.asked_from.clear()
    reconciled_with: list[dict[str, Any]] = []
    real_reconcile = sync_service.reconcile_sync_arrivals

    async def _recorded(*args: Any, **kwargs: Any) -> Any:
        reconciled_with.append(kwargs)
        return await real_reconcile(*args, **kwargs)

    monkeypatch.setattr(sync_service, "reconcile_sync_arrivals", _recorded)
    asked_from = today - timedelta(days=120)
    with patch("app.services.sync_service.EnableBankingClient", _client_for(bank)):
        await sync_service.force_sync_account(
            db_session, session_id="session-1711", account_uid=UID, from_date=asked_from
        )

    shortened = today - timedelta(days=89)
    assert bank.asked_from == [asked_from, shortened]
    assert [(call["asked_from"], call.get("listed_in_full", True)) for call in reconciled_with] == [
        (shortened, False)
    ], "the reload counts from the shortened day, and did not read the window in full"
    note = sync_service.get_sync_status().account_errors.get(UID, "")
    assert note.startswith("transactions_missing:"), note
    assert "gap" in note and shortened.isoformat() in note, note
    gap_row = {row.id: row for row in await _rows(db_session, UID)}["p-gap"]
    assert gap_row.duplicate_of_id is None, "a row in the gap was never asked about: it stays"


async def test_a_reset_whose_window_the_bank_refuses_deletes_nothing_it_cannot_fetch_again(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """Full reset + reload (`clear`) deleted the bank's rows from the day it asked about, and the
    bank, refusing that window, sent them back only from 89 days ago: the rows in between were gone
    (#1776, against #1706's "a reset deletes only what the bank sends again"). The reload now lists
    first and deletes from the day the listing really starts, after the copy of the database."""
    today = today_local()
    in_the_gap = _eb("b-gap", ((today - timedelta(days=100)).isoformat(), "-40.00", "Hotel X", None))
    recent = _eb("b-new", ((today - timedelta(days=5)).isoformat(), "-3.10", "Kiosk", None))

    bank = _Bank()
    bank.listing = [in_the_gap, recent]
    await _sync(db_session, bank)
    await _linked_for_a_reload(db_session)
    await db_session.execute(
        update(Transaction).where(Transaction.account_id == UID).values(notes="kept")
    )
    await db_session.commit()

    bank.refuses_older_than_90_days = True
    copies: list[str] = []

    def _copy(tag: str, database_url: str | None = None) -> Path:
        copies.append(tag)
        return tmp_path / "copy.bak"

    with (
        patch("app.services.sync_service.EnableBankingClient", _client_for(bank)),
        patch("app.services.sync_service.copy_database_aside", side_effect=_copy),
    ):
        await sync_service.force_sync_account(
            db_session, session_id="session-1711", account_uid=UID,
            from_date=today - timedelta(days=110), clear=True,
        )

    shortened = today - timedelta(days=89)
    assert copies == ["pre-account-reset"], "one copy of the database, before the delete"
    rows = {row.id: row for row in await _rows(db_session, UID)}
    assert "b-gap" in set(rows), "a row the bank no longer sends was deleted by the reset"
    assert rows["b-gap"].notes == "kept", "a row before the listed window is not touched"
    assert rows["b-new"].notes is None, "a row the bank sent again was deleted and delivered fresh"
    note = sync_service.get_sync_status().account_errors.get(UID, "")
    assert note.startswith("transactions_missing:") and shortened.isoformat() in note, note
