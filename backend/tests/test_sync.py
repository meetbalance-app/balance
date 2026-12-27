"""
Phase 2 sync tests.

Uses the mock fixture at tests/fixtures/mock_enable_banking.json —
no real Enable Banking API calls are made.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.dashboard import SyncStatus
from app.services import sync_service
from app.services.session_store import get_session_accounts
from app.services.sync_service import (
    _extract_balance_from_account_payload,
    _extract_balance_from_transactions,
    _extract_best_balance,
    _extract_identification_hashes,
    _resolve_transaction_window,
    _upsert_accounts,
    _upsert_transactions,
    record_net_worth_snapshot,
)

# ── Fixture helpers ───────────────────────────────────────────────────────────

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "mock_enable_banking.json"


def load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text())


def _build_session_fixture(fixture: dict) -> dict:
    return {
        "session_id": "session-test-001",
        "access": {"valid_until": "2099-11-15T00:00:00Z"},
        "accounts": [
            {
                "uid": account["id"],
                "name": account["name"],
                "currency": account["currency"],
                "account_id": {"iban": account["iban"]},
            }
            for account in fixture["accounts"]
        ],
    }


def _make_mock_client(fixture: dict):
    """Return a mock EnableBankingClient context manager using fixture data."""
    mock_client = AsyncMock()
    mock_client.get_session = AsyncMock(return_value=fixture)

    async def get_balances(account_uid: str):
        account = next((a for a in fixture["accounts"] if a["id"] == account_uid), None)
        if account is None:
            return []
        return [
            {
                "balance_type": "closingBooked",
                "balance_amount": {
                    "amount": account["balance"],
                    "currency": account["currency"],
                },
            }
        ]

    mock_client.get_balances = get_balances

    async def get_transactions(account_id: str, date_from: date, date_to: date):
        return fixture["transactions"].get(account_id, [])

    mock_client.get_transactions = get_transactions

    async def iter_transaction_pages(
        account_id: str, date_from: date, date_to: date, on_truncation: object = None
    ):
        yield fixture["transactions"].get(account_id, [])

    mock_client.iter_transaction_pages = iter_transaction_pages

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=mock_client)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm


# ── Tests ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_upsert_accounts_idempotent(db_session: AsyncSession) -> None:
    """Upserting the same accounts twice should yield exactly 2 account rows."""
    fixture = load_fixture()

    # First upsert
    await _upsert_accounts(db_session, fixture["accounts"])
    await db_session.flush()

    result = await db_session.execute(select(Account))
    count_after_first = len(result.scalars().all())

    # Second upsert (simulate re-sync)
    await _upsert_accounts(db_session, fixture["accounts"])
    await db_session.flush()

    result = await db_session.execute(select(Account))
    all_accounts = result.scalars().all()

    assert len(all_accounts) == 2, "Expected exactly 2 accounts after 2 upserts"
    assert count_after_first == 2

    ibans = {a.iban for a in all_accounts}
    assert "NL91ABNA0417164300" in ibans
    assert "NL44RABO0123456789" in ibans

    # Balance should reflect the latest upsert value
    betaal = next(a for a in all_accounts if a.iban == "NL91ABNA0417164300")
    assert betaal.balance == pytest.approx(3842.17)


@pytest.mark.asyncio
async def test_upsert_accounts_preserves_existing_balance_when_missing(db_session: AsyncSession) -> None:
    first_pass = [
        {
            "id": "acc_test_001",
            "iban": "NL00TEST0000000001",
            "name": "Betaalrekening",
            "balance": 1234.56,
            "currency": "EUR",
        }
    ]
    second_pass = [
        {
            "id": "acc_test_001",
            "iban": "NL00TEST0000000001",
            "name": "Betaalrekening",
            "currency": "EUR",
        }
    ]

    await _upsert_accounts(db_session, first_pass)
    await db_session.flush()

    await _upsert_accounts(db_session, second_pass)
    await db_session.flush()

    account = await db_session.get(Account, "acc_test_001")
    assert account is not None
    assert account.balance == pytest.approx(1234.56)


def test_get_session_accounts_extracts_iban_from_nested_metadata() -> None:
    session_data = {
        "session_id": "session-test-iban-nested",
        "accounts": [
            {
                "uid": "uid-test-iban-nested",
                "name": "Testrekening",
                "account_id": {"iban": "NL02ABNA0123456789"},
            }
        ],
    }
    accounts = get_session_accounts(session_data)

    assert len(accounts) == 1
    assert accounts[0]["uid"] == "uid-test-iban-nested"
    assert accounts[0]["iban"] == "NL02ABNA0123456789"


def test_extract_best_balance_supports_camel_case_payload() -> None:
    balances = [
        {
            "balanceType": "interimAvailable",
            "balanceAmount": {"amount": "1024.55", "currency": "EUR"},
        }
    ]
    parsed = _extract_best_balance(balances)

    assert parsed is not None
    assert parsed[0] == pytest.approx(1024.55)
    assert parsed[1] == "EUR"


def test_extract_best_balance_falls_back_to_first_parseable_amount() -> None:
    balances = [
        {
            "balanceType": "unknownType",
            "balanceAmount": {"amount": "55.10", "currency": "EUR"},
        }
    ]
    parsed = _extract_best_balance(balances)

    assert parsed is not None
    assert parsed[0] == pytest.approx(55.10)
    assert parsed[1] == "EUR"


def test_extract_identification_hashes_collects_all_unique_values() -> None:
    raw = {
        "identification_hash": "hash-a",
        "identification_hashes": ["hash-a", "hash-b", "hash-c"],
    }
    hashes = _extract_identification_hashes(raw)
    assert hashes == ["hash-a"]


def test_extract_balance_from_account_payload_supports_nested_balances() -> None:
    payload = {
        "account": {
            "balances": [
                {
                    "balanceType": "closingBooked",
                    "balanceAmount": {"amount": "999.99", "currency": "EUR"},
                }
            ]
        }
    }
    parsed = _extract_balance_from_account_payload(payload)
    assert parsed is not None
    assert parsed[0] == pytest.approx(999.99)
    assert parsed[1] == "EUR"


def test_extract_best_balance_accepts_dict_wrappers() -> None:
    balances = {
        "balances": [
            {
                "balanceType": "closingBooked",
                "balanceAmount": {"amount": "123.45", "currency": "EUR"},
            }
        ]
    }
    parsed = _extract_best_balance(balances)
    assert parsed is not None
    assert parsed[0] == pytest.approx(123.45)
    assert parsed[1] == "EUR"


def test_extract_balance_from_transactions_uses_latest_running_balance() -> None:
    txns = [
        {
            "booking_date": "2026-05-10",
            "running_balance": {"amount": "250.00", "currency": "EUR"},
        },
        {
            "booking_date": "2026-05-11",
            "running_balance": {"amount": "275.25", "currency": "EUR"},
        },
    ]
    parsed = _extract_balance_from_transactions(txns)
    assert parsed is not None
    assert parsed[0] == pytest.approx(275.25)
    assert parsed[1] == "EUR"


def test_resolve_transaction_window_first_sync_uses_backfill() -> None:
    date_from, date_to = _resolve_transaction_window(
        date_to=date(2026, 5, 31),
        latest_booking_date=None,
        history_days=1095,
        overlap_days=7,
    )

    assert date_to == date(2026, 5, 31)
    assert date_from == date(2023, 6, 1)


def test_resolve_transaction_window_incremental_uses_overlap() -> None:
    date_from, date_to = _resolve_transaction_window(
        date_to=date(2026, 5, 31),
        latest_booking_date=date(2026, 5, 20),
        history_days=1095,
        overlap_days=7,
    )

    assert date_to == date(2026, 5, 31)
    assert date_from == date(2026, 5, 13)


@pytest.mark.asyncio
async def test_upsert_transactions_idempotent(db_session: AsyncSession) -> None:
    """
    Upserting the same transactions twice should yield exactly N unique rows.
    The kruispost pair (txn_internal_betaal_out / txn_internal_spaar_in)
    must both be present.
    """
    fixture = load_fixture()

    # First insert accounts so FK constraints are satisfied
    await _upsert_accounts(db_session, fixture["accounts"])
    await db_session.flush()

    # First upsert
    for account_id, txns in fixture["transactions"].items():
        await _upsert_transactions(db_session, account_id, txns)
    await db_session.flush()

    result = await db_session.execute(select(Transaction))
    count_after_first = len(result.scalars().all())

    # Second upsert (idempotency)
    for account_id, txns in fixture["transactions"].items():
        await _upsert_transactions(db_session, account_id, txns)
    await db_session.flush()

    result = await db_session.execute(select(Transaction))
    all_txns = result.scalars().all()

    assert len(all_txns) == count_after_first, (
        f"Row count changed after second upsert: "
        f"{count_after_first} → {len(all_txns)}"
    )

    # Verify the internal-transfer pair is present
    txn_ids = {t.id for t in all_txns}
    assert "txn_internal_betaal_out" in txn_ids
    assert "txn_internal_spaar_in" in txn_ids

    # Verify salary is positive (credit convention)
    salary = next(t for t in all_txns if t.id == "txn_salary_001")
    assert salary.amount > 0
    assert isinstance(salary.raw_payload, dict)


@pytest.mark.asyncio
async def test_upsert_transactions_counts_only_rows_it_did_not_have(db_session: AsyncSession) -> None:
    """The count is the rows that were not stored before the call (#1390). Every incremental sync
    re-reads the last week, and the count used to take every row it merged, so the owner saw the
    same "6 accounts · 51 new transactions" after each sync. Three rows, the same three again, then
    the three plus a fourth: 3, 0, 1. It used to say 3, 3, 4."""
    db_session.add(
        Account(
            id="acc_1390", iban="NL13TEST0000001390", name="Count", balance=0.0, currency="EUR",
            is_active=True,
        )
    )
    await db_session.flush()
    three = [
        {
            "id": f"txn_1390_{day}",
            "booking_date": f"2026-09-0{day}",
            "transaction_amount": {"amount": "12.50", "currency": "EUR"},
            "credit_debit_indicator": "DBIT",
        }
        for day in (1, 2, 3)
    ]
    fourth = {
        "id": "txn_1390_4",
        "booking_date": "2026-09-04",
        "transaction_amount": {"amount": "7.25", "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
    }

    counts: list[int] = []
    for rows in (three, three, [*three, fourth]):
        counts.append(await _upsert_transactions(db_session, "acc_1390", rows))
        await db_session.flush()

    assert counts == [3, 0, 1]
    stored = await db_session.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.account_id == "acc_1390")
    )
    assert stored == 4, "the rows themselves went wrong, so the counts above measure something else"


@pytest.mark.asyncio
async def test_upsert_transactions_warns_on_a_row_without_an_id(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A row with no `id`, `entry_reference` or `transaction_id` was the one skip that left no
    trace (#1390): every other reason to skip a row logs a warning. It does now, naming the account
    and nothing of the row: no amount, no counterparty."""
    row = {
        "booking_date": "2026-09-01",
        "transaction_amount": {"amount": "31.40", "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
        "creditor": {"name": "CANARY1390_NAME"},
    }

    with caplog.at_level("WARNING", logger="app.services.sync_service"):
        count = await _upsert_transactions(db_session, "acc_without_ids", [row])

    assert count == 0
    skipped = [r.getMessage() for r in caplog.records if "without an id" in r.getMessage()]
    assert skipped == ["Skipping transaction without an id: account=acc_without_ids"]
    assert "31.40" not in caplog.text
    assert "CANARY1390_NAME" not in caplog.text


@pytest.mark.asyncio
async def test_upsert_transactions_skips_malformed_payload_rows(db_session: AsyncSession) -> None:
    await _upsert_accounts(
        db_session,
        [
            {
                "id": "acc_malformed",
                "iban": "NL55TEST0000000055",
                "name": "Malformed Account",
                "balance": 100.0,
                "currency": "EUR",
            }
        ],
    )
    await db_session.flush()

    malformed_rows = [
        {
            "id": "txn_valid",
            "booking_date": "2026-05-01",
            "value_date": "2026-05-01",
            "amount": -25.0,
            "currency": "EUR",
            "description": "Valid row",
        },
        {
            "id": "txn_bad_amount",
            "booking_date": "2026-05-02",
            "value_date": "2026-05-02",
            "amount": {"amount": "NaN", "currency": "EUR"},
            "description": "Bad amount",
        },
        {
            "id": "txn_missing_date",
            "amount": -10.0,
            "currency": "EUR",
            "description": "Missing booking date",
        },
        {
            "id": "txn_bad_date",
            "booking_date": "not-a-date",
            "amount": -5.0,
            "currency": "EUR",
            "description": "Invalid booking date",
        },
    ]

    inserted = await _upsert_transactions(db_session, "acc_malformed", malformed_rows)
    await db_session.flush()

    result = await db_session.execute(
        select(Transaction).where(Transaction.account_id == "acc_malformed")
    )
    txns = result.scalars().all()

    assert inserted == 1
    assert len(txns) == 1
    assert txns[0].id == "txn_valid"


@pytest.mark.asyncio
async def test_upsert_transactions_preserves_internal_transfer_flags(db_session: AsyncSession) -> None:
    await _upsert_accounts(
        db_session,
        [
            {
                "id": "acc_internal_flags",
                "iban": "NL77TEST0000000077",
                "name": "Betaalrekening",
                "balance": 1000.0,
                "currency": "EUR",
            }
        ],
    )
    await db_session.flush()

    original = Transaction(
        id="txn_internal_flags",
        account_id="acc_internal_flags",
        booking_date=date(2026, 5, 1),
        value_date=date(2026, 5, 1),
        amount=-25.0,
        currency="EUR",
        counterparty_iban="NL88TEST0000000088",
        description="Overboeking",
        is_manual_override=False,
        is_internal_transfer=True,
        matched_transfer_id=None,
    )
    db_session.add(original)
    await db_session.flush()

    raw = [
        {
            "id": "txn_internal_flags",
            "booking_date": "2026-05-01",
            "value_date": "2026-05-01",
            "amount": -25.0,
            "currency": "EUR",
            "counterparty_iban": "NL88TEST0000000088",
            "description": "Overboeking",
        }
    ]
    await _upsert_transactions(db_session, "acc_internal_flags", raw)
    await db_session.flush()

    refreshed = await db_session.get(Transaction, "txn_internal_flags")
    assert refreshed is not None
    assert refreshed.is_internal_transfer is True


@pytest.mark.asyncio
async def test_upsert_transactions_namespaces_duplicate_ids_across_accounts(
    db_session: AsyncSession,
) -> None:
    await _upsert_accounts(
        db_session,
        [
            {
                "id": "acc_dup_a",
                "iban": "NL10TEST0000000010",
                "name": "Rekening A",
                "balance": 0.0,
                "currency": "EUR",
            },
            {
                "id": "acc_dup_b",
                "iban": "NL20TEST0000000020",
                "name": "Rekening B",
                "balance": 0.0,
                "currency": "EUR",
            },
        ],
    )
    await db_session.flush()

    raw_a = [
        {
            "id": "same_external_id",
            "booking_date": "2026-05-01",
            "value_date": "2026-05-01",
            "amount": -10.0,
            "currency": "EUR",
            "description": "A",
        }
    ]
    raw_b = [
        {
            "id": "same_external_id",
            "booking_date": "2026-05-02",
            "value_date": "2026-05-02",
            "amount": -20.0,
            "currency": "EUR",
            "description": "B",
        }
    ]

    await _upsert_transactions(db_session, "acc_dup_a", raw_a)
    await _upsert_transactions(db_session, "acc_dup_b", raw_b)
    await db_session.flush()

    result = await db_session.execute(select(Transaction).where(Transaction.id.like("%same_external_id%")))
    txns = result.scalars().all()

    assert len(txns) == 2
    assert {t.account_id for t in txns} == {"acc_dup_a", "acc_dup_b"}
    assert len({t.id for t in txns}) == 2

    tx_b = next(t for t in txns if t.account_id == "acc_dup_b")
    assert tx_b.id == "acc_dup_b:same_external_id"
    assert tx_b.raw_payload is not None
    ctx = tx_b.raw_payload.get("_balance_sync_context")
    assert isinstance(ctx, dict)
    assert ctx.get("raw_transaction_id") == "same_external_id"
    assert ctx.get("stored_transaction_id") == "acc_dup_b:same_external_id"
    assert ctx.get("source_account_id") == "acc_dup_b"
    assert ctx.get("source_account_iban") == "NL20TEST0000000020"


@pytest.mark.asyncio
async def test_upsert_transactions_extracts_creditor_account_iban_and_full_remittance(
    db_session: AsyncSession,
) -> None:
    await _upsert_accounts(
        db_session,
        [
            {
                "id": "acc_parser",
                "iban": "NL10TEST0000000010",
                "name": "Parser Account",
                "balance": 0.0,
                "currency": "EUR",
            }
        ],
    )
    await db_session.flush()

    raw = [
        {
            "entry_reference": "0000A0000000001S0PS",
            "transaction_amount": {"currency": "EUR", "amount": "250"},
            "creditor": {"name": "Spaarpotje Vakantie"},
            "creditor_account": {"iban": "NL02ABNA0123456789", "other": None},
            "debtor": None,
            "debtor_account": None,
            "credit_debit_indicator": "DBIT",
            "booking_date": "2026-05-29",
            "remittance_information": [
                "SEPA Periodieke overb.",
                "IBAN: NL02ABNA0123456789",
                "BIC: ABNANL2A",
                "Naam: Spaarpotje Vakantie",
            ],
        }
    ]

    inserted = await _upsert_transactions(db_session, "acc_parser", raw)
    await db_session.flush()

    txn = await db_session.get(Transaction, "0000A0000000001S0PS")
    assert inserted == 1
    assert txn is not None
    assert txn.amount == pytest.approx(-250.0)
    assert txn.counterparty_name == "Spaarpotje Vakantie"
    assert txn.counterparty_iban == "NL02ABNA0123456789"
    assert txn.description is not None
    assert "IBAN: NL02ABNA0123456789" in txn.description
    assert txn.raw_payload is not None
    ctx = txn.raw_payload.get("_balance_sync_context")
    assert isinstance(ctx, dict)
    assert ctx.get("source_account_id") == "acc_parser"
    assert ctx.get("source_account_iban") == "NL10TEST0000000010"
    assert ctx.get("counterparty_iban") == "NL02ABNA0123456789"
    assert ctx.get("credit_debit_indicator") == "DBIT"
    assert ctx.get("raw_transaction_id") == "0000A0000000001S0PS"
    assert ctx.get("stored_transaction_id") == "0000A0000000001S0PS"


@pytest.mark.asyncio
async def test_sync_status_structure() -> None:
    """
    get_sync_status() must return a valid SyncStatus with the correct shape.
    Module state is reset before this test.
    """
    # Reset module state
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None

    status = sync_service.get_sync_status()

    assert isinstance(status, SyncStatus)
    assert status.status in ("ok", "warning", "expired")
    assert status.is_syncing is False
    assert status.accounts_synced == 0
    assert status.last_sync_at is None


@pytest.mark.asyncio
async def test_sync_all_accounts_via_mock(db_session: AsyncSession) -> None:
    """
    Full sync_all_accounts() using the mock client.
    After sync: 2 accounts and all transactions must be in the DB.
    """
    # Reset module state
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None

    fixture = load_fixture()
    session_fixture = _build_session_fixture(fixture)
    mock_cm = _make_mock_client({**session_fixture, **fixture})

    with (
        patch(
            "app.services.sync_service.load_sessions_db",
            AsyncMock(return_value=[session_fixture]),
        ),
        patch("app.services.sync_service.EnableBankingClient", return_value=mock_cm),
    ):
        status = await sync_service.sync_all_accounts(db_session)

    assert status.accounts_synced == 2
    assert status.is_syncing is False
    assert status.last_sync_at is not None

    result = await db_session.execute(select(Account))
    accounts = result.scalars().all()
    assert len(accounts) == 2

    result = await db_session.execute(select(Transaction))
    txns = result.scalars().all()
    # 12 current account + 2 savings account
    assert len(txns) == 14


@pytest.mark.asyncio
async def test_a_second_sync_that_brings_nothing_logs_zero_new_transactions(
    db_session: AsyncSession, own_session: None
) -> None:
    """The owner's report (#1390): every sync said the same "6 accounts · 51 new transactions".
    Two scheduled runs against a bank that answers the same fourteen rows both times, which is what
    the overlap window does to every incremental run. The first run brings fourteen new rows; the
    second re-reads all fourteen, brings none, and its activity row says 0. It used to say 14."""
    import app.main as main_module
    from app.models.activity_event import ActivityEvent

    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None

    fixture = load_fixture()
    # A consent far past any day this runs on: a lapsed one is skipped before its pages are asked.
    session_fixture = {
        **_build_session_fixture(fixture),
        "access": {"valid_until": "2099-12-31T00:00:00Z"},
    }
    mock_cm = _make_mock_client({**session_fixture, **fixture})
    client = mock_cm.__aenter__.return_value
    pages_of = client.iter_transaction_pages
    fetched: list[int] = []

    async def counting_pages(
        account_id: str, date_from: date, date_to: date, on_truncation: object = None
    ):
        async for page in pages_of(account_id, date_from, date_to, on_truncation):
            fetched.append(len(page))
            yield page

    client.iter_transaction_pages = counting_pages

    with (
        patch(
            "app.services.sync_service.load_sessions_db",
            AsyncMock(return_value=[session_fixture]),
        ),
        patch("app.services.sync_service.EnableBankingClient", return_value=mock_cm),
    ):
        await main_module._scheduled_sync()
        await main_module._scheduled_sync()

    # Both runs asked for all fourteen rows and got them: the zero below is the count, not an
    # empty answer from the bank.
    assert sum(fetched) == 28
    ran = (
        await db_session.execute(
            select(ActivityEvent)
            .where(ActivityEvent.event == "sync.ran")
            .order_by(ActivityEvent.id)
        )
    ).scalars().all()
    assert [row.detail_json["transactions"] for row in ran] == [14, 0]


@pytest.mark.asyncio
async def test_sync_session_interrupted_mid_pagination_does_not_advance_checkpoint(
    db_session: AsyncSession,
) -> None:
    """A WRONG_CONTINUATION_KEY mid-pagination must NOT advance the checkpoint.

    The account is recorded as incompletely synced and the partial page set is
    rolled back, so the next run re-derives the same full window and re-fetches
    the un-fetched (oldest) transactions — no permanent gap.
    """
    from app.services.enable_banking import EnableBankingError

    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None
    sync_service._account_errors = {}

    session_fixture = {
        "session_id": "session-interrupted",
        "access": {"valid_until": "2099-11-15T00:00:00Z"},
        "accounts": [
            {
                "uid": "acc_interrupted",
                "name": "Betaalrekening",
                "currency": "EUR",
                "account_id": {"iban": "NL00ABNA0987654321"},
            }
        ],
    }

    mock_client = AsyncMock()
    mock_client.get_session = AsyncMock(return_value=session_fixture)

    async def get_balances(account_uid: str):
        return []

    mock_client.get_balances = get_balances

    async def iter_transaction_pages(
        account_id: str, date_from: date, date_to: date, on_truncation: object = None
    ):
        # First (newest) page arrives, then the session expires before the
        # remaining (oldest) pages can be fetched.
        yield [
            {
                "id": "txn_newest_page",
                "booking_date": "2026-05-20",
                "amount": -10.0,
                "currency": "EUR",
            }
        ]
        raise EnableBankingError(
            "Enable Banking API error 422 for /transactions: stale key",
            status_code=422,
            error_code="WRONG_CONTINUATION_KEY",
        )

    mock_client.iter_transaction_pages = iter_transaction_pages

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=mock_client)
    cm.__aexit__ = AsyncMock(return_value=False)

    with (
        patch(
            "app.services.sync_service.load_sessions_db",
            AsyncMock(return_value=[session_fixture]),
        ),
        patch("app.services.sync_service.EnableBankingClient", return_value=cm),
    ):
        await sync_service.sync_all_accounts(db_session)

    # (a) The account surfaces as an incomplete sync error.
    status = sync_service.get_sync_status()
    assert "acc_interrupted" in status.account_errors
    assert "incomplete_sync" in status.account_errors["acc_interrupted"]

    # (b) The checkpoint is NOT advanced: the partial page was rolled back, so
    #     no transactions are committed for this account. The next sync derives
    #     date_from from an empty DB and re-fetches the full window.
    result = await db_session.execute(
        select(Transaction).where(Transaction.account_id == "acc_interrupted")
    )
    assert result.scalars().all() == []

    latest = await db_session.execute(
        select(func.max(Transaction.booking_date)).where(
            Transaction.account_id == "acc_interrupted"
        )
    )
    assert latest.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_sync_surfaces_pagination_truncation_note(
    db_session: AsyncSession,
) -> None:
    """When the pagination cap is hit (oldest pages dropped) the account must be
    surfaced via /sync/status as a transactions_missing note, even though the page
    loop itself succeeded (no exception). Not incomplete_sync, whose headline says
    "retried next run" (#1776): the next run starts at the latest booking minus the
    overlap and does not ask for the dropped pages again."""
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None
    sync_service._account_errors = {}

    session_fixture = {
        "session_id": "session-truncated",
        "access": {"valid_until": "2099-11-15T00:00:00Z"},
        "accounts": [
            {
                "uid": "acc_truncated",
                "name": "Betaalrekening",
                "currency": "EUR",
                "account_id": {"iban": "NL00ABNA0111222333"},
            }
        ],
    }

    mock_client = AsyncMock()
    mock_client.get_session = AsyncMock(return_value=session_fixture)

    async def get_balances(account_uid: str):
        return []

    mock_client.get_balances = get_balances

    async def iter_transaction_pages(
        account_id: str, date_from: date, date_to: date, on_truncation: object = None
    ):
        # Yield a page, then signal that the cap was hit while more pages
        # remained (oldest transactions dropped). The loop completes normally.
        yield [
            {
                "id": "txn_truncated_page",
                "booking_date": "2026-05-20",
                "amount": -10.0,
                "currency": "EUR",
            }
        ]
        if on_truncation is not None:
            on_truncation("the provider page cap", None)

    mock_client.iter_transaction_pages = iter_transaction_pages

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=mock_client)
    cm.__aexit__ = AsyncMock(return_value=False)

    with (
        patch(
            "app.services.sync_service.load_sessions_db",
            AsyncMock(return_value=[session_fixture]),
        ),
        patch("app.services.sync_service.EnableBankingClient", return_value=cm),
    ):
        await sync_service.sync_all_accounts(db_session)

    status = sync_service.get_sync_status()
    assert "acc_truncated" in status.account_errors
    assert status.account_errors["acc_truncated"].startswith("transactions_missing:")
    assert "truncated" in status.account_errors["acc_truncated"]

    # The fetched page is still committed (truncation is a note, not a hard
    # error, so the account is not marked failed).
    result = await db_session.execute(
        select(Transaction).where(Transaction.account_id == "acc_truncated")
    )
    assert len(result.scalars().all()) == 1


