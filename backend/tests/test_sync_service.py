"""A window the bank refused stays noted until a listing fetches its gap (#1988).

WHAT THIS PINS. A bank that lists only the last 90 days refuses a wider window; the client asks
again from 89 days back, and the account's note names the gap (#1711). The note lived in process
memory only. The next run starts at the latest booking minus the overlap and asks nothing of the
gap, and every run, a reload of one account included, starts by clearing the notes, so the note was
gone after the next run and after a restart while the gap stayed. The gap is now stored per account
and noted again by every run and at the start, until a listing read in full from the gap's first
day fetches it.

The bank is a fake transport behind the REAL client (`httpx.MockTransport`), as in
`test_a_refused_window_is_a_gap_in_the_history.py`. Nothing reaches the network.
"""

from __future__ import annotations

import ast
import inspect
import json
from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.main as main
from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.services import sync_service
from app.services.enable_banking import EnableBankingClient
from tests.conftest import TestAsyncSessionLocal
from tests.sync_harness import wire_balance
from tests.test_import_no_duplicates import _eb

pytestmark = pytest.mark.asyncio

A = "acc-1988-a"
B = "acc-1988-b"
IBANS = {A: "NL01TEST0019880001", B: "NL01TEST0019880002"}
SESSION = "session-1988"
REFUSED = {"code": 422, "message": "Wrong transactions period requested", "error": "WRONG_TRANSACTIONS_PERIOD"}


def _entry(uid: str, iban: str) -> dict:
    return {
        "uid": uid,
        "id": uid,
        "name": f"Rekening {iban[-4:]}",
        "currency": "EUR",
        "cash_account_type": "CACC",
        "account_id": {"iban": iban},
    }


class _Bank:
    """The bank on the wire: what it lists per account uid, and whether it refuses more than 90 days."""

    def __init__(self, *uids: str) -> None:
        self.entries = [_entry(uid, IBANS[uid]) for uid in uids]
        self.listing: dict[str, list[dict]] = {uid: [] for uid in uids}
        self.refuses_older_than_90_days = False
        # Never stops paging: the client stops at its page cap.
        self.endless = False
        self.refuses_balance = False
        self.asked: list[tuple[str, date]] = []

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/sessions/"):
            return httpx.Response(
                200, json={"accounts": self.entries, "access": {"valid_until": "2099-11-15T00:00:00Z"}}
            )
        uid = path.split("/")[2] if path.startswith("/accounts/") else ""
        if path == f"/accounts/{uid}/balances" and uid in self.listing:
            if self.refuses_balance:
                return httpx.Response(400, json={"code": 400, "message": "Refused", "error": "ASPSP_ERROR"})
            return httpx.Response(200, json={"balances": wire_balance("100.00")})
        if path == f"/accounts/{uid}/transactions" and uid in self.listing:
            asked = date.fromisoformat(request.url.params["date_from"])
            self.asked.append((uid, asked))
            if self.refuses_older_than_90_days and (today_local() - asked).days > 90:
                return httpx.Response(422, json=REFUSED)
            listed = [row for row in self.listing[uid] if date.fromisoformat(row["booking_date"]) >= asked]
            more = {"continuation_key": "more"} if self.endless else {}
            return httpx.Response(200, json={"transactions": listed, **more})
        return httpx.Response(404, json={"code": "NOT_FOUND"})


def _client_for(bank: _Bank) -> type[EnableBankingClient]:
    class _ClientOverTheFakeBank(EnableBankingClient):
        """The real client, its HTTP handed to the fake bank: no certificate, no network."""

        def __init__(self) -> None:
            self._base_url = "https://api.enablebanking.test"
            self._app_id = "app-1988"
            self._private_key = b""
            self._client = None

        def _headers(self) -> dict[str, str]:
            return {"Accept": "application/json"}

        async def __aenter__(self) -> EnableBankingClient:
            self._client = httpx.AsyncClient(base_url=self._base_url, transport=httpx.MockTransport(bank.answer))
            return self

    return _ClientOverTheFakeBank


