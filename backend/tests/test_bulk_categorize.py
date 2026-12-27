"""Bulk-categorise endpoint: one category → many transactions, learning like N single edits."""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.categorization_governance import CategorizationFeedback
from app.models.category_memory import CategoryMemory
from app.models.merchant import MerchantAlias
from app.models.transaction import Transaction


async def _seed_txn(
    db: AsyncSession,
    id_: str,
    name: str,
    *,
    category_id: str = "cat_uncategorized",
    internal: bool = False,
) -> None:
    db.add(
        Transaction(
            id=id_,
            account_id=None,
            booking_date=date(2026, 5, 1),
            amount=-12.0,
            currency="EUR",
            counterparty_name=name,
            category_id=category_id,
            categorization_source="dictionary",
            is_internal_transfer=internal,
            is_manual_override=False,
        )
    )


@pytest.mark.asyncio
async def test_bulk_categorize_updates_and_locks(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_txn(db_session, "b1", "Shop A")
    await _seed_txn(db_session, "b2", "Shop B")
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ["b1", "b2"], "category_id": "cat_groceries", "remember": True},
    )
    assert r.status_code == 200
    assert r.json() == {"updated": 2}

    db_session.expire_all()
    for tid in ("b1", "b2"):
        tx = await db_session.get(Transaction, tid)
        assert tx is not None
        assert tx.category_id == "cat_groceries"
        assert tx.is_manual_override is True
        assert tx.is_locked_by_user is True


@pytest.mark.asyncio
async def test_bulk_categorize_learns_like_single_edit(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # A deliberate bulk action must promote the same learning signals as a single edit:
    # a CategoryMemory row + a 'user' merchant alias for the counterparty.
    await _seed_txn(db_session, "b3", "Buurtsuper XYZ")
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ["b3"], "category_id": "cat_groceries", "remember": True},
    )
    assert r.status_code == 200

    db_session.expire_all()
    mem = (
        await db_session.execute(
            select(CategoryMemory).where(CategoryMemory.key_value == "buurtsuperxyz")
        )
    ).scalars().all()
    assert mem and all(m.category_id == "cat_groceries" for m in mem)
    alias = (
        await db_session.execute(
            select(MerchantAlias).where(MerchantAlias.search_string == "buurtsuper xyz")
        )
    ).scalars().all()
    assert alias and all(a.category_id == "cat_groceries" for a in alias)


@pytest.mark.asyncio
async def test_bulk_categorize_skips_internal_transfers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_txn(db_session, "b4", "Own transfer", category_id="cat_internal", internal=True)
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ["b4"], "category_id": "cat_groceries", "remember": True},
    )
    assert r.status_code == 200
    assert r.json() == {"updated": 0}

    db_session.expire_all()
    tx = await db_session.get(Transaction, "b4")
    assert tx is not None and tx.category_id == "cat_internal"  # untouched


@pytest.mark.asyncio
async def test_bulk_categorize_unknown_category_404(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_txn(db_session, "b5", "Shop C")
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ["b5"], "category_id": "cat_does_not_exist", "remember": True},
    )
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_bulk_categorize_unknown_transaction_404(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An unknown transaction id 404s (consistent with the sibling merge/unmerge/explain
    endpoints) and is atomic — the valid row in the same call is left untouched."""
    await _seed_txn(db_session, "b6", "Shop D")
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ["b6", "missing_id"], "category_id": "cat_groceries", "remember": True},
    )
    assert r.status_code == 404

    db_session.expire_all()
    tx = await db_session.get(Transaction, "b6")
    assert tx is not None
    assert tx.category_id == "cat_uncategorized"  # nothing written
    assert tx.is_manual_override is False


@pytest.mark.asyncio
async def test_bulk_categorize_empty_selection_422(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    r = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": [], "category_id": "cat_groceries", "remember": True},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_bulk_categorize_large_selection_schedules_retrain(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # A substantial cleanup (>= threshold) schedules a background ML retrain; with too little data
    # the retrain is a no-op, so the request must still succeed cleanly.
    ids = [f"c{i}" for i in range(6)]
    for i in ids:
        await _seed_txn(db_session, i, f"Shop {i}")
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ids, "category_id": "cat_groceries", "remember": True},
    )
    assert r.status_code == 200
    assert r.json() == {"updated": 6}


@pytest.mark.asyncio
async def test_bulk_categorize_can_assign_without_making_a_rule(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The other half of the contract above, and the reason the parameter exists.

    Assigning and remembering are two acts: one is about the transactions that are here, the other
    about the ones still to come. This endpoint used to do both on every call, so a screen could
    not offer "put these here, but do not make a rule of it" — and the control drawn for it would
    have been decoration, ticked or not.

    What `remember: false` still does is the point of the pairing: the rows ARE assigned and ARE
    locked as a deliberate manual choice. What it does not do is teach — no feedback row, no
    counterparty memory, no merchant alias — so nothing proposes this category for the next
    transaction from the same shop.
    """
    await _seed_txn(db_session, "b7", "Eenmalig Cadeau BV")
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ["b7"], "category_id": "cat_groceries", "remember": False},
    )
    assert r.status_code == 200
    assert r.json() == {"updated": 1}

    db_session.expire_all()
    tx = await db_session.get(Transaction, "b7")
    assert tx is not None
    assert tx.category_id == "cat_groceries", "the assignment is not what was opted out of"
    assert tx.is_manual_override is True
    assert tx.is_locked_by_user is True

    memory = (
        await db_session.execute(
            select(CategoryMemory).where(CategoryMemory.key_value == "eenmaligcadeaubv")
        )
    ).scalars().all()
    assert memory == [], "a memory row is a rule about the next transaction"
    alias = (
        await db_session.execute(
            select(MerchantAlias).where(MerchantAlias.search_string == "eenmalig cadeau bv")
        )
    ).scalars().all()
    assert alias == []
    feedback = (
        await db_session.execute(
            select(CategorizationFeedback).where(CategorizationFeedback.transaction_id == "b7")
        )
    ).scalars().all()
    assert feedback == []


