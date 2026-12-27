"""A hard category delete reads the split parts, not only `Transaction.category_id` (#1024).

`splits` is FK-less JSON: a list of parts, each carrying its own `category_id`, written by the
PATCH route with write-time validation and summed verbatim by `money_agg.category_totals_eur`.
The hard-delete guard checked `Transaction.category_id` and the rules, and the word `splits` did
not occur in the endpoint — so a category that lived in split parts alone could be deleted, and
the breakdown then summed money under a dead id. The UI never sends `?hard=true`; this is the API's
own hole, closed with the same third 409 the other two links get.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction


async def _category(client: AsyncClient, name: str) -> str:
    created = await client.post(
        "/api/v1/categories", json={"name": name, "icon": "tag", "monthly_budget": 0}
    )
    assert created.status_code in (200, 201), created.text
    return str(created.json()["id"])


async def _split_row(db: AsyncSession, part_category: str, row_id: str) -> None:
    db.add(
        Account(
            id=f"acc_{row_id}", iban=f"NL91TEST{row_id.upper():>10}"[:18], name="Split",
            balance=0.0, currency="EUR", is_active=True, is_manual=False,
        )
    )
    db.add(
        Transaction(
            id=row_id, account_id=f"acc_{row_id}", booking_date=date(2026, 9, 1),
            value_date=date(2026, 9, 1), amount=-30.0, currency="EUR",
            counterparty_name="Split shop", category_id="cat_groceries",
            splits=[
                {"category_id": "cat_groceries", "amount": -20.0},
                {"category_id": part_category, "amount": -10.0},
            ],
        )
    )
    await db.commit()


@pytest.mark.asyncio
async def test_a_category_that_lives_only_in_a_split_part_cannot_be_hard_deleted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cat_id = await _category(client, "Split-only")
    await _split_row(db_session, cat_id, "t_split_only")

    resp = await client.delete(f"/api/v1/categories/{cat_id}", params={"hard": "true"})
    assert resp.status_code == 409, resp.text
    assert "split part" in resp.json()["detail"]

    # The soft delete (archive) is untouched: it never removes the row the part points at.
    archived = await client.delete(f"/api/v1/categories/{cat_id}")
    assert archived.status_code in (200, 204), archived.text


@pytest.mark.asyncio
async def test_a_category_no_split_part_names_can_still_be_hard_deleted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The third guard reads the parts and nothing else: an unrelated split does not block."""
    cat_id = await _category(client, "Unused")
    await _split_row(db_session, "cat_fixed_costs", "t_split_other")

    resp = await client.delete(f"/api/v1/categories/{cat_id}", params={"hard": "true"})
    assert resp.status_code == 204, resp.text