async def _sync(db: AsyncSession, bank: _Bank, session_id: str = SESSION) -> sync_service.SyncStatus:
    stored = {"session_id": session_id, "access": {"valid_until": "2099-11-15T00:00:00Z"}, "accounts": bank.entries}
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=[stored])),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", _client_for(bank)),
    ):
        return await sync_service.sync_all_accounts(db)


async def _reload(db: AsyncSession, bank: _Bank, uid: str, from_date: date) -> None:
    """The reload on the row menu, from `from_date`: the one way to ask a bank for an older window."""
    if await db.get(EnableBankingSession, SESSION) is None:
        db.add(EnableBankingSession(session_id=SESSION, authorized=True, closed=False))
        for entry in bank.entries:
            db.add(
                EnableBankingSessionAccount(
                    session_id=SESSION, uid=entry["uid"], account_id=entry["uid"], iban=entry["account_id"]["iban"]
                )
            )
        await db.commit()
    with patch("app.services.sync_service.EnableBankingClient", _client_for(bank)):
        await sync_service.force_sync_account(db, session_id=SESSION, account_uid=uid, from_date=from_date)


def _note(uid: str) -> str:
    return sync_service.get_sync_status().account_errors.get(uid, "")


async def _a_refused_window(db: AsyncSession, bank: _Bank) -> tuple[date, str]:
    """The first run lists the whole history; a later one is refused its window and lists from 89
    days back. Returns the first day of the gap and the note that run wrote."""
    today = today_local()
    bank.listing[A] = [_eb("b-old", ((today - timedelta(days=120)).isoformat(), "-12.00", "Bakker Jansen", None))]
    await _sync(db, bank)
    bank.listing[A].append(_eb("b-new", ((today - timedelta(days=5)).isoformat(), "-3.10", "Kiosk", None)))
    bank.refuses_older_than_90_days = True
    bank.asked.clear()
    status = await _sync(db, bank)
    gap_from = next(asked for uid, asked in bank.asked if uid == A)
    note = status.account_errors.get(A, "")
    shortened = today - timedelta(days=89)
    assert note.startswith("transactions_missing:"), note
    assert f"from {gap_from}" in note and f"from {shortened} only" in note, note
    return gap_from, note


async def test_the_gap_is_still_noted_after_the_next_run(db_session: AsyncSession) -> None:
    bank = _Bank(A)
    _, note = await _a_refused_window(db_session, bank)

    bank.asked.clear()
    status = await _sync(db_session, bank)

    assert bank.asked and all((today_local() - asked).days < 90 for _, asked in bank.asked), (
        "the next run asks from the latest booking and nothing of the gap"
    )
    assert status.account_errors.get(A) == note, "the next run wiped the note while the gap stayed"


async def test_the_gap_is_still_noted_after_a_restart(db_session: AsyncSession) -> None:
    bank = _Bank(A)
    _, note = await _a_refused_window(db_session, bank)

    # A restart: the process memory is gone, and the run opens a database session of its own.
    sync_service._account_errors.clear()
    async with TestAsyncSessionLocal() as fresh:
        status = await _sync(fresh, bank)
        assert status.account_errors.get(A) == note, "the restart wiped the note while the gap stayed"
        stored = await fresh.get(AppSetting, sync_service.LISTING_GAPS_KEY)
        assert stored is not None and A in json.loads(stored.value), "the gap is stored, not only in memory"


async def test_the_start_notes_the_gap_before_any_run(db_session: AsyncSession, own_session: None) -> None:
    """Between a restart and its first run (up to the sync interval) the status said nothing."""
    bank = _Bank(A)
    _, note = await _a_refused_window(db_session, bank)
    stored = await db_session.get(AppSetting, sync_service.LISTING_GAPS_KEY)
    assert stored is not None
    gaps = json.loads(stored.value)
    # An account deleted since, and one turned into a hand-kept account, are not the sync's to note.
    stored.value = json.dumps(gaps | {"acc-1988-gone": gaps[A], "acc-1988-manual": gaps[A]})
    db_session.add(
        Account(
            id="acc-1988-manual",
            iban="NL01TEST0019889999",
            name="Pot",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            is_own_account=True,
        )
    )
    await db_session.commit()
    sync_service._account_errors.clear()

    await main.restore_listing_gap_notes()

    assert sync_service.get_sync_status().account_errors == {A: note}
    # And the start runs it: no test runs the lifespan, so its source is read.
    lifespan = next(
        node
        for node in ast.walk(ast.parse(inspect.getsource(main)))
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "lifespan"
    )
    assert any(
        isinstance(node, ast.Call) and getattr(node.func, "id", None) == "restore_listing_gap_notes"
        for node in ast.walk(lifespan)
    ), "the lifespan does not note the stored gaps at the start"


