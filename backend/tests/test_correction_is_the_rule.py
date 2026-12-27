"""#1302 (owner, 22 September 2026): a correction is the rule for its counterparty
— the other rows follow at once, a split does not propagate, and the undo puts them back."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.categorization_governance import record_feedback
from app.services.category_memory import forget_keys
from app.services.correction_propagation import (
    propagate_correction,
    propagate_unlearning,
)
from app.services.merchant_lookup import forget_merchant_alias
from tests.conftest import test_engine

IBAN = "NL91ABNA0417164300"


async def _setup(db: AsyncSession) -> list[Transaction]:
    present = set((await db.execute(select(Category.id))).scalars().all())
    for cid in ("cat_dining", "cat_personal_care", "cat_transport"):
        if cid not in present:
            db.add(Category(id=cid, name=cid, monthly_budget=0.0, is_system=True))
    db.add(Account(id="acc_r8", iban="NL00TEST0000000001", name="Rekening r8", balance=1000.0, currency="EUR", is_active=True))
    await db.flush()
    rows = []
    for i in range(6):
        rows.append(Transaction(id=f"r8_{i}", account_id="acc_r8", booking_date=date(2026, 9, 1 + i), amount=-30.0 - i,
                                currency="EUR", counterparty_name="Kapsalon Marieke", counterparty_iban=IBAN,
                                description="BEA", category_id="cat_transport", categorization_source="ml"))
    other = Transaction(id="r8_other", account_id="acc_r8", booking_date=date(2026, 9, 9), amount=-12.0, currency="EUR",
                        counterparty_name="Snackbar De Hoek", counterparty_iban="NL00SNAC0000000002", description="BEA",
                        category_id="cat_transport", categorization_source="ml")
    db.add_all([*rows, other])
    await db.flush()
    return rows


async def _correct(db: AsyncSession, tx: Transaction, category_id: str) -> None:
    previous = tx.category_id
    tx.category_id = category_id
    tx.is_manual_override = True
    tx.is_locked_by_user = True
    await db.flush()
    await record_feedback(db, transaction_id=tx.id, previous_category_id=previous, corrected_category_id=category_id,
                          feedback_source="user_override")
    await db.flush()


@pytest.mark.asyncio
async def test_the_other_rows_follow_the_correction_at_once(db_session: AsyncSession) -> None:
    rows = await _setup(db_session)
    await _correct(db_session, rows[0], "cat_personal_care")
    for row in rows[1:]:
        await db_session.refresh(row)
        assert row.category_id == "cat_personal_care" and row.categorization_source == "memory", row.id
        assert not row.is_manual_override, "a followed row is the engine's, not the reader's"
    other = await db_session.get(Transaction, "r8_other")
    assert other is not None and other.category_id == "cat_transport", "another counterparty is untouched"


@pytest.mark.asyncio
async def test_a_row_the_reader_filed_by_hand_does_not_follow(db_session: AsyncSession) -> None:
    rows = await _setup(db_session)
    rows[5].category_id = "cat_dining"
    rows[5].is_manual_override = True
    await db_session.flush()
    # the reader filed this counterparty under two categories by hand: a split, nothing propagates
    assert await propagate_correction(db_session, rows[0], "cat_personal_care") == 0
    for row in rows[1:5]:
        await db_session.refresh(row)
        assert row.category_id == "cat_transport"


@pytest.mark.asyncio
async def test_the_undo_puts_the_followed_rows_back(db_session: AsyncSession) -> None:
    rows = await _setup(db_session)
    await _correct(db_session, rows[0], "cat_personal_care")
    # the endpoint's "back to automatic": the memory and the learned alias forget, then the
    # followed rows are re-filed
    await forget_keys(db_session, rows[0].counterparty_iban, rows[0].counterparty_name)
    await forget_merchant_alias(db_session, rows[0].counterparty_iban, rows[0].counterparty_name)
    rows[0].is_manual_override = False
    rows[0].is_locked_by_user = False
    await db_session.flush()
    changed = await propagate_unlearning(db_session, rows[0])
    await db_session.flush()
    assert changed == 5
    for row in rows[1:]:
        await db_session.refresh(row)
        # without the memory, the lexicon's own word decides: "kapsalon" is personal care too, so the
        # rows stay there — but through the description stage now, not the forgotten memory
        assert row.category_id == "cat_personal_care" and row.categorization_source == "description"


@pytest.mark.asyncio
async def test_the_undo_keeps_what_another_hand_filed_row_still_says(db_session: AsyncSession) -> None:
    rows = await _setup(db_session)
    await _correct(db_session, rows[0], "cat_dining")
    await _correct(db_session, rows[1], "cat_dining")
    await forget_keys(db_session, rows[0].counterparty_iban, rows[0].counterparty_name)
    await forget_merchant_alias(db_session, rows[0].counterparty_iban, rows[0].counterparty_name)
    rows[0].is_manual_override = False
    await db_session.flush()
    await propagate_unlearning(db_session, rows[0])
    await db_session.flush()
    for row in rows[2:]:
        await db_session.refresh(row)
        assert row.category_id == "cat_dining" and row.categorization_source == "memory", "the second correction still stands"


@pytest.mark.asyncio
async def test_one_answer_counts_the_iban_once(db_session: AsyncSession) -> None:
    """#1378: the memory, the alias and the propagation each asked whether the IBAN is a collection
    account, and each asked the ledger — four full scans of `transactions` for one filed row, under
    the write lock. One verdict serves the whole answer now, and the rows still follow."""
    rows = await _setup(db_session)
    scans = {"n": 0}

    def _on_exec(conn, cursor, statement, params, context, executemany):  # noqa: ANN001 — SQLAlchemy's event signature, untyped by the library
        if "SELECT DISTINCT transactions.counterparty_name" in statement and "replace(" in statement:
            scans["n"] += 1

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        await _correct(db_session, rows[0], "cat_personal_care")
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)

    assert scans["n"] == 1, f"{scans['n']} shared-IBAN counts for one answer"
    for row in rows[1:]:
        await db_session.refresh(row)
        assert row.category_id == "cat_personal_care", row.id


@pytest.mark.asyncio
async def test_an_answer_reads_the_iban_through_its_index(db_session: AsyncSession) -> None:
    """#1530: every question an answer asks about the IBAN (is it a collection account, has the
    reader split this counterparty, which rows follow) compares the normalised column, and each was
    a full scan of `transactions` inside the answer's write. Each plan names the expression index
    now. "USING INDEX" alone would prove nothing: before, the planner walked every live row through
    `ix_transactions_duplicate_of_id` and its plan said exactly that."""
    rows = await _setup(db_session)
    asked: list[tuple[str, tuple]] = []

    def _on_exec(conn, cursor, statement, params, context, executemany):  # noqa: ANN001 — SQLAlchemy's event signature, untyped by the library
        if "upper(replace(transactions.counterparty_iban" in statement:
            asked.append((statement, tuple(params)))

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        await _correct(db_session, rows[0], "cat_personal_care")
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)

    assert len(asked) >= 3, f"{len(asked)} IBAN questions for one answer"
    connection = await db_session.connection()
    for statement, params in asked:
        plan = (await connection.exec_driver_sql(f"EXPLAIN QUERY PLAN {statement}", params)).all()
        details = " ".join(str(step[3]) for step in plan)
        assert "ix_transactions_counterparty_iban_normalized" in details, (statement, details)
