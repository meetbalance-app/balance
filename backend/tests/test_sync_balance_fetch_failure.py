"""A refused /balances leaves a trace on the account, and the figure it kept keeps its date (#1399).

The sync logged the refusal and nothing else: the transactions arrived, the balance stayed at the
last figure the bank stated, and no screen could tell that figure from a fresh one. Now the row
keeps `balance`, `balance_source` and `balance_as_of` as the last measurement wrote them, and
`SyncStatus.account_errors` carries `balance_unavailable:` under the id the row keeps, with the
status, the code and the minute. It never carries the bank's own text, which can quote a response
body, and neither does the log.

The provider double is `test_sync_relink.py`'s, with a balances call that can be refused and
transaction pages the test writes; the reload case mirrors `test_stop_area_log_leaks.py`.
"""

from __future__ import annotations

import logging
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.models.transaction import Transaction
from app.services import sync_service
from app.services.enable_banking import EnableBankingError

pytestmark = pytest.mark.asyncio

IBAN = "NL01BANK0000000051"
KEPT_AS_OF = date(2026, 9, 1)
# The bank's own words, as a refusal's message carries them. Neither the note nor the log may.
BANK_TEXT = "CANARY_BANK_TEXT 13579.42"
A_BALANCE = [{"balance_type": "CLBD", "balance_amount": {"amount": "12.34", "currency": "EUR"}}]


def _refusal() -> EnableBankingError:
    return EnableBankingError(
        f"Enable Banking API error 500 for /balances: {BANK_TEXT}",
        status_code=500,
        error_code="ASPSP_ERROR",
    )


def _txn(ref: str, *, running: str | None = None) -> dict:
    txn: dict = {
        "entry_reference": ref,
        "booking_date": "2026-09-20",
        "value_date": "2026-09-20",
        "transaction_amount": {"amount": "10.00", "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
    }
    if running is not None:
        txn["balance_after_transaction"] = {"amount": running, "currency": "EUR"}
    return txn


def _session(session_id: str, uid: str) -> dict:
    return {
        "session_id": session_id,
        "status": "AUTHORIZED",
        "aspsp": {"name": "TestBank", "country": "NL"},
        "access": {"valid_until": "2099-12-31T00:00:00Z"},
        "accounts": [
            {
                "uid": uid,
                "id": uid,
                "name": f"Rekening {uid}",
                "currency": "EUR",
                "cash_account_type": "CACC",
                "account_id": {"iban": IBAN},
            }
        ],
    }


def _provider(*, refused: set[str], pages: dict[str, list[list[dict]]] | None = None):
    """A provider double whose balances call refuses the uids in `refused`."""
    client = AsyncMock()

    async def get_session(session_id: str) -> dict:
        return {"status": "AUTHORIZED", "accounts": ["opaque-refresh"]}

    async def get_balances(account_uid: str) -> list[dict]:
        if account_uid in refused:
            raise _refusal()
        return A_BALANCE

    async def iter_transaction_pages(account_id, date_from, date_to, on_truncation=None):
        for page in (pages or {}).get(account_id, [[]]):
            yield page

    client.get_session = get_session
    client.get_balances = get_balances
    client.iter_transaction_pages = iter_transaction_pages
    client.get_transactions = AsyncMock(return_value=[])

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


async def _stored_row(db: AsyncSession, account_id: str = "acc-old-uid") -> None:
    """The row an earlier consent created, with a figure the bank stated on `KEPT_AS_OF`."""
    db.add(
        Account(
            id=account_id, iban=IBAN, name="Boodschappen", balance=500.0,
            balance_source="provider", balance_as_of=KEPT_AS_OF,
            currency="EUR", is_active=True, is_manual=False,
        )
    )
    await db.commit()


async def _run(db: AsyncSession, sessions: list[dict], provider) -> None:
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=sessions)),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=provider),
    ):
        await sync_service.sync_all_accounts(db)


async def _account(db: AsyncSession, account_id: str) -> Account:
    return (await db.execute(select(Account).where(Account.id == account_id))).scalar_one()


async def _rows(db: AsyncSession, account_id: str) -> int:
    return (
        await db.execute(
            select(func.count()).select_from(Transaction).where(Transaction.account_id == account_id)
        )
    ).scalar_one()