async def test_the_gap_is_still_noted_under_a_new_bank_session(db_session: AsyncSession) -> None:
    """A re-link issues a new session and a new uid; the account keeps its row and its id (#1103)."""
    bank = _Bank(A)
    _, note = await _a_refused_window(db_session, bank)

    relinked = _Bank(A)
    relinked.entries = [_entry("acc-1988-new-uid", IBANS[A])]
    relinked.listing = {"acc-1988-new-uid": bank.listing[A]}
    status = await _sync(db_session, relinked, session_id="session-1988-relinked")

    assert relinked.asked, "the account was synced under its new uid"
    assert status.account_errors.get(A) == note


async def test_a_note_this_run_made_stands_before_the_stored_gap(db_session: AsyncSession) -> None:
    """A balance refused this run is the account's note for this run; the gap is back the run after."""
    bank = _Bank(A)
    _, note = await _a_refused_window(db_session, bank)

    bank.refuses_balance = True
    refused = (await _sync(db_session, bank)).account_errors.get(A, "")
    assert refused.startswith("balance_unavailable: status=400 code=ASPSP_ERROR at "), refused

    bank.refuses_balance = False
    assert (await _sync(db_session, bank)).account_errors.get(A) == note


async def test_a_reload_that_fetches_the_gap_clears_the_note(db_session: AsyncSession) -> None:
    bank = _Bank(A)
    gap_from, note = await _a_refused_window(db_session, bank)
    assert (await _sync(db_session, bank)).account_errors.get(A) == note

    # A fresh authorisation lists the whole window again, and the reader reloads from the gap's day.
    bank.refuses_older_than_90_days = False
    await _reload(db_session, bank, A, gap_from)

    assert A not in sync_service.get_sync_status().account_errors
    stored = await db_session.get(AppSetting, sync_service.LISTING_GAPS_KEY)
    assert stored is None or A not in json.loads(stored.value)
    assert A not in (await _sync(db_session, bank)).account_errors


async def test_a_reload_that_fetches_part_of_the_gap_leaves_the_rest_noted(db_session: AsyncSession) -> None:
    bank = _Bank(A)
    gap_from, _ = await _a_refused_window(db_session, bank)
    halfway = gap_from + timedelta(days=20)

    bank.refuses_older_than_90_days = False
    await _reload(db_session, bank, A, halfway)

    note = _note(A)
    assert f"refused the window from {gap_from} and listed transactions from {halfway} only" in note, note
    assert (await _sync(db_session, bank)).account_errors.get(A) == note


async def test_a_reload_cut_off_at_the_page_cap_fetches_none_of_the_gap(db_session: AsyncSession) -> None:
    bank = _Bank(A)
    gap_from, note = await _a_refused_window(db_session, bank)

    bank.refuses_older_than_90_days = False
    bank.endless = True
    await _reload(db_session, bank, A, gap_from)

    after = _note(A)
    assert after.startswith(note.removesuffix(".")), "the pages stopped before the gap's first day"
    assert "truncated at the provider page cap" in after, after


async def test_a_reload_of_another_account_leaves_the_gap_noted(db_session: AsyncSession) -> None:
    bank = _Bank(A, B)
    _, note = await _a_refused_window(db_session, bank)

    await _reload(db_session, bank, B, today_local() - timedelta(days=30))

    assert _note(A) == note, "reloading one account wiped another's gap"
