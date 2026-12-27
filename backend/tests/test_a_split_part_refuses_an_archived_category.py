"""A split part is not filed under an archived category (#2148, item 2).

An archived category receives no new rows (#1968): `patch_transaction` refuses one for the row
itself (#2115). `_validate_splits` refused only `cat_internal` and an unknown id, so a PATCH with
splits filed part of the row's money under an archived category all the same. A part that was
already on the row under that category stays, as the row's own category stays (the archive's
promise): sending the split again, a note changed, is not a new filing.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_ARCHIVED = "cat_klusjes_2148"
_LATER = "cat_tuin_2148"


async def _ledger(client: AsyncClient, db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_bank_2148", iban="NL91BANK0000002148", name="Betaal", balance=500.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db.flush()
    db.add(
        Transaction(
            id="t_split_2148", account_id="acc_bank_2148", booking_date=date(2026, 9, 10),
            value_date=date(2026, 9, 10), amount=-12.5, currency="EUR",
            counterparty_name="Bouwmarkt", is_internal_transfer=False,
        )
    )
    await db.commit()
    for cid, name in ((_ARCHIVED, "Klusjes"), (_LATER, "Tuin")):
        created = await client.post("/api/v1/categories", json={"id": cid, "name": name})
        assert created.status_code == 201, created.text


async def _archive(client: AsyncClient, cid: str) -> None:
    resp = await client.delete(f"/api/v1/categories/{cid}")
    assert resp.status_code == 204, resp.text


async def _stored_splits(db: AsyncSession) -> list[dict] | None:
    db.expire_all()
    row = await db.get(Transaction, "t_split_2148")
    assert row is not None
    return row.splits


async def test_a_split_part_under_an_archived_category_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(client, db_session)
    await _archive(client, _ARCHIVED)

    resp = await client.patch(
        "/api/v1/transactions/t_split_2148",
        json={"splits": [{"category_id": _ARCHIVED, "amount": -5.0},
                         {"category_id": "cat_groceries", "amount": -7.5}]},
    )

    assert resp.status_code == 422, resp.text
    assert "archived" in resp.json()["detail"] and _ARCHIVED in resp.json()["detail"]
    assert await _stored_splits(db_session) is None, "a refused split is not stored"


async def test_a_part_already_on_the_row_keeps_its_archived_category(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(client, db_session)
    first = await client.patch(
        "/api/v1/transactions/t_split_2148",
        json={"splits": [{"category_id": _ARCHIVED, "amount": -5.0},
                         {"category_id": "cat_groceries", "amount": -7.5}]},
    )
    assert first.status_code == 200, first.text
    await _archive(client, _ARCHIVED)

    again = await client.patch(
        "/api/v1/transactions/t_split_2148",
        json={"splits": [{"category_id": _ARCHIVED, "amount": -6.0, "note": "verf"},
                         {"category_id": "cat_groceries", "amount": -6.5}]},
    )

    assert again.status_code == 200, again.text
    stored = await _stored_splits(db_session)
    assert stored is not None and {part["category_id"] for part in stored} == {_ARCHIVED, "cat_groceries"}


async def test_a_new_part_under_another_archived_category_is_refused_beside_a_kept_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(client, db_session)
    first = await client.patch(
        "/api/v1/transactions/t_split_2148",
        json={"splits": [{"category_id": _ARCHIVED, "amount": -5.0},
                         {"category_id": "cat_groceries", "amount": -7.5}]},
    )
    assert first.status_code == 200, first.text
    await _archive(client, _ARCHIVED)
    await _archive(client, _LATER)

    resp = await client.patch(
        "/api/v1/transactions/t_split_2148",
        json={"splits": [{"category_id": _ARCHIVED, "amount": -5.0},
                         {"category_id": _LATER, "amount": -7.5}]},
    )

    assert resp.status_code == 422, resp.text
    assert _LATER in resp.json()["detail"] and _ARCHIVED not in resp.json()["detail"]
    stored = await _stored_splits(db_session)
    assert stored is not None and {part["category_id"] for part in stored} == {_ARCHIVED, "cat_groceries"}
