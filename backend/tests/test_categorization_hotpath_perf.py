"""Performance-path regression tests for the categorization batch loop.

These cover the preload / memoization fast paths (P1-3) and the
``record_decisions_batch`` rewrite-skip (P1-5). They assert that the optimized batch run
produces exactly the same category assignments and decision rows as the
unoptimized per-row path would.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.categorization_governance import CategorizationDecision
from app.models.category import Category
from app.services import merchant_lookup
from app.services.categorization import apply_categorization
from app.services.category_memory import (
    lookup_category,
    preload_memory_index,
    remember_override,
)
from app.services.merchant_lookup import CAT_CASH, MerchantMatch, lookup_merchant_match
from tests.test_engine import _account, _txn
from tests.test_merchant_lookup import _seed as _seed_alias


@pytest.mark.asyncio
async def test_preload_memory_index_matches_per_row_lookup(
    db_session: AsyncSession,
) -> None:
    db_session.add_all(
        [Category(id="cat_a", name="Cat A"), Category(id="cat_b", name="Cat B")]
    )
    acc = _account("acc_pre", "NL01PRE0000000001")
    db_session.add(acc)
    # Two distinct counterparties → not shared; learn one category each.
    tx_a = _txn(
        "tx_pre_a",
        account_id="acc_pre",
        amount=-10.0,
        booking_date=date(2026, 5, 1),
        counterparty_iban="NL10MEM0000000010",
        counterparty_name="Merchant Alpha",
    )
    tx_b = _txn(
        "tx_pre_b",
        account_id="acc_pre",
        amount=-20.0,
        booking_date=date(2026, 5, 2),
        counterparty_iban="NL20MEM0000000020",
        counterparty_name="Merchant Beta",
    )
    db_session.add_all([tx_a, tx_b])
    await db_session.flush()

    await remember_override(db_session, tx_a, "cat_a")
    await remember_override(db_session, tx_b, "cat_b")
    await db_session.flush()

    index = await preload_memory_index(db_session)

    for cp_iban, cp_name in [
        ("NL10MEM0000000010", "Merchant Alpha"),
        ("NL20MEM0000000020", "Merchant Beta"),
        (None, "merchant alpha"),
        ("NL99MEM0000000099", "Unknown Merchant"),
    ]:
        per_row = await lookup_category(db_session, cp_iban, cp_name)
        preloaded = await lookup_category(
            db_session, cp_iban, cp_name, memory_index=index
        )
        assert per_row == preloaded


@pytest.mark.asyncio
async def test_batch_categorization_identical_with_repeated_counterparties(
    db_session: AsyncSession,
) -> None:
    db_session.add(Category(id="cat_groc", name="Groceries"))
    acc = _account("acc_batch", "NL01BAT0000000001")
    db_session.add(acc)

    learned = _txn(
        "tx_learn",
        account_id="acc_batch",
        amount=-15.0,
        booking_date=date(2026, 5, 1),
        counterparty_iban="NL30MEM0000000030",
        counterparty_name="Supermarkt X",
    )
    db_session.add(learned)
    await db_session.flush()
    await remember_override(db_session, learned, "cat_groc")
    await db_session.flush()

    # Many transactions from the same counterparty exercise the memoization
    # paths (memory index, shared-IBAN cache, merchant cache).
    batch = [
        _txn(
            f"tx_batch_{i:03d}",
            account_id="acc_batch",
            amount=-15.0,
            booking_date=date(2026, 5, 5),
            counterparty_iban="NL30MEM0000000030",
            counterparty_name="Supermarkt X",
        )
        for i in range(20)
    ]
    db_session.add_all(batch)
    await db_session.flush()

    changed = await apply_categorization(db_session, batch)
    await db_session.flush()

    assert changed == 20
    for tx in batch:
        assert tx.category_id == "cat_groc"


@pytest.mark.asyncio
async def test_record_decision_skips_rewrite_when_unchanged(
    db_session: AsyncSession,
) -> None:
    db_session.add(Category(id="cat_groc2", name="Groceries 2"))
    acc = _account("acc_rec", "NL01REC0000000001")
    db_session.add(acc)
    learned = _txn(
        "tx_rec_learn",
        account_id="acc_rec",
        amount=-15.0,
        booking_date=date(2026, 5, 1),
        counterparty_iban="NL40MEM0000000040",
        counterparty_name="Supermarkt Y",
    )
    target = _txn(
        "tx_rec_target",
        account_id="acc_rec",
        amount=-15.0,
        booking_date=date(2026, 5, 6),
        counterparty_iban="NL40MEM0000000040",
        counterparty_name="Supermarkt Y",
    )
    db_session.add_all([learned, target])
    await db_session.flush()
    await remember_override(db_session, learned, "cat_groc2")
    await db_session.flush()

    # First pass creates exactly one decision row.
    await apply_categorization(db_session, [target])
    await db_session.flush()

    decision = await db_session.scalar(
        select(CategorizationDecision).where(
            CategorizationDecision.transaction_id == "tx_rec_target"
        )
    )
    assert decision is not None
    original_id = decision.id
    original_decided_at = decision.decided_at

    # Second identical pass: outcome unchanged → no DELETE+INSERT, same row.
    await apply_categorization(db_session, [target])
    await db_session.flush()

    rows = (
        await db_session.execute(
            select(CategorizationDecision).where(
                CategorizationDecision.transaction_id == "tx_rec_target"
            )
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].id == original_id
    assert rows[0].decided_at == original_decided_at

    count = await db_session.scalar(
        select(func.count(CategorizationDecision.id)).where(
            CategorizationDecision.transaction_id == "tx_rec_target"
        )
    )
    assert count == 1


@pytest.mark.asyncio
async def test_merchant_cache_ignores_a_description_the_lookup_never_reads(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1378: the dictionary cache was keyed on the statement line too, and that line differs on
    nearly every row, so a re-sort looked the same shop up again for nearly every payment. The
    description stays in the key where the lookup reads it: a cash-withdrawal marker, and a name
    that gives the search nothing (a payment channel), whose description is searched instead."""
    await _seed_alias(db_session, "bakkerij jansen", "cat_groceries")
    await _seed_alias(db_session, "slagerij pieters", "cat_dining")

    uncached = merchant_lookup._lookup_merchant_uncached
    calls = {"n": 0}

    async def _counting(
        db: AsyncSession, iban: str | None, name: str | None, description: str | None = None
    ) -> MerchantMatch | None:
        calls["n"] += 1
        return await uncached(db, iban, name, description)

    monkeypatch.setattr(merchant_lookup, "_lookup_merchant_uncached", _counting)
    cache: dict[tuple[str | None, str | None, str | None], MerchantMatch | None] = {}

    # A named shop: a different statement line every time, and the same answer every time.
    for line in ("BEA 12:01 PAS 301", "BEA 17:44 PAS 301", "BEA 09:13 PAS 301"):
        match = await lookup_merchant_match(db_session, None, "Bakkerij Jansen", line, cache=cache)
        assert match is not None and match.category_id == "cat_groceries"
    assert calls["n"] == 1, f"{calls['n']} lookups for one shop"

    # A payment channel: the shop is in the description, so each line is its own lookup.
    first = await lookup_merchant_match(db_session, None, "Tikkie", "Bakkerij Jansen", cache=cache)
    second = await lookup_merchant_match(db_session, None, "Tikkie", "Slagerij Pieters", cache=cache)
    assert first is not None and first.category_id == "cat_groceries"
    assert second is not None and second.category_id == "cat_dining"

    # The cash marker in the description decides, whatever the name says.
    cash = await lookup_merchant_match(
        db_session, None, "Bakkerij Jansen", "GEA, Betaalpas | SCHIPHOL", cache=cache
    )
    assert cash is not None and cash.category_id == CAT_CASH