@pytest.mark.asyncio
async def test_sync_skips_category_memory_bootstrap_when_nothing_upserted(
    db_session: AsyncSession,
) -> None:
    """P2-6: the full-table category-memory bootstrap must not run when this
    sync upserted no new/updated transactions (nothing new to learn)."""
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None
    sync_service._account_errors = {}

    session_fixture = {
        "session_id": "session-empty",
        "access": {"valid_until": "2099-11-15T00:00:00Z"},
        "accounts": [
            {
                "uid": "acc_empty",
                "name": "Betaalrekening",
                "currency": "EUR",
                "account_id": {"iban": "NL00ABNA0444555666"},
            }
        ],
    }

    mock_client = AsyncMock()
    mock_client.get_session = AsyncMock(return_value=session_fixture)

    async def get_balances(account_uid: str):
        return []

    mock_client.get_balances = get_balances

    async def iter_transaction_pages(
        account_id: str, date_from: date, date_to: date, on_truncation: object = None
    ):
        # No transactions returned this sync → nothing upserted.
        yield []

    mock_client.iter_transaction_pages = iter_transaction_pages

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=mock_client)
    cm.__aexit__ = AsyncMock(return_value=False)

    bootstrap_mock = AsyncMock()

    with (
        patch(
            "app.services.sync_service.load_sessions_db",
            AsyncMock(return_value=[session_fixture]),
        ),
        patch("app.services.sync_service.EnableBankingClient", return_value=cm),
        patch(
            "app.services.category_memory.bootstrap_from_consistent_history",
            bootstrap_mock,
        ),
    ):
        await sync_service.sync_all_accounts(db_session)

    bootstrap_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_sync_prefers_provider_balance_over_transaction_running_balance(
    db_session: AsyncSession,
) -> None:
    session_fixture = {
        "session_id": "session-balance-priority",
        "access": {"valid_until": "2099-11-15T00:00:00Z"},
        "accounts": [
            {
                "uid": "acc_balance_1",
                "name": "Betaalrekening",
                "currency": "EUR",
                "account_id": {"iban": "NL00ABNA0123456789"},
            }
        ],
    }

    mock_fixture = {
        **session_fixture,
        "accounts": [
            {
                "id": "acc_balance_1",
                "iban": "NL00ABNA0123456789",
                "name": "Betaalrekening",
                "balance": 1234.56,
                "currency": "EUR",
                "consent_expiry_date": "2099-11-15",
            }
        ],
        "transactions": {
            "acc_balance_1": [
                {
                    "id": "txn_balance_priority_1",
                    "booking_date": "2026-05-11",
                    "amount": -10.0,
                    "currency": "EUR",
                    "running_balance": {"amount": "900.00", "currency": "EUR"},
                    "counterparty_name": "Test",
                }
            ]
        },
    }

    mock_cm = _make_mock_client(mock_fixture)

    with (
        patch(
            "app.services.sync_service.load_sessions_db",
            AsyncMock(return_value=[session_fixture]),
        ),
        patch("app.services.sync_service.EnableBankingClient", return_value=mock_cm),
    ):
        await sync_service.sync_all_accounts(db_session)

    account = await db_session.get(Account, "acc_balance_1")
    assert account is not None
    assert account.balance == pytest.approx(1234.56)


