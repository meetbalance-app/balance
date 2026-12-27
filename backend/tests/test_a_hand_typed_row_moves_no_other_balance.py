"""A row the reader typed by hand moves no other account's balance (#1388, the owner's decision (b)).

WHY THIS EXISTS. Since #1388 a hand-typed row saved without a category is filed by the engine and is
no longer locked, so the transfer matcher reads it too. Its one-sided pass then does what it does for
a synced row that names another own account: it flags the row internal and, when that account is
kept by hand, moves that account's balance. For a hand-typed row that second part is wrong twice
over: the reader already stated both figures, and retyping the row's amount afterwards does not
follow the move, so the other balance keeps the old amount. The owner's decision of 24 September
2026: hand-typed rows stay out of the one-sided balance move. The row is still read as a move
between own accounts; only the balance stays where the reader put it.

The first test is the change: before it the savings account moved from 1000 to 1050. The second
pins the half that must not move: a synced row naming the same account still moves it.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_D = date(2026, 5, 10)
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _accounts(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(
                id="cash13882", iban="NL00TYPCSH0000013882", name="Cash", balance=100.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                created_at=_CREATED,
            ),
            Account(
                id="pot13882", iban="NL00TYPPOT0000013883", name="Spaarpot", balance=1000.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                created_at=_CREATED,
            ),
            Account(
                id="chk13882", iban="NL00TYPCHK0000013884", name="Checking", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                created_at=_CREATED,
            ),
        ]
    )
    await db.commit()


async def _balance(db: AsyncSession, account_id: str) -> float:
    account = await db.get(Account, account_id)
    assert account is not None
    await db.refresh(account)
    return account.balance


async def test_a_hand_typed_row_naming_a_hand_kept_account_leaves_its_balance(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    created = await client.post(
        "/api/v1/transactions/manual",
        json={
            "account_id": "cash13882", "booking_date": _D.isoformat(), "amount": 50.0,
            "kind": "expense", "counterparty_name": "Spaarpot",
        },
    )
    assert created.status_code == 201, created.text
    row_id = created.json()["id"]
    assert row_id.startswith("manual_")
    assert await _balance(db_session, "cash13882") == pytest.approx(50.0), "the row moved its own account"

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=True)
    await db_session.commit()

    row = await db_session.get(Transaction, row_id)
    assert row is not None
    await db_session.refresh(row)
    assert row.is_internal_transfer, "it is still read as a move between own accounts"
    assert row.moved_manual_account_id is None
    assert await _balance(db_session, "pot13882") == pytest.approx(1000.0), (
        "the savings balance stays where the reader put it; it read 1050 before"
    )


async def test_a_synced_row_naming_the_same_account_still_moves_it(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    db_session.add(
        Transaction(
            id="d13882", account_id="chk13882", booking_date=_D, value_date=_D, amount=-50.0,
            currency="EUR", counterparty_name="Spaarpot",
        )
    )
    await db_session.commit()

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=True)
    await db_session.commit()

    row = await db_session.get(Transaction, "d13882")
    assert row is not None and row.is_internal_transfer
    assert row.moved_manual_account_id == "pot13882"
    assert await _balance(db_session, "pot13882") == pytest.approx(1050.0)
