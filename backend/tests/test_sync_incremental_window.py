"""A sync fetches what is new, a repeated row keeps its category, and an account without an
IBAN is represented by its hash (#1184, and the panel half of #1179).

Measured on the maintainer's install, 15 September 2026: every run asked the bank for
`date_from` ten years back — `_needs_backfill` compared the oldest local booking with that date,
and a bank that delivers eighteen months can never satisfy it — so one run was 51 continuation
pages and 2,657 upserts for two weeks of news, and every re-fetched row lost its category until
the last phase re-derived it (the cashflow stood empty for the length of a sync). And the panel
kept a "local only" PayPal beside its own session, because a row without an IBAN can only be
matched by the identification hash the session entries carry.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.models.transaction import Transaction
from app.services import sync_service
from app.services.sync_service import _upsert_transactions

IBAN = "NL01BANK0000000051"
OLD_UID = "3f1c2b6e-0f7d-4b7a-9d2e-1a2b3c4d5e6f"
NEW_UID = "8a9b0c1d-2e3f-4a5b-8c6d-7e8f9a0b1c2d"
PP_HASH = "H-paypal"


def _provider():
    """A provider double that records the window of every transactions call."""
    client = AsyncMock()
    windows: list[tuple[str, date, date]] = []

    async def get_session(session_id: str) -> dict:
        return {"status": "AUTHORIZED", "accounts": ["opaque-refresh"]}

    async def get_balances(account_uid: str) -> list[dict]:
        return []

    async def iter_transaction_pages(account_id, date_from, date_to, on_truncation=None):
        windows.append((account_id, date_from, date_to))
        yield []

    client.get_session = get_session
    client.get_balances = get_balances
    client.iter_transaction_pages = iter_transaction_pages
    client.get_transactions = AsyncMock(return_value=[])
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm, windows


async def _run(db: AsyncSession, provider) -> None:
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None
    # The consent ends relative to today: the sync skips a session whose valid_until lies before
    # today (#1043), and a fixed date left `windows` empty once the calendar passed it.
    session_fixture = {
        "session_id": "sess-window",
        "status": "AUTHORIZED",
        "access": {"valid_until": (today_local() + timedelta(days=60)).isoformat()},
        "accounts": [
            {"uid": "acc-window", "id": "acc-window", "name": "Rekening", "currency": "EUR",
             "cash_account_type": "CACC", "account_id": {"iban": IBAN}}
        ],
    }
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=[session_fixture])),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=provider),
    ):
        await sync_service.sync_all_accounts(db)


def _txn(txn_id: str, booked: date) -> Transaction:
    return Transaction(
        id=txn_id, account_id="acc-window", booking_date=booked, value_date=booked, amount=-1.0,
        currency="EUR", description=txn_id, is_manual_override=False, is_internal_transfer=False,
    )


# ── the window ────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_an_account_with_history_is_fetched_from_its_latest_booking_minus_the_overlap(
    db_session: AsyncSession,
) -> None:
    """Eighteen months of local history, a bank that gives no more: the next run asks for the
    last week, not the last decade."""
    db_session.add(Account(id="acc-window", iban=IBAN, name="Rekening", balance=1.0, currency="EUR", is_active=True, is_manual=False))
    latest = today_local() - timedelta(days=1)
    db_session.add(_txn("ref-oldest", latest - timedelta(days=540)))
    db_session.add(_txn("ref-latest", latest))
    await db_session.commit()
    provider, windows = _provider()

    await _run(db_session, provider)

    assert [(w[0], w[1]) for w in windows] == [("acc-window", latest - timedelta(days=7))], (
        "the run asked for the whole history again"
    )


@pytest.mark.asyncio
async def test_an_account_without_history_is_backfilled(db_session: AsyncSession) -> None:
    """The first run still asks for everything the bank has."""
    db_session.add(Account(id="acc-window", iban=IBAN, name="Rekening", balance=1.0, currency="EUR", is_active=True, is_manual=False))
    await db_session.commit()
    provider, windows = _provider()

    await _run(db_session, provider)

    assert len(windows) == 1
    assert (windows[0][2] - windows[0][1]).days >= 3650


@pytest.mark.asyncio
async def test_the_window_ends_on_the_readers_day_not_the_utc_one(
    db_session: AsyncSession,
) -> None:
    """At 00:30 in Amsterdam the UTC date is still yesterday: until 02:00 every run asked the
    bank for nothing of the day the reader was in."""
    db_session.add(Account(id="acc-window", iban=IBAN, name="Rekening", balance=1.0, currency="EUR", is_active=True, is_manual=False))
    await db_session.commit()
    provider, windows = _provider()

    with time_machine.travel(datetime(2026, 9, 25, 22, 30, tzinfo=UTC), tick=False):
        await _run(db_session, provider)

    assert [w[2] for w in windows] == [date(2026, 9, 26)]


# ── a repeated row keeps its category ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_repeated_row_keeps_the_category_it_was_given(db_session: AsyncSession) -> None:
    db_session.add(Account(id="acc-window", iban=IBAN, name="Rekening", balance=1.0, currency="EUR", is_active=True, is_manual=False))
    await db_session.commit()
    # Any seeded category will do: the test is about the row keeping what it was given.
    category_id = (await db_session.execute(select(Category.id).order_by(Category.id))).scalars().first()
    assert category_id is not None
    raw = [{
        "entry_reference": "ref-groceries",
        "booking_date": "2026-09-10",
        "transaction_amount": {"amount": "12.50", "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
        "remittance_information": ["Supermarkt"],
    }]
    await _upsert_transactions(db_session, "acc-window", raw)
    await db_session.commit()
    row = await db_session.get(Transaction, "ref-groceries")
    assert row is not None
    row.category_id = category_id  # the engine's verdict, after the first run
    await db_session.commit()

    await _upsert_transactions(db_session, "acc-window", raw)
    await db_session.commit()
    db_session.expire_all()

    again = await db_session.get(Transaction, "ref-groceries")
    assert again is not None
    assert again.category_id == category_id, "the repeated row lost its category"


# ── the panel: an account without an IBAN is represented by its hash ──────────────────────────


@pytest.mark.asyncio
async def test_list_sessions_represents_an_account_without_iban_by_its_hash(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The row an earlier consent created (OLD) is the account; the current consent lists it
    under NEW. The panel must show one PayPal — no "local only" twin — and hand the frontend
    the stored row's id so the row can read its name and sync date."""
    db_session.add(Account(id=OLD_UID, iban=OLD_UID, name="PayPal", balance=0.0, currency="EUR",
                           is_active=True, is_manual=False, last_synced=datetime(2026, 9, 15, 16, 4)))
    db_session.add(Account(id=NEW_UID, iban=NEW_UID.upper(), name="Jan de Vries", balance=0.0, currency="EUR",
                           is_active=False, is_manual=False))
    db_session.add(EnableBankingSession(session_id="sess-pp-old", aspsp_name="PayPal", aspsp_country="NL",
                                        valid_until=datetime(2026, 9, 15), status="AUTHORIZED", authorized=False, closed=True))
    db_session.add(EnableBankingSessionAccount(session_id="sess-pp-old", uid=OLD_UID, account_id=OLD_UID, name="PayPal",
                                               iban=None, raw_payload={"uid": OLD_UID, "identification_hash": PP_HASH}))
    db_session.add(EnableBankingSession(session_id="sess-pp-new", aspsp_name="PayPal", aspsp_country="NL",
                                        valid_until=datetime(2026, 12, 14), status="AUTHORIZED", authorized=True, closed=False))
    db_session.add(EnableBankingSessionAccount(session_id="sess-pp-new", uid=NEW_UID, account_id=NEW_UID, name="Jan de Vries",
                                               iban=None, raw_payload={"uid": NEW_UID, "identification_hash": PP_HASH,
                                                                       "account_id": {"other": {"identification": "m@example.com"}}}))
    await db_session.commit()

    response = await client.get("/api/v1/sync/list-sessions")
    assert response.status_code == 200
    body = response.json()

    assert [s["source"] for s in body["sessions"]] == ["session"], "the stored row is listed a second time as local only"
    entry = body["sessions"][0]["accounts"][0]
    assert entry["uid"] == NEW_UID
    assert entry["account_id"] == OLD_UID


@pytest.mark.asyncio
async def test_list_sessions_hands_the_stored_id_for_an_iban_match_too(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc-old-uid", iban=IBAN, name="Boodschappen", balance=0.0, currency="EUR", is_active=True, is_manual=False))
    db_session.add(EnableBankingSession(session_id="sess-iban", aspsp_name="ABN AMRO", aspsp_country="NL",
                                        valid_until=datetime(2026, 12, 14), status="AUTHORIZED", authorized=True, closed=False))
    db_session.add(EnableBankingSessionAccount(session_id="sess-iban", uid="acc-new-uid", account_id="acc-new-uid",
                                               name="J J DE VRIES", iban=IBAN, raw_payload={"uid": "acc-new-uid"}))
    await db_session.commit()

    body = (await client.get("/api/v1/sync/list-sessions")).json()

    assert [s["source"] for s in body["sessions"]] == ["session"]
    assert body["sessions"][0]["accounts"][0]["account_id"] == "acc-old-uid"
    rows = (await db_session.execute(select(Account.id))).scalars().all()
    assert rows == ["acc-old-uid"]