async def test_a_refused_balance_is_noted_on_the_row_the_relink_kept(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """THE ACCEPTANCE LINE. Rows arrive, the figure and its date stand, and the note is under the
    id the row keeps, not the uid the refusal came back for."""
    await _stored_row(db_session)
    provider = _provider(refused={"acc-new-uid"}, pages={"acc-new-uid": [[_txn("tx-1")]]})

    with caplog.at_level(logging.WARNING, logger="app.services.sync_service"):
        await _run(db_session, [_session("sess-new", "acc-new-uid")], provider)

    assert await _rows(db_session, "acc-old-uid") == 1, "the transactions still arrive"
    account = await _account(db_session, "acc-old-uid")
    assert account.balance == pytest.approx(500.0)
    assert account.balance_source == "provider"
    assert account.balance_as_of == KEPT_AS_OF

    errors = sync_service.get_sync_status().account_errors
    note = errors["acc-old-uid"]
    assert note.startswith("balance_unavailable: status=500 code=ASPSP_ERROR at ")
    assert "acc-new-uid" not in errors
    assert BANK_TEXT not in note
    assert BANK_TEXT not in caplog.text


async def test_a_figure_the_feed_rescued_carries_no_note(db_session: AsyncSession) -> None:
    """A running balance on the pages is today's figure: calling it stale would be the lie."""
    await _stored_row(db_session)
    provider = _provider(
        refused={"acc-new-uid"}, pages={"acc-new-uid": [[_txn("tx-1", running="880.25")]]}
    )

    await _run(db_session, [_session("sess-new", "acc-new-uid")], provider)

    account = await _account(db_session, "acc-old-uid")
    assert account.balance == pytest.approx(880.25)
    assert account.balance_source == "transactions"
    assert account.balance_as_of == today_local()
    assert "acc-old-uid" not in sync_service.get_sync_status().account_errors


async def test_a_row_another_session_answered_for_carries_no_note(db_session: AsyncSession) -> None:
    """Two live sessions hold one IBAN and only one uid is refused: the row got its figure from
    the other, so a note keyed on the IBAN would mark a fresh balance as stale."""
    await _stored_row(db_session)
    provider = _provider(refused={"acc-old-uid"})

    await _run(
        db_session,
        [_session("sess-a", "acc-old-uid"), _session("sess-b", "acc-new-uid")],
        provider,
    )

    account = await _account(db_session, "acc-old-uid")
    assert account.balance == pytest.approx(12.34)
    assert account.balance_as_of == today_local()
    errors = sync_service.get_sync_status().account_errors
    assert "acc-old-uid" not in errors and "acc-new-uid" not in errors


async def test_a_reload_whose_balance_is_refused_notes_it_too(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The single-account reload has no running-balance fallback, so its refusal always stands."""
    db_session.add(EnableBankingSession(session_id="s-reload", authorized=True, closed=False))
    db_session.add(
        EnableBankingSessionAccount(
            session_id="s-reload", uid="uid-reload", account_id="acc-reload", iban=IBAN
        )
    )
    await _stored_row(db_session, "acc-reload")

    client = AsyncMock()
    client.get_balances.side_effect = _refusal()
    client.get_transactions.return_value = [_txn("tx-reload")]
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    sync_service._is_syncing = False

    with (
        patch("app.services.sync_service.EnableBankingClient", return_value=client),
        caplog.at_level(logging.WARNING, logger="app.services.sync_service"),
    ):
        await sync_service.force_sync_account(
            db_session, session_id="s-reload", account_uid="uid-reload",
            from_date=date(2026, 9, 1), clear=False,
        )

    assert await _rows(db_session, "acc-reload") == 1
    account = await _account(db_session, "acc-reload")
    assert account.balance == pytest.approx(500.0)
    assert account.balance_as_of == KEPT_AS_OF
    note = sync_service.get_sync_status().account_errors["acc-reload"]
    assert note.startswith("balance_unavailable: status=500 code=ASPSP_ERROR at ")
    assert BANK_TEXT not in note
    assert BANK_TEXT not in caplog.text
