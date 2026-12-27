"""Regression tests for the STOP-area log/leak fixes (#22).

These pin the hard rule "never log users' financial data / secrets": each test asserts a
concrete sensitive value (a balance amount, a provider payload's owner name, a weak
SECRET_KEY) does NOT reach the log/error output, plus the ingest-side length cap that bounds
attacker-influenced counterparty text before it hits the DB and the ReDoS-prone extractors.
"""

from __future__ import annotations

import logging
from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1.endpoints import sync as sync_endpoints
from app.models.account import Account
from app.models.enable_banking_session import (
    EnableBankingSession,
    EnableBankingSessionAccount,
)
from app.models.transaction import Transaction
from app.services import sync_service


def _mock_client(*, balances=None, transactions=None) -> AsyncMock:
    client = AsyncMock()
    client.get_balances.return_value = balances if balances is not None else []
    client.get_transactions.return_value = transactions if transactions is not None else []
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    return client


@pytest.mark.asyncio
async def test_force_sync_balance_log_omits_amount(db_session, caplog) -> None:
    """L1: the force-sync balance-update INFO log must never contain the balance amount."""
    db_session.add(EnableBankingSession(session_id="s-bal", authorized=True, closed=False))
    db_session.add(
        EnableBankingSessionAccount(
            session_id="s-bal", uid="uid-bal", account_id="acc-bal", iban="NL02ABNA0123456789"
        )
    )
    db_session.add(
        Account(
            id="acc-bal", iban="NL02ABNA0123456789", name="Betaalrekening",
            balance=0.0, currency="EUR", is_manual=False,
        )
    )
    await db_session.commit()

    client = _mock_client(
        balances=[{"balance_type": "CLBD", "balance_amount": {"amount": "13579.42", "currency": "EUR"}}]
    )
    with (
        patch("app.services.sync_service.EnableBankingClient", return_value=client),
        caplog.at_level(logging.INFO, logger="app.services.sync_service"),
    ):
        await sync_service.force_sync_account(
            db_session, session_id="s-bal", account_uid="uid-bal",
            from_date=date(2024, 1, 1), clear=False,
        )

    # The update path ran (balance is stored) ...
    account = await db_session.get(Account, "acc-bal")
    assert account is not None and account.balance == 13579.42
    # ... but the amount is nowhere in the log output.
    assert "13579.42" not in caplog.text
    assert "balance updated for acc-bal" in caplog.text


@pytest.mark.asyncio
async def test_force_sync_caps_long_counterparty_and_description(db_session) -> None:
    """Ingest cap: attacker-influenceable counterparty/description text is bounded at write."""
    db_session.add(EnableBankingSession(session_id="s-cap", authorized=True, closed=False))
    db_session.add(
        EnableBankingSessionAccount(
            session_id="s-cap", uid="uid-cap", account_id="acc-cap", iban="NL03ABNA0123456789"
        )
    )
    db_session.add(
        Account(
            id="acc-cap", iban="NL03ABNA0123456789", name="Betaalrekening",
            balance=0.0, currency="EUR", is_manual=False,
        )
    )
    await db_session.commit()

    long_name = "X" * 400
    long_desc = "Y" * 900
    client = _mock_client(
        transactions=[
            {
                "id": "txn-huge",
                "transaction_amount": {"amount": "12.34", "currency": "EUR"},
                "credit_debit_indicator": "DBIT",
                "booking_date": "2024-06-01",
                "counterparty_name": long_name,
                "description": long_desc,
            }
        ]
    )
    with patch("app.services.sync_service.EnableBankingClient", return_value=client):
        await sync_service.force_sync_account(
            db_session, session_id="s-cap", account_uid="uid-cap",
            from_date=date(2024, 1, 1), clear=False,
        )

    result = await db_session.execute(
        select(Transaction).where(Transaction.account_id == "acc-cap")
    )
    txn = result.scalar_one()
    assert txn.counterparty_name is not None and len(txn.counterparty_name) <= 255
    assert txn.description is not None and len(txn.description) <= 500


@pytest.mark.asyncio
async def test_callback_no_session_id_log_omits_payload(db_session, caplog, monkeypatch) -> None:
    """L2: the malformed-create_session error log must log only response KEYS, not the payload."""
    monkeypatch.setattr(
        sync_endpoints, "_consume_oauth_state", lambda state: (True, False, "TestBank", "NL")
    )
    monkeypatch.setattr(sync_endpoints, "load_sessions_db", AsyncMock(return_value=[]))
    monkeypatch.setattr(sync_endpoints, "_missing_nonmanual_accounts", AsyncMock(return_value=set()))

    class _DummyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def create_session(self, code):
            # A create_session body carries accounts, owner names and IBANs. No session_id
            # here → the error branch under test. CANARY marks the sensitive value.
            return {
                "accounts": ["acc-1"],
                "owner_name": "CANARYLEAK_OWNER",
                "psu_iban": "NL91ABNA0417164300",
            }

    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _DummyClient)

    with (
        caplog.at_level(logging.ERROR, logger="app.api.v1.endpoints.sync"),
        pytest.raises(HTTPException) as excinfo,
    ):
        await sync_endpoints.callback(
            code="auth-code", redirect=False, batch=False, state="state-x", db=db_session
        )

    assert excinfo.value.status_code == 502
    # The sensitive payload values must not be in the log; only the shape (keys) is logged.
    assert "CANARYLEAK_OWNER" not in caplog.text
    assert "NL91ABNA0417164300" not in caplog.text
    assert "keys=" in caplog.text


@pytest.mark.asyncio
async def test_sync_malformed_amount_log_omits_raw_value(db_session, caplog) -> None:
    """#171: the invalid-amount warning must never log raw_amount's content — a
    %r-repr of a dict survives redact_sensitive_text's regexes (a single-quoted
    'amount': '...' shape doesn't match the field:value / "field":value patterns they
    look for). Log its shape (type), never its content."""
    raw_transactions = [
        {
            "id": "canary-leak-txn",
            "transaction_amount": {"amount": "CANARYLEAK_AMOUNT_VALUE", "currency": "EUR"},
        }
    ]

    with caplog.at_level(logging.WARNING, logger="app.services.sync_service"):
        count = await sync_service._upsert_transactions(
            db_session,
            "acc-malformed",
            raw_transactions,
            source_account_iban="NL91ABNA0417164300",
            source_account_name="Test Account",
        )

    assert count == 0
    assert "CANARYLEAK_AMOUNT_VALUE" not in caplog.text
    assert "raw_amount_type=" in caplog.text