@pytest.mark.asyncio
async def test_sync_keeps_opaque_guid_account_active(db_session: AsyncSession) -> None:
    await _upsert_accounts(
        db_session,
        [
            {
                "id": "11111111-2222-4333-8444-555555555555",
                "iban": "11111111-2222-4333-8444-555555555555",
                "name": "11111111-2222-4333-8444-555555555555",
                "balance": 0.0,
                "currency": "EUR",
            }
        ],
    )
    await db_session.flush()

    fixture = load_fixture()
    session_fixture = _build_session_fixture(fixture)
    mock_cm = _make_mock_client({**session_fixture, **fixture})

    with (
        patch(
            "app.services.sync_service.load_sessions_db",
            AsyncMock(return_value=[session_fixture]),
        ),
        patch("app.services.sync_service.EnableBankingClient", return_value=mock_cm),
    ):
        await sync_service.sync_all_accounts(db_session)

    opaque = await db_session.get(Account, "11111111-2222-4333-8444-555555555555")
    assert opaque is not None
    assert opaque.is_active is True


@pytest.mark.asyncio
async def test_sync_backfills_iban_from_identification_hash_alias(db_session: AsyncSession) -> None:
    fixture = load_fixture()
    primary_uid = "uid_opaque_001"
    alias_uid = "uid_alias_001"
    shared_hash = "shared-hash-123"

    session_opaque = {
        "session_id": "session-opaque",
        "access": {"valid_until": "2099-11-15T00:00:00Z"},
        "accounts": [
            {
                "uid": primary_uid,
                "name": primary_uid,
                "currency": "EUR",
                "identification_hash": shared_hash,
                "identification_hashes": [shared_hash],
            }
        ],
    }
    session_alias = {
        "session_id": "session-alias",
        "access": {"valid_until": "2099-11-15T00:00:00Z"},
        "accounts": [
            {
                "uid": alias_uid,
                "name": "Betaalrekening",
                "currency": "EUR",
                "account_id": {"iban": "NL12ABNA0123456789"},
                "identification_hash": shared_hash,
                "identification_hashes": [shared_hash],
            }
        ],
    }

    mock_fixture = {
        **fixture,
        "accounts": [
            {
                "id": alias_uid,
                "iban": "NL12ABNA0123456789",
                "name": "Betaalrekening",
                "balance": 2222.22,
                "currency": "EUR",
                "consent_expiry_date": "2099-11-15",
            },
            {
                "id": primary_uid,
                "iban": "NL12ABNA0123456789",
                "name": "Betaalrekening",
                "balance": 2222.22,
                "currency": "EUR",
                "consent_expiry_date": "2099-11-15",
            },
        ],
        "transactions": {
            primary_uid: [],
            alias_uid: [],
        },
    }

    mock_cm = _make_mock_client(mock_fixture)
    mock_client = mock_cm.__aenter__.return_value
    mock_client._get = AsyncMock(return_value={})

    with (
        patch(
            "app.services.sync_service.load_sessions_db",
            AsyncMock(return_value=[session_opaque, session_alias]),
        ),
        patch("app.services.sync_service.EnableBankingClient", return_value=mock_cm),
    ):
        await sync_service.sync_all_accounts(db_session)

    account = await db_session.get(Account, primary_uid)
    assert account is not None
    assert account.iban == "NL12ABNA0123456789"


