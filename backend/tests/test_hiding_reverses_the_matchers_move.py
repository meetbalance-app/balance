"""Hiding, undoing or deleting a row reverses the manual balance it moved — once (#1340).

The transfer matcher moves a hand-kept account when it reads a bank row as a transfer to it
(`balance -= amount`, recorded in `moved_manual_account_id`, #1196). The paths that take a row away
reversed only the other kind of move — a hand-typed row's own — so, measured: after the matcher the
savings account stood at 1700; undoing the import left it at 1700 (1200 is right), and hiding the
row did the same. And a hidden hand-typed row, already reversed when it was hidden, was reversed a
second time on delete: 130 where 100 is right.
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

IBAN_CHK = "NL00HIDCHK0000013401"
IBAN_SAV = "NL00HIDSAV0000013402"
_D = date(2026, 5, 10)
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _seed_matched(db: AsyncSession) -> None:
    db.add_all([
        Account(id="chk1340", iban=IBAN_CHK, name="Checking", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED),
        Account(id="sav1340", iban=IBAN_SAV, name="Savings", balance=1200.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, created_at=_CREATED),
    ])
    await db.flush()
    db.add(Transaction(id="d1340", account_id="chk1340", booking_date=_D, value_date=_D, amount=-500.0,
                       currency="EUR", counterparty_iban=IBAN_SAV, counterparty_name="Savings"))
    await db.commit()
    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=True)
    await db.commit()


async def _balance(db: AsyncSession, account_id: str) -> float:
    account = await db.get(Account, account_id)
    assert account is not None
    await db.refresh(account)
    return account.balance


async def test_the_matcher_moved_the_savings_account(db_session: AsyncSession) -> None:
    await _seed_matched(db_session)
    assert await _balance(db_session, "sav1340") == pytest.approx(1700.0)
    row = await db_session.get(Transaction, "d1340")
    assert row is not None and row.moved_manual_account_id == "sav1340"


async def test_hiding_the_row_takes_the_move_back_and_restoring_puts_it_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_matched(db_session)
    response = await client.post("/api/v1/transactions/d1340/hide")
    assert response.status_code == 200, response.text
    assert await _balance(db_session, "sav1340") == pytest.approx(1200.0)

    response = await client.post("/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": ["d1340"]})
    assert response.status_code == 200, response.text
    assert await _balance(db_session, "sav1340") == pytest.approx(1700.0)


async def test_a_hidden_hand_typed_row_is_not_reversed_twice_on_delete(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="cash1340", iban="NL00HIDCSH0000013403", name="Cash", balance=100.0,
                           currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                           created_at=_CREATED))
    await db_session.commit()
    created = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "cash1340", "booking_date": "2026-05-10", "amount": 30.0, "kind": "income"},
    )
    assert created.status_code in (200, 201), created.text
    tid = created.json()["id"]
    assert await _balance(db_session, "cash1340") == pytest.approx(130.0)

    assert (await client.post(f"/api/v1/transactions/{tid}/hide")).status_code == 200
    assert await _balance(db_session, "cash1340") == pytest.approx(100.0)

    assert (await client.delete(f"/api/v1/transactions/{tid}")).status_code == 204
    assert await _balance(db_session, "cash1340") == pytest.approx(100.0)


async def test_a_hidden_hand_typed_row_cannot_be_retyped(client: AsyncClient, db_session: AsyncSession) -> None:
    db_session.add(Account(id="cash1340b", iban="NL00HIDCSH0000013404", name="Cash", balance=100.0,
                           currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                           created_at=_CREATED))
    await db_session.commit()
    created = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "cash1340b", "booking_date": "2026-05-10", "amount": 30.0, "kind": "income"},
    )
    tid = created.json()["id"]
    await client.post(f"/api/v1/transactions/{tid}/hide")
    response = await client.patch(f"/api/v1/transactions/{tid}", json={"amount": 50.0})
    assert response.status_code == 409, response.text
    assert await _balance(db_session, "cash1340b") == pytest.approx(100.0)


async def test_a_move_from_before_the_stated_day_is_not_taken_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Restating the balance folds every earlier move into the figure the reader typed (#626), so
    hiding the row takes nothing off it and restoring it adds nothing back (#1566): the bound of
    the pass, read both ways. Before, the restated 1700 fell to 1200 when the row of the 10th was
    hidden."""
    await _seed_matched(db_session)
    savings = await db_session.get(Account, "sav1340")
    assert savings is not None
    savings.balance_as_of = date(2026, 5, 20)
    await db_session.commit()

    assert (await client.post("/api/v1/transactions/d1340/hide")).status_code == 200
    assert await _balance(db_session, "sav1340") == pytest.approx(1700.0)

    response = await client.post(
        "/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": ["d1340"]}
    )
    assert response.status_code == 200, response.text
    assert await _balance(db_session, "sav1340") == pytest.approx(1700.0)
