"""A consent the bank reports as ended asks for a new link, not for a retry (#1972).

`GET /sessions/{id}` says what became of a consent, and the sync did not read it: a session whose
status was REVOKED went on to its accounts, every call came back 401 REVOKED_SESSION, and the first
page booked the account as "session interrupted mid-pagination", whose headline promises a retry the
next run never brings, beside "Sync failed" on every run. A session that is not AUTHORIZED is now
handled as a lapsed one (#1043): not spoken to, each of its accounts noted `session_expired` unless a
live session brought it this run, the header says expired and the disconnect is announced once. A
call refused because the session itself is gone (expired, revoked, closed, a 410) is noted the same
way; a stale continuation key stays an interruption the next run asks again.

The bank is a fake transport behind the REAL client, as in
`test_a_refused_window_is_a_gap_in_the_history`, so the 401 travels the path it does on the wire.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.transaction import Transaction
from app.schemas.dashboard import SyncStatus
from app.services import sync_service
from app.services.enable_banking import EnableBankingError
from tests.sync_harness import wire_balance
from tests.test_a_refused_window_is_a_gap_in_the_history import _client_for
from tests.test_import_no_duplicates import _eb

pytestmark = pytest.mark.asyncio

UID = "acc-1972"
ACCOUNT = {
    "uid": UID,
    "id": UID,
    "name": "Betaalrekening",
    "currency": "EUR",
    "cash_account_type": "CACC",
    "account_id": {"iban": "NL01TEST0019720001"},
}


class _Bank:
    """One bank on the wire: the status its session answers with, and the calls it refuses."""

    def __init__(self) -> None:
        self.status: str | None = "AUTHORIZED"
        self.refuses: set[str] = set()
        self.refusal: tuple[int, dict] = (401, {"code": 401, "message": "Session revoked", "error": "REVOKED_SESSION"})
        self.listing = [_eb("b-1", ((today_local() - timedelta(days=3)).isoformat(), "-12.00", "Bakker", None))]
        self.asked: list[str] = []

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.asked.append(path)
        if path.startswith("/sessions/"):
            body: dict = {"accounts": [ACCOUNT], "access": {"valid_until": "2099-11-15T00:00:00Z"}}
            if self.status is not None:
                body["status"] = self.status
            return httpx.Response(200, json=body)
        call = path.rsplit("/", 1)[-1]
        if call in self.refuses:
            status, body = self.refusal
            return httpx.Response(status, json=body)
        if call == "balances":
            return httpx.Response(200, json={"balances": wire_balance("100.00")})
        if call == "transactions":
            return httpx.Response(200, json={"transactions": self.listing})
        return httpx.Response(404, json={"code": "NOT_FOUND"})


OLD_X = {**ACCOUNT, "uid": "x-old", "id": "x-old"}
OLD_Y = {**ACCOUNT, "uid": "y-old", "id": "y-old", "name": "Spaarrekening", "account_id": {"iban": "NL01TEST0019720002"}}
NEW_X = {**OLD_X, "uid": "x-new", "id": "x-new"}


class _TwoConsents:
    """An old consent holding X and Y, and a new one holding X only: the re-link that keeps the old
    session open while it holds an account the new one does not (#1177)."""

    def __init__(self) -> None:
        self.status = {"session-old": "AUTHORIZED", "session-new": "AUTHORIZED"}
        self.gone: set[str] = set()
        self.asked: list[str] = []

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.asked.append(path)
        if path.startswith("/sessions/"):
            session_id = path.rsplit("/", 1)[-1]
            accounts = [OLD_X, OLD_Y] if session_id == "session-old" else [NEW_X]
            return httpx.Response(
                200,
                json={"status": self.status[session_id], "accounts": accounts, "access": {"valid_until": "2099-11-15T00:00:00Z"}},
            )
        _, _, uid, call = path.split("/")
        if uid in self.gone:
            return httpx.Response(401, json={"message": "Session revoked", "error": "REVOKED_SESSION"})
        if call == "balances":
            return httpx.Response(200, json={"balances": wire_balance("100.00")})
        if call == "transactions":
            day = (today_local() - timedelta(days=3)).isoformat()
            return httpx.Response(200, json={"transactions": [_eb(f"{uid}-1", (day, "-1.00", "Bakker", None))]})
        return httpx.Response(404, json={"code": "NOT_FOUND"})


def _stored(session_id: str, accounts: list[dict], valid_until: str = "2099-11-15T00:00:00Z") -> dict:
    return {
        "session_id": session_id,
        "access": {"valid_until": valid_until},
        "aspsp": {"name": "Testbank", "country": "NL"},
        "accounts": accounts,
    }


async def _sync(
    db: AsyncSession, bank: _Bank | _TwoConsents, sessions: list[dict] | None = None
) -> tuple[SyncStatus, list[str]]:
    """One run; the status, and the titles of the alerts it sent."""
    sync_service._is_syncing = False
    sync_service._expiry_date = None
    apprise = AsyncMock()
    with (
        patch(
            "app.services.sync_service.load_sessions_db",
            AsyncMock(return_value=sessions or [_stored("session-1972", [ACCOUNT])]),
        ),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", _client_for(bank)),
        patch("app.services.notification_channels.dispatch_apprise_notification", apprise),
        patch("app.services.push_notifications.notify_sync_error", AsyncMock()),
        patch("app.services.push_notifications.notify_token_expiry", AsyncMock()),
    ):
        status = await sync_service.sync_all_accounts(db)
    return status, [call.kwargs.get("title") for call in apprise.await_args_list]


async def _row_ids(db: AsyncSession) -> list[str]:
    return list((await db.execute(select(Transaction.id).where(Transaction.account_id == UID))).scalars())


async def test_a_revoked_session_asks_for_a_new_link_not_a_retry(db_session: AsyncSession) -> None:
    """The issue's own case: GET /sessions answers REVOKED, and every call after it 401
    REVOKED_SESSION."""
    bank = _Bank()
    status, _titles = await _sync(db_session, bank)
    assert status.account_errors == {}, "the healthy run first"
    assert await _row_ids(db_session) == ["b-1"]

    bank.status = "REVOKED"
    bank.refuses = {"balances", "transactions", "details"}
    bank.asked.clear()
    status, titles = await _sync(db_session, bank)

    note = status.account_errors.get(UID, "")
    assert note.startswith("session_expired:"), note
    assert "REVOKED" in note and "link the bank again" in note, note
    assert "incomplete_sync" not in note, note
    assert [path for path in bank.asked if path.startswith("/accounts/")] == [], (
        "a session the bank no longer authorizes is not spoken to"
    )
    assert "Sync failed" not in titles, titles
    assert await _row_ids(db_session) == ["b-1"], "the account keeps everything it had"
    assert status.status == "expired" and status.days_until_expiry is not None and status.days_until_expiry <= 0, (
        "the header says expired, its end date in the future notwithstanding"
    )
    assert titles.count("Bank connection disconnected") == 1, titles

    status, titles = await _sync(db_session, bank)
    assert status.account_errors.get(UID, "").startswith("session_expired:"), status.account_errors
    assert status.status == "expired", status
    assert "Bank connection disconnected" not in titles, "announced once per ended consent, not once per run"


@pytest.mark.parametrize("ended", ["revoked", "lapsed"])
async def test_an_account_a_live_session_brought_is_not_asked_to_link_again(
    db_session: AsyncSession, ended: str
) -> None:
    """X is in the ended consent and in the live one, Y in the ended one only: X syncs through the
    live session and carries no note, Y is asked to link again."""
    bank = _TwoConsents()
    status, _titles = await _sync(db_session, bank, [_stored("session-old", [OLD_X, OLD_Y])])
    assert status.account_errors == {}, "the healthy run first"

    bank.gone = {"x-old", "y-old"}
    old = _stored("session-old", [OLD_X, OLD_Y])
    if ended == "revoked":
        bank.status["session-old"] = "REVOKED"
    else:
        old = _stored("session-old", [OLD_X, OLD_Y], valid_until=(today_local() - timedelta(days=5)).isoformat())
    bank.asked.clear()
    status, _titles = await _sync(db_session, bank, [old, _stored("session-new", [NEW_X])])

    assert "/accounts/x-new/transactions" in bank.asked, bank.asked
    x_rows = (await db_session.execute(select(Transaction.id).where(Transaction.account_id == "x-old"))).scalars().all()
    assert "x-new-1" in x_rows, "X synced through the live session, under the row it keeps (#1103)"
    assert "x-old" not in status.account_errors, status.account_errors["x-old"]
    assert status.account_errors.get("y-old", "").startswith("session_expired:"), status.account_errors
    assert status.status == "expired", "Y's consent ended all the same"


@pytest.mark.parametrize("session_status", ["EXPIRED", "CLOSED", "CANCELLED", "revoked"])
async def test_every_status_but_authorized_asks_for_a_new_link(
    db_session: AsyncSession, session_status: str
) -> None:
    bank = _Bank()
    bank.status = session_status
    status, _titles = await _sync(db_session, bank)

    note = status.account_errors.get(UID, "")
    assert note.startswith("session_expired:") and session_status in note, note
    assert [path for path in bank.asked if path.startswith("/accounts/")] == []


@pytest.mark.parametrize("session_status", ["AUTHORIZED", None])
async def test_an_authorized_session_and_one_without_a_status_still_sync(
    db_session: AsyncSession, session_status: str | None
) -> None:
    """A session answer without a status (an older stored shape, a test double) is not taken for an
    ended one: only a status the bank states is read."""
    bank = _Bank()
    bank.status = session_status
    status, _titles = await _sync(db_session, bank)

    assert status.account_errors == {}, status.account_errors
    assert await _row_ids(db_session) == ["b-1"]


@pytest.mark.parametrize(
    ("http_status", "error"),
    [(401, "REVOKED_SESSION"), (401, "EXPIRED_SESSION"), (401, "CLOSED_SESSION"), (410, None)],
)
async def test_a_page_refused_because_the_session_is_gone_asks_for_a_new_link(
    db_session: AsyncSession, http_status: int, error: str | None
) -> None:
    """The session still answered AUTHORIZED, and the bank refused the page itself: the consent is
    gone all the same, and the next run is refused again until the bank is linked again."""
    bank = _Bank()
    bank.refuses = {"transactions"}
    bank.refusal = (http_status, {"message": "Session is gone"} | ({"error": error} if error else {}))
    status, _titles = await _sync(db_session, bank)

    note = status.account_errors.get(UID, "")
    assert note.startswith("session_expired:") and "link the bank again" in note, note
    assert f"status={http_status}" in note, note
    assert "incomplete_sync" not in note and "interrupted" not in note, note
    assert await _row_ids(db_session) == [], "the account is rolled back as before"


async def test_a_stale_continuation_key_stays_an_interruption_the_next_run_retries(
    db_session: AsyncSession,
) -> None:
    bank = _Bank()
    bank.refuses = {"transactions"}
    bank.refusal = (422, {"message": "stale key", "error": "WRONG_CONTINUATION_KEY"})
    status, _titles = await _sync(db_session, bank)

    assert status.account_errors.get(UID, "").startswith("incomplete_sync:"), status.account_errors


async def test_which_refusals_mean_the_session_is_gone() -> None:
    for code in ("REVOKED_SESSION", "EXPIRED_SESSION", "CLOSED_SESSION"):
        error = EnableBankingError("x", status_code=401, error_code=code)
        assert error.is_session_gone and error.is_session_interrupted, code
    assert EnableBankingError("x", status_code=410).is_session_gone
    stale = EnableBankingError("x", status_code=422, error_code="WRONG_CONTINUATION_KEY")
    assert stale.is_session_interrupted and not stale.is_session_gone
    assert not EnableBankingError("x", status_code=401).is_session_gone, "Wrong signature is the key, not the session"
