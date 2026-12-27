"""A row typed by hand can be deleted and re-typed; a bank row cannot (#1065, #1066).

Owner's decision of 19 September 2026, form A: manual rows only — a `manual_` id on a manual
account. Deleting one gives the amount back to the balance the entry moved; re-typing its amount
moves the balance by the difference, moving it to another manual account moves the whole amount
across both, the date and the texts just change. A synced or imported row refuses all of it: those
are the bank's facts, and what the reader wants there is #1234. Every balance is read back through
the API after the write, not assumed.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def _accounts(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(
                id="acc_cash", iban="MANUAL-CASH-1", name="Contant", balance=100.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True,
            ),
            Account(
                id="acc_jar", iban="MANUAL-JAR-1", name="Potje", balance=10.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True,
            ),
            Account(
                id="acc_bank", iban="NL91BANK0000000001", name="Betaal", balance=500.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
        ]
    )
    day = date(2026, 9, 10)
    db.add(
        Transaction(
            id="t_bank_row", account_id="acc_bank", booking_date=day, value_date=day, amount=-12.5,
            currency="EUR", counterparty_name="Bakker", is_internal_transfer=False,
        )
    )
    await db.commit()


async def _balance(client: AsyncClient, account_id: str) -> float:
    return float((await client.get(f"/api/v1/accounts/{account_id}")).json()["balance"])


async def _typed(client: AsyncClient, amount: float = -25.0) -> str:
    resp = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "acc_cash", "booking_date": "2026-09-12", "amount": amount,
              "description": "Markt", "counterparty_name": "Groenteman"},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


async def test_deleting_a_hand_typed_row_gives_the_amount_back(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    txn_id = await _typed(client)
    assert await _balance(client, "acc_cash") == pytest.approx(75.0)

    resp = await client.delete(f"/api/v1/transactions/{txn_id}")
    assert resp.status_code == 204, resp.text
    assert await _balance(client, "acc_cash") == pytest.approx(100.0)
    db_session.expire_all()
    assert await db_session.get(Transaction, txn_id) is None


async def test_a_bank_row_is_not_deleted_here(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    resp = await client.delete("/api/v1/transactions/t_bank_row")
    assert resp.status_code == 409, resp.text
    db_session.expire_all()
    assert await db_session.get(Transaction, "t_bank_row") is not None
    assert await _balance(client, "acc_bank") == pytest.approx(500.0)


async def test_retyping_the_amount_moves_the_balance_by_the_difference(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    txn_id = await _typed(client, amount=-25.0)
    resp = await client.patch(f"/api/v1/transactions/{txn_id}", json={"amount": -40.0})
    assert resp.status_code == 200, resp.text
    assert resp.json()["amount"] == pytest.approx(-40.0)
    assert await _balance(client, "acc_cash") == pytest.approx(60.0), "100 - 25 then -15 more"


async def test_moving_a_row_moves_the_amount_across_two_manual_accounts(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    txn_id = await _typed(client, amount=-25.0)
    resp = await client.patch(f"/api/v1/transactions/{txn_id}", json={"account_id": "acc_jar"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["account_id"] == "acc_jar"
    assert await _balance(client, "acc_cash") == pytest.approx(100.0), "the old account gave it back"
    assert await _balance(client, "acc_jar") == pytest.approx(-15.0), "the new one took it"

    resp = await client.patch(f"/api/v1/transactions/{txn_id}", json={"account_id": "acc_bank"})
    assert resp.status_code == 422, "a manual row cannot move onto a bank account"


async def test_date_and_texts_change_and_the_balance_does_not(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    txn_id = await _typed(client)
    resp = await client.patch(
        f"/api/v1/transactions/{txn_id}",
        json={"booking_date": "2026-09-01", "counterparty_name": "  Boer  ", "description": ""},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["booking_date"] == "2026-09-01" and body["value_date"] == "2026-09-01"
    assert body["counterparty_name"] == "Boer"
    assert body["description"] is None, "an empty text clears the field"
    assert await _balance(client, "acc_cash") == pytest.approx(75.0)


async def test_the_five_fields_are_refused_on_a_bank_row(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    for body in ({"amount": -13.0}, {"booking_date": "2026-09-01"}, {"account_id": "acc_cash"},
                 {"counterparty_name": "X"}, {"description": "Y"}):
        resp = await client.patch("/api/v1/transactions/t_bank_row", json=body)
        assert resp.status_code == 422, (body, resp.text)
    resp = await client.patch("/api/v1/transactions/t_bank_row", json={"notes": "still fine"})
    assert resp.status_code == 200, "the fields that were always the reader's stay editable"


async def test_a_split_that_no_longer_adds_up_refuses_the_new_amount(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    txn_id = await _typed(client, amount=-30.0)
    resp = await client.patch(
        f"/api/v1/transactions/{txn_id}",
        json={"splits": [{"category_id": "cat_groceries", "amount": -20.0}, {"category_id": "cat_dining", "amount": -10.0}]},
    )
    assert resp.status_code == 200, resp.text
    resp = await client.patch(f"/api/v1/transactions/{txn_id}", json={"amount": -45.0})
    assert resp.status_code == 422, resp.text
    assert await _balance(client, "acc_cash") == pytest.approx(70.0), "a refused change moves nothing"


async def test_internal_is_refused_as_a_hand_typed_rows_category(client: AsyncClient, db_session: AsyncSession) -> None:
    """#1956: `cat_internal` is the transfer matcher's conclusion, not a destination (#357). The
    PATCH and the bulk write refuse it; the form that types a row stored it, with the transfer flag
    off, so the row stood under Internal and still counted. The transfer kind is the way in."""
    await _accounts(db_session)
    resp = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "acc_cash", "booking_date": "2026-09-12", "amount": -25.0,
              "category_id": "cat_internal", "kind": "expense"},
    )
    assert resp.status_code == 422, resp.text
    assert "conclusion" in resp.json()["detail"]
    assert await _balance(client, "acc_cash") == pytest.approx(100.0), "a refused row moves nothing"
    listed = (await client.get("/api/v1/transactions", params={"account_id": "acc_cash"})).json()
    assert listed["items"] == []

    resp = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "acc_cash", "booking_date": "2026-09-12", "amount": -25.0, "kind": "transfer"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["category_id"] == "cat_internal" and resp.json()["is_internal_transfer"] is True


async def test_internal_is_refused_as_a_split_parts_category(client: AsyncClient, db_session: AsyncSession) -> None:
    """#1956: a split part is a destination too, and `_validate_splits` took `cat_internal` for one."""
    await _accounts(db_session)
    resp = await client.patch(
        "/api/v1/transactions/t_bank_row",
        json={"splits": [{"category_id": "cat_internal", "amount": -5.0},
                         {"category_id": "cat_groceries", "amount": -7.5}]},
    )
    assert resp.status_code == 422, resp.text
    assert "conclusion" in resp.json()["detail"]
    db_session.expire_all()
    row = await db_session.get(Transaction, "t_bank_row")
    assert row is not None and row.splits is None, "a refused split is not stored"
