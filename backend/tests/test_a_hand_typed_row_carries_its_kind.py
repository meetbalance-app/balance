"""A hand-typed row carries its kind, its notes and its tags from the form (#1074, her F7).

WHAT THIS PINS. The manual-transaction form took an amount with a sign, a description, a
counterparty and a category, and nothing else: notes and tags came afterwards through the
detail panel, and a transfer was a row you marked as one later. The owner's decision of
20 September 2026 (A): the bank-account half falls — a hand-typed row on a bank-linked account
stays refused — and the form gets notes, tags and the kind. The kind decides the sign: income is
money in, expense money out, whatever was typed; a transfer keeps the typed sign, carries the
internal flag and is filed under the internal category, so it is neither income nor spend
wherever the ledger is summed.

THE CONTRACT IS STRICT. The write lives in `endpoints/transactions.py`, a STOP path, and lands by
applyscript; until then these tests carry `xfail(strict=True)` under one name. The schema half is
free and measured here without a marker.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.transaction import ManualTransactionCreate
from tests.test_manual_transaction_delete_and_retype import _accounts, _balance

pytestmark = pytest.mark.asyncio

# APPLY-1074 LANDED THE ENDPOINT HUNK on this commit. Until then this name was a strict xfail and
# the tests below were the contract; now it passes them through and they are the permanent test.
until_applyscript_1074 = pytest.mark.asyncio


async def _post(client: AsyncClient, **body: object) -> dict:
    payload = {"account_id": "acc_cash", "booking_date": "2026-09-12", "amount": 25.0, **body}
    resp = await client.post("/api/v1/transactions/manual", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_the_schema_signs_the_amount_by_its_kind() -> None:
    """The free half: the sign follows the kind whatever was typed; no kind leaves it alone."""
    base = {"account_id": "acc_cash", "booking_date": "2026-09-12"}
    assert ManualTransactionCreate(**base, amount=25.0, kind="expense").signed_amount() == -25.0
    assert ManualTransactionCreate(**base, amount=-25.0, kind="expense").signed_amount() == -25.0
    assert ManualTransactionCreate(**base, amount=-25.0, kind="income").signed_amount() == 25.0
    assert ManualTransactionCreate(**base, amount=-25.0, kind="transfer").signed_amount() == -25.0
    assert ManualTransactionCreate(**base, amount=25.0, kind="transfer").signed_amount() == 25.0
    assert ManualTransactionCreate(**base, amount=-25.0).signed_amount() == -25.0
    tagged = ManualTransactionCreate(**base, amount=1.0, tags=["  Cash ", "cash", "", "market"])
    assert tagged.tags == ["Cash", "market"], "trimmed, de-duplicated without case, empties dropped"


@until_applyscript_1074
async def test_an_expense_is_money_out_whatever_sign_was_typed(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    row = await _post(client, amount=25.0, kind="expense", notes="Saturday market", tags=["cash"])
    assert row["amount"] == -25.0
    assert row["notes"] == "Saturday market"
    assert row["tags"] == ["cash"]
    assert row["is_internal_transfer"] is False
    assert await _balance(client, "acc_cash") == pytest.approx(75.0)


@until_applyscript_1074
async def test_an_income_is_money_in(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    row = await _post(client, amount=-40.0, kind="income", category_id="cat_salary")
    assert row["amount"] == 40.0
    assert row["category_id"] == "cat_salary"
    assert await _balance(client, "acc_cash") == pytest.approx(140.0)


@until_applyscript_1074
async def test_a_transfer_keeps_its_sign_and_carries_the_internal_flag(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    row = await _post(client, amount=-30.0, kind="transfer", category_id="cat_groceries")
    assert row["amount"] == -30.0, "out of this account, as typed"
    assert row["is_internal_transfer"] is True
    assert row["category_id"] == "cat_internal", "the category the matcher would give it, not the one typed"
    assert await _balance(client, "acc_cash") == pytest.approx(70.0)


async def test_no_kind_leaves_the_amount_as_typed(client: AsyncClient, db_session: AsyncSession) -> None:
    """An older client that sends no kind is served exactly as before — true before and after the
    applyscript, so no marker."""
    await _accounts(db_session)
    row = await _post(client, amount=-25.0)
    assert row["amount"] == -25.0
    assert row["notes"] is None and (row["tags"] in (None, []))


async def test_a_bank_row_is_still_refused(client: AsyncClient, db_session: AsyncSession) -> None:
    """The half the owner let fall: the kind changes nothing about where a hand-typed row may go."""
    await _accounts(db_session)
    resp = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "acc_bank", "booking_date": "2026-09-12", "amount": 25.0, "kind": "expense"},
    )
    assert resp.status_code == 400