@pytest.mark.asyncio
async def test_bulk_categorize_requires_the_caller_to_say_which(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """No default, deliberately. A default that repeated the old always-teach behaviour would let
    any caller that forgot the field keep teaching silently — the exact fault being repaired here,
    wearing a shape nobody would notice."""
    await _seed_txn(db_session, "b8", "Something")
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ["b8"], "category_id": "cat_groceries"},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("writer", ["patch", "bulk"])
async def test_the_two_write_paths_agree_about_the_internal_bucket(
    client: AsyncClient, db_session: AsyncSession, writer: str
) -> None:
    """THE DISAGREEMENT, AS ONE SPEC — issue #357.

    `cat_internal` is what the transfer matcher CONCLUDES, and the category is its label. The
    single-row PATCH used to accept it as a destination and raise `is_internal_transfer` with it;
    bulk-categorise wrote the category and left the flag alone. Same request, two endpoints, two
    different rows — and the difference is not cosmetic: a flagged row is excluded from every
    spend aggregate, so one of them was labelled a transfer while still counting as spending.

    Parametrised over the writer rather than written twice, because the contract belongs to the
    pair. What is asserted is the invariant neither path may break: the label and the flag say the
    same thing about a row, whichever door the write came through.
    """
    await _seed_txn(db_session, "b_agree", "Own transfer")
    await db_session.commit()

    if writer == "patch":
        r = await client.patch(
            "/api/v1/transactions/b_agree", json={"category_id": "cat_internal"}
        )
    else:
        r = await client.post(
            "/api/v1/transactions/bulk-categorize",
            json={"transaction_ids": ["b_agree"], "category_id": "cat_internal", "remember": True},
        )

    assert r.status_code == 422, r.text
    assert "conclusion" in r.json()["detail"]

    db_session.expire_all()
    tx = await db_session.get(Transaction, "b_agree")
    assert tx is not None
    assert (tx.category_id == "cat_internal") == tx.is_internal_transfer
    # Refused means refused: no partial write, no override, no lock.
    assert tx.category_id == "cat_uncategorized"
    assert tx.is_internal_transfer is False
    assert tx.is_manual_override is False


@pytest.mark.asyncio
async def test_the_documented_way_in_still_works(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Refusing the category must not close the door the app actually uses: the explicit field
    still sets both halves together, which is the direction that was always right."""
    await _seed_txn(db_session, "b_flag", "Own transfer")
    await db_session.commit()

    r = await client.patch(
        "/api/v1/transactions/b_flag", json={"is_internal_transfer": True}
    )

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["is_internal_transfer"] is True
    assert body["category_id"] == "cat_internal"


@pytest.mark.asyncio
async def test_filing_an_internal_row_under_a_real_category_lowers_the_flag(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The half of the old coupling that was load-bearing, kept. A reader who re-files a matched
    transfer as Groceries is overruling the matcher; leaving the flag up would keep the row out of
    the very total they just filed it into."""
    await _seed_txn(db_session, "b_down", "Own transfer", category_id="cat_internal", internal=True)
    await db_session.commit()

    r = await client.patch(
        "/api/v1/transactions/b_down", json={"category_id": "cat_groceries"}
    )

    assert r.status_code == 200, r.text
    assert r.json()["is_internal_transfer"] is False
    assert r.json()["category_id"] == "cat_groceries"
