"""A leg the reader marked as a transfer by hand keeps that mark when its other leg is freed (#1982).

The matcher pairs a payment out with a payment in the reader marked as a transfer by hand: the
reader's row keeps its own flags and only gets the link. When the reader then said the payment out
was no transfer, filed it under a category or hid it, `_unlink_transfer_pair` freed the partner as if
the link had made it a transfer: its flag came down, it left the transfer bucket, and since #1586 it
lost the override and the lock too and was handed back to the engine. The reader's own mark on the
other row was gone, though the reader never touched that row.

A partner keeps its own mark now when the link was the matcher's. A link the reader made (#1075)
marked both rows, so freeing one still hands the other back to the engine (#1586).
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_DAY = date(2026, 7, 1)


async def _the_matcher_pairs_a_row_marked_by_hand(client: AsyncClient, db: AsyncSession) -> None:
    db.add_all([
        Account(id="cur_1982", iban="NL00PAIR0000019821", name="Current", balance=1000.0, currency="EUR",
                is_active=True, is_manual=False),
        Account(id="sav_1982", iban="NL00PAIR0000019822", name="Savings", balance=5000.0, currency="EUR",
                is_active=True, is_manual=False),
    ])
    await db.flush()
    db.add_all([
        Transaction(id="out_1982", account_id="cur_1982", booking_date=_DAY, value_date=_DAY, amount=-750.0,
                    currency="EUR", counterparty_name="Own savings", counterparty_iban="NL00PAIR0000019822",
                    description="To savings", is_internal_transfer=False, is_manual_override=False),
        Transaction(id="in_1982", account_id="sav_1982", booking_date=_DAY, value_date=_DAY, amount=750.0,
                    currency="EUR", counterparty_name="Own current", counterparty_iban="NL00PAIR0000019821",
                    description="From current", is_internal_transfer=False, is_manual_override=False),
    ])
    await db.commit()
    marked = await client.patch("/api/v1/transactions/in_1982", json={"is_internal_transfer": True})
    assert marked.status_code == 200, marked.text
    await match_internal_transfers(db)
    out = await db.get(Transaction, "out_1982")
    assert out is not None and out.matched_transfer_id == "in_1982"
    out.category_id = CAT_INTERNAL  # as the engine files a transfer after the pass
    await db.commit()
    db.expire_all()
    incoming = await db.get(Transaction, "in_1982")
    assert incoming is not None and incoming.matched_transfer_id == "out_1982", "the matcher linked the two"


async def _the_readers_mark_stands(db: AsyncSession) -> None:
    db.expire_all()
    incoming = await db.get(Transaction, "in_1982")
    out = await db.get(Transaction, "out_1982")
    assert incoming is not None and out is not None
    assert incoming.matched_transfer_id is None and out.matched_transfer_id is None, "the link is gone"
    assert (
        incoming.is_internal_transfer,
        incoming.category_id,
        incoming.is_manual_override,
        incoming.is_locked_by_user,
    ) == (True, CAT_INTERNAL, True, True), "the reader's own mark on the other row stands"


async def test_saying_the_other_leg_is_no_transfer_keeps_the_readers_mark(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _the_matcher_pairs_a_row_marked_by_hand(client, db_session)

    response = await client.patch("/api/v1/transactions/out_1982", json={"is_internal_transfer": False})

    assert response.status_code == 200, response.text
    await _the_readers_mark_stands(db_session)
    # And the next pass leaves the two apart: the row the reader refused carries the refusal.
    await match_internal_transfers(db_session)
    await db_session.commit()
    await _the_readers_mark_stands(db_session)


async def test_filing_the_other_leg_under_a_category_keeps_the_readers_mark(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _the_matcher_pairs_a_row_marked_by_hand(client, db_session)

    response = await client.patch("/api/v1/transactions/out_1982", json={"category_id": "cat_groceries"})

    assert response.status_code == 200, response.text
    await _the_readers_mark_stands(db_session)


async def test_hiding_the_other_leg_keeps_the_readers_mark(client: AsyncClient, db_session: AsyncSession) -> None:
    await _the_matcher_pairs_a_row_marked_by_hand(client, db_session)

    response = await client.post("/api/v1/transactions/out_1982/hide")

    assert response.status_code == 200, response.text
    await _the_readers_mark_stands(db_session)


async def test_a_link_the_reader_made_still_hands_the_other_leg_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The pick (#1075) marked both rows itself; taking the mark off one hands the other back (#1586)."""
    await _the_matcher_pairs_a_row_marked_by_hand(client, db_session)
    await client.patch("/api/v1/transactions/out_1982", json={"is_internal_transfer": False})
    picked = await client.post("/api/v1/transactions/out_1982/transfer-partner", json={"partner_id": "in_1982"})
    assert picked.status_code == 200, picked.text

    response = await client.patch("/api/v1/transactions/in_1982", json={"is_internal_transfer": False})

    assert response.status_code == 200, response.text
    db_session.expire_all()
    out = await db_session.get(Transaction, "out_1982")
    assert out is not None
    assert (out.matched_transfer_id, out.is_internal_transfer) == (None, False)
    assert (out.is_manual_override, out.is_locked_by_user) == (False, False), "handed back to the engine"
