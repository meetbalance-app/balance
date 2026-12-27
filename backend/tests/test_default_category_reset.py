"""Default-category memory: a manual override captures the auto category and is reversible.

Reset-to-automatic must (a) restore the remembered automatic category, (b) keep the row's
"auto-categorised" cue (source/confidence are preserved, never wiped), and (c) be permanent —
it retracts the learning signals (CategoryMemory + 'user' merchant alias) the override promoted,
so the engine does not silently re-apply the overridden category on the next recategorize.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category_memory import CategoryMemory
from app.models.merchant import Merchant, MerchantAlias
from app.models.rule import Rule
from app.models.transaction import Transaction


async def _seed(db: AsyncSession, **txn_kwargs) -> None:
    db.add(Account(id="acc1", iban="NL00TEST0000000001", name="Test", balance=0.0, currency="EUR", is_active=True))
    db.add(
        Transaction(
            id="t1",
            account_id="acc1",
            booking_date=date(2026, 5, 1),
            amount=-10.0,
            currency="EUR",
            counterparty_name="Test Shop",
            is_internal_transfer=False,
            **txn_kwargs,
        )
    )
    await db.commit()


async def _memory_for(db: AsyncSession, name_token: str) -> list[CategoryMemory]:
    rows = (await db.execute(select(CategoryMemory).where(CategoryMemory.key_value == name_token))).scalars().all()
    return list(rows)


async def _alias_for(db: AsyncSession, search_string: str) -> list[MerchantAlias]:
    rows = (await db.execute(select(MerchantAlias).where(MerchantAlias.search_string == search_string))).scalars().all()
    return list(rows)


@pytest.mark.asyncio
async def test_override_captures_default_and_reset_restores(client: AsyncClient, db_session: AsyncSession) -> None:
    # Auto-categorised as groceries (default + source set by the engine). SINCE #1354 THE RESET
    # ASKS THE ENGINE AGAIN, through the cut, rather than restoring the frozen default and learning
    # it as the reader's own alias — so the engine needs a signal for this row: a rule of the
    # reader's, which the cut never holds back.
    db_session.add(Rule(pattern="test shop", match_field="counterparty_name", category_id="cat_groceries",
                        priority=10, is_active=True))
    await _seed(
        db_session,
        category_id="cat_groceries",
        default_category_id="cat_groceries",
        categorization_source="dictionary",
        is_manual_override=False,
    )

    r = await client.patch("/api/v1/transactions/t1", json={"category_id": "cat_dining"})
    assert r.status_code == 200
    data = r.json()
    assert data["category_id"] == "cat_dining"
    assert data["is_manual_override"] is True
    assert data["default_category_id"] == "cat_groceries"  # the auto category is remembered

    r2 = await client.patch("/api/v1/transactions/t1", json={"reset_to_default": True})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["category_id"] == "cat_groceries"  # restored — by the engine this time
    assert d2["is_manual_override"] is False
    assert d2["is_locked_by_user"] is False
    # Bug 1: the row reads as automatically categorised (it is NOT blanked to a source-less row);
    # the source is the stage that filed it now.
    assert d2["categorization_source"] == "rule"


@pytest.mark.asyncio
async def test_reset_retracts_override_learning(client: AsyncClient, db_session: AsyncSession) -> None:
    # The override promotes a CategoryMemory entry + a 'user' merchant alias for the counterparty.
    # Reset must retract both so the engine won't re-apply the overridden category on next sync.
    await _seed(
        db_session,
        category_id="cat_groceries",
        default_category_id="cat_groceries",
        categorization_source="dictionary",
        is_manual_override=False,
    )

    await client.patch("/api/v1/transactions/t1", json={"category_id": "cat_dining"})
    db_session.expire_all()
    # Learning now points at the overridden category. NB the memory key ('testshop', via
    # derive_keys) and the alias search_string ('test shop', via merchant_name_variants) use
    # different normalisers — both retractions must use the matching one.
    mem = await _memory_for(db_session, "testshop")
    assert mem and all(m.category_id == "cat_dining" for m in mem)
    alias = await _alias_for(db_session, "test shop")
    assert alias and all(a.category_id == "cat_dining" for a in alias)

    await client.patch("/api/v1/transactions/t1", json={"reset_to_default": True})
    db_session.expire_all()
    # Memory is forgotten; the alias is re-pointed at the restored automatic category.
    assert await _memory_for(db_session, "testshop") == []
    alias_after = await _alias_for(db_session, "test shop")
    assert all(a.category_id == "cat_groceries" for a in alias_after)


@pytest.mark.asyncio
async def test_reset_available_when_default_equals_current(client: AsyncClient, db_session: AsyncSession) -> None:
    # A manual override onto the SAME category the engine would pick still resets (clears the
    # override and hands the row back to automation).
    db_session.add(Rule(pattern="test shop", match_field="counterparty_name", category_id="cat_groceries",
                        priority=10, is_active=True))
    await _seed(
        db_session,
        category_id="cat_groceries",
        default_category_id="cat_groceries",
        categorization_source="dictionary",
        is_manual_override=True,
        is_locked_by_user=True,
    )
    r = await client.patch("/api/v1/transactions/t1", json={"reset_to_default": True})
    assert r.status_code == 200
    d = r.json()
    assert d["category_id"] == "cat_groceries"
    assert d["is_manual_override"] is False


@pytest.mark.asyncio
async def test_reset_without_default_reruns_engine(client: AsyncClient, db_session: AsyncSession) -> None:
    # A pre-feature override has no remembered default — reset lifts the override and re-derives
    # an automatic category from the engine. With no learning signals for "Test Shop", the engine
    # falls back to uncategorized.
    await _seed(
        db_session,
        category_id="cat_dining",
        default_category_id=None,
        is_manual_override=True,
        is_locked_by_user=True,
    )
    r = await client.patch("/api/v1/transactions/t1", json={"reset_to_default": True})
    assert r.status_code == 200
    d = r.json()
    assert d["is_manual_override"] is False  # the override is lifted
    assert d["category_id"] is not None  # the engine re-derived a category


@pytest.mark.asyncio
async def test_no_default_reset_preserves_curated_alias(client: AsyncClient, db_session: AsyncSession) -> None:
    # The reset forgets only the reader's `user` aliases, with or without a remembered default: a
    # curated alias no override took over survives it (#1354).
    merchant = Merchant(clean_name="Test Shop", category_id="cat_dining", source="curated")
    db_session.add(merchant)
    await db_session.flush()
    db_session.add(
        MerchantAlias(
            merchant_id=merchant.id,
            category_id="cat_dining",
            search_string="test shop",
            alias_type="name",
            source="curated",
        )
    )
    await _seed(
        db_session, category_id="cat_dining", default_category_id=None, is_manual_override=True
    )
    r = await client.patch("/api/v1/transactions/t1", json={"reset_to_default": True})
    assert r.status_code == 200
    db_session.expire_all()
    assert await _alias_for(db_session, "test shop")  # the curated alias survives the reset


@pytest.mark.asyncio
async def test_reset_retracts_iban_learning(client: AsyncClient, db_session: AsyncSession) -> None:
    # Override on an IBAN-bearing counterparty creates IBAN-keyed learning too; reset must forget
    # the IBAN memory and re-point the IBAN alias to the restored category.
    await _seed(
        db_session,
        counterparty_iban="NL00TEST0000000099",
        category_id="cat_groceries",
        default_category_id="cat_groceries",
        categorization_source="dictionary",
        is_manual_override=False,
    )
    await client.patch("/api/v1/transactions/t1", json={"category_id": "cat_dining"})
    db_session.expire_all()
    assert await _memory_for(db_session, "NL00TEST0000000099")  # iban memory created on override
    assert await _alias_for(db_session, "NL00TEST0000000099")  # iban alias created on override

    await client.patch("/api/v1/transactions/t1", json={"reset_to_default": True})
    db_session.expire_all()
    assert await _memory_for(db_session, "NL00TEST0000000099") == []  # forgotten
    assert all(a.category_id == "cat_groceries" for a in await _alias_for(db_session, "NL00TEST0000000099"))


@pytest.mark.asyncio
async def test_reset_with_dangling_default_does_not_500(client: AsyncClient, db_session: AsyncSession) -> None:
    # If the frozen default points at a category that was later deleted, reset must not FK-fail on
    # commit; it falls back to re-deriving from the engine.
    await _seed(
        db_session,
        category_id="cat_dining",
        default_category_id="cat_ghost",  # never existed / was hard-deleted
        is_manual_override=True,
    )
    r = await client.patch("/api/v1/transactions/t1", json={"reset_to_default": True})
    assert r.status_code == 200
    d = r.json()
    assert d["is_manual_override"] is False
    assert d["category_id"] != "cat_ghost"  # not the dangling id


@pytest.mark.asyncio
async def test_back_to_automatic_teaches_no_alias_of_the_readers(client: AsyncClient, db_session: AsyncSession) -> None:
    """#1354: the reset re-learned the old default as a `user` alias — the reader's own teaching,
    which the cut never holds back — so every later row of the counterparty was filed whatever its
    code. After the reset no `user` alias for the counterparty remains."""
    await _seed(
        db_session,
        category_id="cat_groceries",
        default_category_id="cat_groceries",
        categorization_source="dictionary",
        is_manual_override=False,
    )
    await client.patch("/api/v1/transactions/t1", json={"category_id": "cat_dining"})
    await client.patch("/api/v1/transactions/t1", json={"reset_to_default": True})
    db_session.expire_all()
    assert [a for a in await _alias_for(db_session, "test shop") if a.source == "user"] == []


@pytest.mark.asyncio
async def test_a_reset_without_a_default_keeps_no_alias_of_the_readers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1354: a row with no remembered default kept the override's `user` aliases through the reset,
    so the engine filed it straight back under the overridden category, as the reader's own teaching
    the cut never holds back, and every later row of the counterparty with it."""
    await _seed(db_session, category_id=None, default_category_id=None, is_manual_override=False)
    await client.patch("/api/v1/transactions/t1", json={"category_id": "cat_dining"})
    db_session.expire_all()
    assert [a for a in await _alias_for(db_session, "test shop") if a.source == "user"]  # the override taught one

    r = await client.patch("/api/v1/transactions/t1", json={"reset_to_default": True})
    assert r.status_code == 200
    assert r.json()["category_id"] != "cat_dining"
    db_session.expire_all()
    assert [a for a in await _alias_for(db_session, "test shop") if a.source == "user"] == []
