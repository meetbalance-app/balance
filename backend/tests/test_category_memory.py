"""Tests for counterparty-based category memory (layer 3 of auto-categorisation)."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.category_memory import CategoryMemory
from app.models.transaction import Transaction
from app.services.categorization import apply_categorization, recategorize_all
from app.services.category_memory import (
    bootstrap_from_overrides,
    forget_keys,
    lookup_category,
    normalize_iban,
    normalize_name,
    remember_override,
)
from tests.test_engine import _account, _txn


def test_normalize_iban_strips_spaces_and_uppercases() -> None:
    assert normalize_iban("nl02 abna 0123 4567 89") == "NL02ABNA0123456789"
    assert normalize_iban("  ") is None
    assert normalize_iban(None) is None


def test_normalize_name_filters_short_and_special_chars() -> None:
    assert normalize_name("Albert Heijn 1234") == "albertheijn1234"
    assert normalize_name("AB") is None  # te kort
    assert normalize_name(None) is None
    assert normalize_name("   ") is None


@pytest.mark.asyncio
async def test_remember_override_skips_internal_and_uncategorized(
    db_session: AsyncSession,
) -> None:
    acc = _account("acc_mem1", "NL11TEST0000000011")
    db_session.add(acc)
    tx = _txn(
        "tx_mem1",
        account_id="acc_mem1",
        amount=-50.0,
        booking_date=date(2026, 5, 1),
        counterparty_iban="NL22TEST0000000022",
        counterparty_name="Albert Heijn",
    )
    db_session.add(tx)
    await db_session.flush()

    assert await remember_override(db_session, tx, "cat_internal") == 0
    assert await remember_override(db_session, tx, "cat_uncategorized") == 0
    assert await remember_override(db_session, tx, None) == 0

    rows = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_remember_override_then_lookup(db_session: AsyncSession) -> None:
    db_session.add(Category(id="cat_grocs", name="Boodschappen TestX"))
    acc = _account("acc_mem2", "NL12TEST0000000012")
    db_session.add(acc)
    tx = _txn(
        "tx_mem2",
        account_id="acc_mem2",
        amount=-25.0,
        booking_date=date(2026, 5, 2),
        counterparty_iban="NL02ABNA0123456789",
        counterparty_name="Albert Heijn Amsterdam",
    )
    db_session.add(tx)
    await db_session.flush()

    touched = await remember_override(db_session, tx, "cat_grocs")
    assert touched == 2  # iban + name

    # The IBAN key wins
    hit = await lookup_category(db_session, "NL02 ABNA 0123 4567 89", None)
    assert hit == "cat_grocs"

    # Name key only
    hit_name = await lookup_category(db_session, None, "albert heijn amsterdam")
    assert hit_name == "cat_grocs"

    # Unknown counterparty
    assert await lookup_category(db_session, "NL99TEST0000000099", "Onbekend") is None


@pytest.mark.asyncio
async def test_remember_override_increments_hit_count(db_session: AsyncSession) -> None:
    db_session.add(Category(id="cat_x", name="X-cat"))
    acc = _account("acc_mem3", "NL13TEST0000000013")
    db_session.add(acc)
    tx = _txn(
        "tx_mem3",
        account_id="acc_mem3",
        amount=-10.0,
        booking_date=date(2026, 5, 3),
        counterparty_iban="NL14TEST0000000014",
    )
    db_session.add(tx)
    await db_session.flush()

    await remember_override(db_session, tx, "cat_x")
    await remember_override(db_session, tx, "cat_x")
    await remember_override(db_session, tx, "cat_x")
    await db_session.flush()

    rows = (
        await db_session.execute(
            select(CategoryMemory).where(CategoryMemory.key_kind == "iban")
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].hit_count == 3


@pytest.mark.asyncio
async def test_apply_categorization_uses_memory_before_falling_back(
    db_session: AsyncSession,
) -> None:
    db_session.add(Category(id="cat_huur", name="Huur TestY"))
    acc = _account("acc_mem4", "NL15TEST0000000015")
    db_session.add(acc)

    learned_tx = _txn(
        "tx_learn",
        account_id="acc_mem4",
        amount=-800.0,
        booking_date=date(2026, 5, 1),
        counterparty_iban="NL77VERHUURBV000001",
        counterparty_name="Verhuur BV",
        is_manual_override=True,
    )
    learned_tx.category_id = "cat_huur"
    db_session.add(learned_tx)
    await db_session.flush()

    await remember_override(db_session, learned_tx, "cat_huur")
    await db_session.flush()

    # A new transaction from the same counterparty, not manual.
    new_tx = _txn(
        "tx_new",
        account_id="acc_mem4",
        amount=-800.0,
        booking_date=date(2026, 6, 1),
        counterparty_iban="NL77VERHUURBV000001",
        counterparty_name="Verhuur BV",
    )
    db_session.add(new_tx)
    await db_session.flush()

    changed = await apply_categorization(db_session, [new_tx])
    assert changed == 1
    assert new_tx.category_id == "cat_huur"


@pytest.mark.asyncio
async def test_apply_categorization_skips_manual_override(
    db_session: AsyncSession,
) -> None:
    """An override stays untouched, even when there is a memory entry."""
    db_session.add(Category(id="cat_z", name="Z-cat"))
    acc = _account("acc_mem5", "NL16TEST0000000016")
    db_session.add(acc)

    tx = _txn(
        "tx_override",
        account_id="acc_mem5",
        amount=-30.0,
        booking_date=date(2026, 5, 4),
        counterparty_iban="NL17TEST0000000017",
        is_manual_override=True,
    )
    tx.category_id = "cat_uncategorized"
    db_session.add(tx)
    await db_session.flush()

    # Add a memory entry that WOULD match.
    db_session.add(
        CategoryMemory(
            key_kind="iban",
            key_value="NL17TEST0000000017",
            category_id="cat_z",
        )
    )
    await db_session.flush()

    await apply_categorization(db_session, [tx])
    assert tx.category_id == "cat_uncategorized"


@pytest.mark.asyncio
async def test_internal_transfer_beats_memory(db_session: AsyncSession) -> None:
    """An internal transfer always takes precedence over memory."""
    db_session.add(Category(id="cat_q", name="Q-cat"))
    acc = _account("acc_mem6", "NL18TEST0000000018")
    db_session.add(acc)
    tx = _txn(
        "tx_internal",
        account_id="acc_mem6",
        amount=-100.0,
        booking_date=date(2026, 5, 5),
        counterparty_iban="NL19TEST0000000019",
        is_internal_transfer=True,
    )
    db_session.add(tx)
    db_session.add(
        CategoryMemory(
            key_kind="iban",
            key_value="NL19TEST0000000019",
            category_id="cat_q",
        )
    )
    await db_session.flush()

    await apply_categorization(db_session, [tx])
    assert tx.category_id == "cat_internal"


@pytest.mark.asyncio
async def test_forget_keys_removes_memory(db_session: AsyncSession) -> None:
    db_session.add(Category(id="cat_forget", name="Forget"))
    db_session.add(
        CategoryMemory(
            key_kind="iban",
            key_value="NL20TEST0000000020",
            category_id="cat_forget",
        )
    )
    db_session.add(
        CategoryMemory(
            key_kind="name",
            key_value="forgetme",
            category_id="cat_forget",
        )
    )
    await db_session.flush()

    removed = await forget_keys(db_session, "NL20 TEST 0000 0000 20", "Forget Me")
    assert removed == 2
    rows = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_bootstrap_from_overrides_seeds_memory_and_recategorize(
    db_session: AsyncSession,
) -> None:
    db_session.add(Category(id="cat_boot", name="Bootstrap-cat"))
    acc = _account("acc_boot", "NL21TEST0000000021")
    db_session.add(acc)

    override = _txn(
        "tx_boot_override",
        account_id="acc_boot",
        amount=-15.0,
        booking_date=date(2026, 5, 6),
        counterparty_iban="NL30VENDOR0000000001",
        counterparty_name="Vendor BV",
        is_manual_override=True,
    )
    override.category_id = "cat_boot"
    new_tx = _txn(
        "tx_boot_new",
        account_id="acc_boot",
        amount=-15.0,
        booking_date=date(2026, 6, 6),
        counterparty_iban="NL30VENDOR0000000001",
        counterparty_name="Vendor BV",
    )
    db_session.add_all([override, new_tx])
    await db_session.flush()

    stats = await bootstrap_from_overrides(db_session)
    assert stats["transactions_scanned"] == 1
    assert stats["memory_rows_touched"] == 2

    # Recategorize should now pick up the new transaction.
    await recategorize_all(db_session)
    await db_session.refresh(new_tx)
    assert new_tx.category_id == "cat_boot"


@pytest.mark.asyncio
async def test_scoped_recategorize_after_sync_would_regress_via_shared_iban_flip(
    db_session: AsyncSession,
) -> None:
    """Proof that P1-4 (scoped recategorize after sync) must stay deferred.

    A sync can change the category of a PRE-EXISTING, already-concretely-
    categorized row that is neither newly upserted, internal-transfer-flipped,
    nor currently uncategorized — purely as a side effect of inserting an
    unrelated new transaction. The mechanism is the shared-IBAN guard in
    ``category_memory._is_shared_iban``: it counts distinct merchants
    over the WHOLE transactions table, so adding a row with a new party on an
    existing IBAN flips that IBAN from "usable memory key" to "shared/ignored",
    which silently changes the memory lookup result for every prior row on that
    IBAN.

    A naive scoped set (new rows ∪ internal-flips ∪ uncategorized) excludes the
    affected pre-existing row, so a scoped recategorize would leave it stale
    while a full recategorize updates it. We assert that divergence directly:
    proving a cheap superset is NOT available, hence the full recategorize must
    remain.
    """
    shared_iban = "NL99SHARED0000000001"
    acc = _account("acc_p14", "NL98TEST0000000098")
    db_session.add(acc)

    # Pre-existing row: only counterparty on `shared_iban` so far, so the IBAN
    # is a usable memory key. Memory maps that IBAN → cat_groceries.
    existing_tx = _txn(
        "tx_p14_existing",
        account_id="acc_p14",
        amount=-20.0,
        booking_date=date(2026, 5, 2),
        counterparty_iban=shared_iban,
        counterparty_name="Merchant Alpha",
    )
    existing_tx.category_id = "cat_groceries"
    db_session.add(existing_tx)
    await db_session.flush()

    db_session.add(
        CategoryMemory(
            key_kind="iban",
            key_value=normalize_iban(shared_iban),
            category_id="cat_groceries",
            hit_count=5,
            last_seen=datetime(2026, 5, 2),
        )
    )
    await db_session.flush()

    # Baseline: with a single name on the IBAN, the existing row keeps
    # cat_groceries under a full recategorize.
    await recategorize_all(db_session, refresh_subscriptions=False)
    await db_session.refresh(existing_tx)
    assert existing_tx.category_id == "cat_groceries"

    # --- Simulate a sync that inserts ONE new, unrelated transaction that
    # happens to reuse the same IBAN with a DIFFERENT counterparty name. This
    # makes `shared_iban` shared (2 distinct names) and disables it as a key.
    new_tx = _txn(
        "tx_p14_new",
        account_id="acc_p14",
        amount=-99.0,
        booking_date=date(2026, 6, 2),
        counterparty_iban=shared_iban,
        # another party, not another spelling: since R7 the guard counts merchants by their first
        # word, so "Merchant Beta" would read as the same merchant as "Merchant Alpha"
        counterparty_name="Beta Retail",
    )
    db_session.add(new_tx)
    await db_session.flush()

    # The naive scoped set a post-sync optimisation would compute: new rows plus
    # all currently-uncategorized rows. The pre-existing groceries row is in
    # NEITHER bucket.
    uncategorized_ids = {
        row[0]
        for row in (
            await db_session.execute(
                select(Transaction.id).where(
                    Transaction.category_id.in_(["cat_uncategorized"])
                    | Transaction.category_id.is_(None)
                )
            )
        ).all()
    }
    naive_scope = {"tx_p14_new"} | uncategorized_ids
    assert "tx_p14_existing" not in naive_scope

    # Scoped recategorize over the naive set: the pre-existing row is untouched.
    await recategorize_all(
        db_session, refresh_subscriptions=False, transaction_ids=naive_scope
    )
    await db_session.refresh(existing_tx)
    scoped_result = existing_tx.category_id

    # Full recategorize (today's sync behaviour): the IBAN is now shared, so the
    # memory key no longer applies and the row falls through to ML/fallback →
    # it leaves cat_groceries.
    await recategorize_all(db_session, refresh_subscriptions=False)
    await db_session.refresh(existing_tx)
    full_result = existing_tx.category_id

    # The two strategies DISAGREE on a pre-existing row → a naive scoped set is
    # unsafe. This is the evidence backing the "keep deferred" decision.
    assert scoped_result == "cat_groceries"
    assert full_result != "cat_groceries"
    assert scoped_result != full_result


@pytest.mark.asyncio
async def test_history_bootstrap_learns_nothing_from_the_engine_s_own_output(
    db_session: AsyncSession,
) -> None:
    """The feedback loop, closed: the memory records what a PERSON decided, never what it decided.

    `bootstrap_from_consistent_history` runs after every sync that touched rows, groups every
    categorised transaction by counterparty, and at 80% agreement writes the majority into the
    memory. It never asked WHO assigned those categories — so the engine's own verdicts, and the
    output of the reader's own rules, were fed back in as if they were evidence. One payee whose
    traffic is 80% one thing then teaches that key, `remember_override` deletes the rows that
    disagree, and from the next sync onwards the memory answers before any rule is reached.

    Nothing here was decided by anyone: five rows the engine filed, and no memory may come of them.
    """
    from app.services.category_memory import bootstrap_from_consistent_history

    db_session.add(Category(id="cat_derived", name="Derived"))
    db_session.add(_account("acc_derived", "NL21TEST0000000031"))
    for n in range(5):
        tx = _txn(
            f"tx_derived_{n}",
            account_id="acc_derived",
            amount=-20.0,
            booking_date=date(2026, 5, n + 1),
            counterparty_iban="NL30DERIVED000000001",
            counterparty_name="Derived Vendor BV",
        )
        tx.category_id = "cat_derived"
        tx.is_manual_override = False
        db_session.add(tx)
    await db_session.flush()

    await bootstrap_from_consistent_history(db_session)

    rows = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_history_bootstrap_still_learns_from_what_a_person_filed(
    db_session: AsyncSession,
) -> None:
    """The guard against over-fixing: filtering must not make the bootstrap learn nothing at all."""
    from app.services.category_memory import bootstrap_from_consistent_history

    db_session.add(Category(id="cat_chosen", name="Chosen"))
    db_session.add(_account("acc_chosen", "NL21TEST0000000032"))
    for n in range(2):
        tx = _txn(
            f"tx_chosen_{n}",
            account_id="acc_chosen",
            amount=-20.0,
            booking_date=date(2026, 5, n + 1),
            counterparty_iban="NL30CHOSEN0000000001",
            counterparty_name="Chosen Vendor BV",
            is_manual_override=True,
        )
        tx.category_id = "cat_chosen"
        db_session.add(tx)
    await db_session.flush()

    await bootstrap_from_consistent_history(db_session)

    rows = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert {row.category_id for row in rows} == {"cat_chosen"}


@pytest.mark.asyncio
async def test_history_bootstrap_cannot_overwrite_what_a_person_filed(
    db_session: AsyncSession,
) -> None:
    """The sharpest edge of the loop: it did not merely ADD rows, it replaced the reader's.

    `remember_override` clears every row for a key that names a different category before writing
    its own. So a majority the engine built could delete a category the reader had chosen by hand —
    silently, on a sync. One hand-filed row against four the engine filed: the reader's stands.
    """
    from app.services.category_memory import bootstrap_from_consistent_history

    db_session.add_all([Category(id="cat_reader", name="Reader"), Category(id="cat_engine", name="Engine")])
    db_session.add(_account("acc_mixed", "NL21TEST0000000033"))
    chosen = _txn(
        "tx_mixed_chosen",
        account_id="acc_mixed",
        amount=-20.0,
        booking_date=date(2026, 5, 1),
        counterparty_iban="NL30MIXED00000000001",
        counterparty_name="Mixed Vendor BV",
        is_manual_override=True,
    )
    chosen.category_id = "cat_reader"
    db_session.add(chosen)
    for n in range(4):
        tx = _txn(
            f"tx_mixed_engine_{n}",
            account_id="acc_mixed",
            amount=-20.0,
            booking_date=date(2026, 6, n + 1),
            counterparty_iban="NL30MIXED00000000001",
            counterparty_name="Mixed Vendor BV",
        )
        tx.category_id = "cat_engine"
        db_session.add(tx)
    await db_session.flush()
    await remember_override(db_session, chosen, "cat_reader")
    await db_session.flush()

    await bootstrap_from_consistent_history(db_session)

    rows = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert {row.category_id for row in rows} == {"cat_reader"}


@pytest.mark.asyncio
async def test_prune_derived_memory_removes_what_no_person_ever_decided(
    db_session: AsyncSession,
) -> None:
    """The one-time repair for rows the loop already wrote — and both branches of it.

    Closing the loop stops NEW derived rows; it does nothing about the ones already sitting in the
    table, and those are the rows answering ahead of the reader's rules today. There is no column
    saying who taught a row (`CategoryMemory` has no `source`, and `created_at` resets on every
    confirmation), so this asks the question the other way round: is there a transaction the reader
    filed BY HAND that says this? The truth was never missing — it lives in
    `Transaction.is_manual_override`.

    SUBTRACTIVE, and deliberately: it never adds a row. A bulk edit saved with "don't remember"
    stays unremembered, because re-seeding from every override would have overruled that choice.

    Both branches, because "removes nothing" passes on a function that does nothing at all.
    """
    from app.services.category_memory import prune_derived_memory

    db_session.add_all([Category(id="cat_kept", name="Kept"), Category(id="cat_swept", name="Swept")])
    db_session.add(_account("acc_prune", "NL21TEST0000000034"))
    supported = _txn(
        "tx_prune_supported",
        account_id="acc_prune",
        amount=-20.0,
        booking_date=date(2026, 5, 1),
        counterparty_iban="NL30KEPT000000000001",
        counterparty_name="Kept Vendor BV",
        is_manual_override=True,
    )
    supported.category_id = "cat_kept"
    db_session.add(supported)
    await db_session.flush()
    await remember_override(db_session, supported, "cat_kept")

    # Written by the loop: a counterparty nobody ever filed by hand.
    db_session.add(
        CategoryMemory(key_kind="iban", key_value="NL30SWEPT00000000001", category_id="cat_swept")
    )
    db_session.add(
        CategoryMemory(key_kind="name", key_value="sweptvendorbv", category_id="cat_swept")
    )
    await db_session.flush()

    removed = await prune_derived_memory(db_session)

    assert removed == 2
    rows = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert {row.category_id for row in rows} == {"cat_kept"}


@pytest.mark.asyncio
async def test_prune_derived_memory_removes_a_row_that_contradicts_the_person(
    db_session: AsyncSession,
) -> None:
    """The key exists, but with the wrong answer on it — the shape the loop actually produced.

    `remember_override` clears a key before writing, so a majority the engine built replaced the
    reader's category rather than sitting beside it. Supporting a KEY is not enough; the category
    has to be the one a person chose.
    """
    from app.services.category_memory import prune_derived_memory

    db_session.add_all(
        [Category(id="cat_person", name="Person"), Category(id="cat_machine", name="Machine")]
    )
    db_session.add(_account("acc_contra", "NL21TEST0000000035"))
    filed = _txn(
        "tx_contra_filed",
        account_id="acc_contra",
        amount=-20.0,
        booking_date=date(2026, 5, 1),
        counterparty_iban="NL30CONTRA0000000001",
        counterparty_name="Contra Vendor BV",
        is_manual_override=True,
    )
    filed.category_id = "cat_person"
    db_session.add(filed)
    await db_session.flush()
    db_session.add(
        CategoryMemory(key_kind="iban", key_value="NL30CONTRA0000000001", category_id="cat_machine")
    )
    await db_session.flush()

    removed = await prune_derived_memory(db_session)

    assert removed == 1
    rows = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_prune_derived_memory_is_idempotent(db_session: AsyncSession) -> None:
    """A repair that runs at startup has to be safe to run again, and say so by removing nothing."""
    from app.services.category_memory import prune_derived_memory

    db_session.add(Category(id="cat_idem", name="Idempotent"))
    db_session.add(_account("acc_idem", "NL21TEST0000000036"))
    filed = _txn(
        "tx_idem",
        account_id="acc_idem",
        amount=-20.0,
        booking_date=date(2026, 5, 1),
        counterparty_iban="NL30IDEM000000000001",
        counterparty_name="Idem Vendor BV",
        is_manual_override=True,
    )
    filed.category_id = "cat_idem"
    db_session.add(filed)
    await db_session.flush()
    await remember_override(db_session, filed, "cat_idem")
    db_session.add(
        CategoryMemory(key_kind="name", key_value="strayvendorbv", category_id="cat_idem")
    )
    await db_session.flush()

    assert await prune_derived_memory(db_session) == 1
    assert await prune_derived_memory(db_session) == 0
    rows = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert len(rows) == 2  # the iban key and the name key of the row a person filed


# ── #853: the processor test compares the raw column, the key beside it is normalised ───────────


@pytest.mark.asyncio
async def test_one_iban_in_two_spellings_is_one_shared_iban(db_session: AsyncSession) -> None:
    """`_is_shared_iban` counted distinct names against the RAW column while the memory key beside
    it is normalised, so two spellings of one processor IBAN were measured as two IBANs — each
    against only its own half of the history, and each answering "not shared"."""
    from app.services.category_memory import _is_shared_iban

    acc = _account("acc_shared", "NL00TEST0000000009")
    db_session.add(acc)
    await db_session.flush()
    db_session.add(
        _txn(
            "sh1",
            acc.id,
            amount=-10.0,
            booking_date=date(2026, 3, 1),
            counterparty_iban="NL91 ABNA 0417 1643 00",
            counterparty_name="Picnic",
        )
    )
    db_session.add(
        _txn(
            "sh2",
            acc.id,
            amount=-20.0,
            booking_date=date(2026, 3, 2),
            counterparty_iban="NL91ABNA0417164300",
            counterparty_name="Wehkamp",
        )
    )
    await db_session.flush()

    # Both spellings name one account behind two unrelated merchants: a processor, either way in.
    assert await _is_shared_iban(db_session, "NL91 ABNA 0417 1643 00") is True
    assert await _is_shared_iban(db_session, "NL91ABNA0417164300") is True