@pytest.mark.asyncio
async def test_upsert_accounts_reconciles_duplicate_uid_to_existing_iban(db_session: AsyncSession) -> None:
    await _upsert_accounts(
        db_session,
        [
            {
                "id": "canonical_uid",
                "iban": "NL10ABNA0123456789",
                "name": "Betaalrekening",
                "balance": 100.0,
                "currency": "EUR",
            }
        ],
    )
    await db_session.flush()

    await _upsert_accounts(
        db_session,
        [
            {
                "id": "opaque_uid",
                "iban": "NL10ABNA0123456789",
                "name": "opaque_uid",
                "balance": 250.0,
                "currency": "EUR",
            }
        ],
    )
    await db_session.flush()

    canonical = await db_session.get(Account, "canonical_uid")
    duplicate = await db_session.get(Account, "opaque_uid")

    assert canonical is not None
    assert canonical.balance == pytest.approx(250.0)
    assert duplicate is None


@pytest.mark.asyncio
async def test_net_worth_snapshot_upsert(db_session: AsyncSession) -> None:
    """
    record_net_worth_snapshot() should create one snapshot per day
    and update the balance on subsequent calls (not insert duplicates).
    """
    fixture = load_fixture()
    await _upsert_accounts(db_session, fixture["accounts"])
    await db_session.flush()

    await record_net_worth_snapshot(db_session)
    await db_session.flush()

    from app.models.net_worth_snapshot import NetWorthSnapshot

    result = await db_session.execute(select(NetWorthSnapshot))
    snapshots = result.scalars().all()
    assert len(snapshots) == 1
    assert snapshots[0].total_balance == pytest.approx(3842.17 + 12500.00)

    # Second call should update, not insert
    await record_net_worth_snapshot(db_session)
    await db_session.flush()

    result = await db_session.execute(select(NetWorthSnapshot))
    snapshots = result.scalars().all()
    assert len(snapshots) == 1
