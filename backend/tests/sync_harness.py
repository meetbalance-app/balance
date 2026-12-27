"""A provider-shaped Enable Banking stack, so a test starts at the WIRE and not at an ORM row.

LIFTED OUT OF `test_card_balance_sign.py` (#412). That file wrote these four helpers to make the
point that a fixture author is not a provider — a test that hard-codes `balance=-250.0` asserts
its own author. The second file needing the same wiring is the moment the copy becomes the thing
this codebase spent the week removing, so it lives here instead.
"""

from __future__ import annotations

from datetime import date
from typing import NamedTuple
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import sync_service
from app.services.same_booking import is_pending


def wire_balance(amount: str, *, indicator: str | None = None) -> list[dict]:
    """One ISO 20022 balance exactly as a provider sends it: amount as a STRING, type as a code."""
    balance: dict = {
        "balance_type": "CLBD",
        "balance_amount": {"amount": amount, "currency": "EUR"},
    }
    if indicator is not None:
        balance["credit_debit_indicator"] = indicator
    return [balance]


def mock_client(
    accounts: list[dict],
    balances: dict[str, list[dict]],
    *,
    pages: dict[str, list[list[dict]]] | None = None,
):
    """An Enable Banking client that answers with the payloads the test wrote, and nothing else.

    ``pages`` maps an account uid to the transaction pages it should yield. Absent means one empty
    page, which is what every balance-only test wants.
    """
    client = AsyncMock()
    client.get_session = AsyncMock(return_value={"accounts": accounts})

    async def get_balances(account_uid: str) -> list[dict]:
        return balances.get(account_uid, [])

    client.get_balances = get_balances

    async def iter_transaction_pages(account_id, date_from, date_to, on_truncation=None):
        for page in (pages or {}).get(account_id, [[]]):
            yield page

    client.iter_transaction_pages = iter_transaction_pages
    client.get_transactions = AsyncMock(return_value=[])

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


async def run_sync(
    db: AsyncSession,
    accounts: list[dict],
    balances: dict[str, list[dict]],
    *,
    pages: dict[str, list[list[dict]]] | None = None,
) -> None:
    """Drive the real sync against those payloads.

    The session entry IS the raw account dict, so `cash_account_type` written by the caller is what
    `_seed_account_kind` reads — the wiring `_build_session_fixture` in test_sync.py drops, which is
    how a card never reached the seeder.
    """
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None

    session_fixture = {
        "session_id": "session-harness-001",
        "access": {"valid_until": "2099-11-15T00:00:00Z"},
        "accounts": accounts,
    }
    with (
        patch(
            "app.services.sync_service.load_sessions_db",
            AsyncMock(return_value=[session_fixture]),
        ),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch(
            "app.services.sync_service.EnableBankingClient",
            return_value=mock_client(accounts, balances, pages=pages),
        ),
    ):
        await sync_service.sync_all_accounts(db)


class LedgerRow(NamedTuple):
    account_id: str | None
    booking_date: date
    amount: float
    currency: str
    counterparty_name: str | None
    counterparty_iban: str | None
    pending: bool
    category_id: str | None
    is_internal_transfer: bool
    matched_transfer_id: str | None


async def ledger(db: AsyncSession) -> dict[str, dict[str, tuple]]:
    """What a reader sees, as plain values (#1697, #1698): every account with its balance, and every
    row not hidden with what the sync and the engine put on it. Read with Core selects, so nothing
    the identity map still holds answers for the database."""
    accounts = {
        row.id: (row.iban, row.balance, row.balance_source, row.balance_as_of, row.currency, row.is_active)
        for row in (
            await db.execute(select(Account.id, Account.iban, Account.balance, Account.balance_source,
                                    Account.balance_as_of, Account.currency, Account.is_active))
        ).all()
    }
    rows = {
        row.id: LedgerRow(row.account_id, row.booking_date, row.amount, row.currency, row.counterparty_name,
                          row.counterparty_iban, is_pending(row.raw_payload), row.category_id,
                          row.is_internal_transfer, row.matched_transfer_id)
        for row in (
            await db.execute(
                select(Transaction.id, Transaction.account_id, Transaction.booking_date, Transaction.amount,
                       Transaction.currency, Transaction.counterparty_name, Transaction.counterparty_iban,
                       Transaction.raw_payload, Transaction.category_id, Transaction.is_internal_transfer,
                       Transaction.matched_transfer_id)
                .where(Transaction.duplicate_of_id.is_(None))
            )
        ).all()
    }
    return {"accounts": accounts, "rows": rows}


def assert_same_ledger(actual: dict, expected: dict, when: str) -> None:
    """The same accounts and rows, field by field; money within `MONEY_EPSILON` (ADR-0003)."""
    for part in ("accounts", "rows"):
        now, then = actual[part], expected[part]
        assert now.keys() == then.keys(), (
            f"{when}: {part} only now {sorted(now.keys() - then.keys())}, gone {sorted(then.keys() - now.keys())}"
        )
        for key, want in then.items():
            for got, value in zip(now[key], want, strict=True):
                if isinstance(value, float):
                    assert abs(got - value) < MONEY_EPSILON, f"{when}: {part} {key}: {now[key]} != {want}"
                else:
                    assert got == value, f"{when}: {part} {key}: {now[key]} != {want}"


CARD = {
    "uid": "acc-card-visa",
    "id": "acc-card-visa",
    "name": "ICS Visa",
    "currency": "EUR",
    "cash_account_type": "CARD",
    "account_id": {"iban": "NL01BANK0000000002"},
}
CHECKING = {
    "uid": "acc-checking",
    "id": "acc-checking",
    "name": "Betaalrekening",
    "currency": "EUR",
    "cash_account_type": "CACC",
    "account_id": {"iban": "NL01BANK0000000001"},
}
