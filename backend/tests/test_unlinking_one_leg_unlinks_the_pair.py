"""Unlinking one leg of a transfer pair unlinks the other (#1019).

`PATCH … {"is_internal_transfer": false}` — and the two other paths that lower the flag, a
reset to the engine's default and filing the row under a real category — touched only the row
itself: the partner kept its flag AND its link, the row kept its link too. Nothing repaired that:
the matcher skipped the partner as "already matched", cashflow excluded the partner while it
counted the row, reconciliation counted the partner as paired, the table drew the partner's arrow
to the row's account. One click, and a cashflow figure that counts one leg and excludes the other.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL
from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def _pair(db: AsyncSession, *, override_on_out: bool = False, default_category: str | None = None) -> None:
    db.add_all([
        Account(id="cur", iban="NL00PAIR0000000001", name="Current", balance=1000.0, currency="EUR", is_active=True, is_manual=False),
        Account(id="sav", iban="NL00PAIR0000000002", name="Savings", balance=5000.0, currency="EUR", is_active=True, is_manual=False),
    ])
    await db.flush()
    db.add_all([
        Transaction(id="leg_out", account_id="cur", booking_date=date(2026, 7, 1), value_date=date(2026, 7, 1), amount=-750.0,
                    currency="EUR", counterparty_name="Own savings", description="To savings", category_id=CAT_INTERNAL,
                    is_internal_transfer=True, is_manual_override=override_on_out, matched_transfer_id="leg_in",
                    default_category_id=default_category),
        Transaction(id="leg_in", account_id="sav", booking_date=date(2026, 7, 1), value_date=date(2026, 7, 1), amount=750.0,
                    currency="EUR", counterparty_name="Own current", description="From current", category_id=CAT_INTERNAL,
                    is_internal_transfer=True, is_manual_override=False, matched_transfer_id="leg_out"),
    ])
    await db.commit()


async def _legs(db: AsyncSession) -> tuple[Transaction, Transaction]:
    db.expire_all()
    out, incoming = await db.get(Transaction, "leg_out"), await db.get(Transaction, "leg_in")
    assert out is not None and incoming is not None
    return out, incoming


async def test_saying_not_internal_on_one_leg_frees_both(client: AsyncClient, db_session: AsyncSession) -> None:
    await _pair(db_session)

    response = await client.patch("/api/v1/transactions/leg_out", json={"is_internal_transfer": False})

    assert response.status_code == 200, response.text
    out, incoming = await _legs(db_session)
    assert out.is_internal_transfer is False and out.matched_transfer_id is None
    assert incoming.is_internal_transfer is False and incoming.matched_transfer_id is None, "the partner is freed too"
    assert incoming.category_id != CAT_INTERNAL, "and no longer files under the transfer bucket"
    assert out.is_manual_override is True and incoming.is_manual_override is False, "only the leg the reader touched carries the override"
    # The override is the refusal the matcher reads; the lock is not kept (#1742): the reader said
    # what the row is not, not what it is, so its category is asked on the question screen.
    assert out.is_locked_by_user is False and out.category_id == "cat_uncategorized"


async def test_filing_one_leg_under_a_real_category_frees_the_partner(client: AsyncClient, db_session: AsyncSession) -> None:
    await _pair(db_session)

    response = await client.patch("/api/v1/transactions/leg_out", json={"category_id": "cat_groceries"})

    assert response.status_code == 200, response.text
    out, incoming = await _legs(db_session)
    assert out.category_id == "cat_groceries" and out.matched_transfer_id is None
    assert incoming.is_internal_transfer is False and incoming.matched_transfer_id is None


async def test_a_reset_that_lowers_the_flag_frees_the_partner(client: AsyncClient, db_session: AsyncSession) -> None:
    await _pair(db_session, override_on_out=True, default_category="cat_groceries")

    response = await client.patch("/api/v1/transactions/leg_out", json={"reset_to_default": True})

    assert response.status_code == 200, response.text
    out, incoming = await _legs(db_session)
    assert out.is_internal_transfer is False and out.matched_transfer_id is None
    assert incoming.is_internal_transfer is False and incoming.matched_transfer_id is None


async def test_confirming_the_flag_leaves_the_pair_linked(client: AsyncClient, db_session: AsyncSession) -> None:
    await _pair(db_session)

    response = await client.patch("/api/v1/transactions/leg_out", json={"is_internal_transfer": True})

    assert response.status_code == 200, response.text
    out, incoming = await _legs(db_session)
    assert out.matched_transfer_id == "leg_in" and incoming.matched_transfer_id == "leg_out"
    assert incoming.is_internal_transfer is True
