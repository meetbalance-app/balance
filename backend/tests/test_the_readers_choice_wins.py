"""The reader's choice wins (owner, 21 September 2026), pinned where each layer could break it.

A category the reader set by hand is never overwritten by a rule, by the merchant list or by
the model; and only the reader's own choices are training data for the model. The engine has
carried the first half for a long time (`is_manual_override` / `is_locked_by_user` are skipped);
the second half was not true until this day — the model trained on every categorised row,
mostly the dictionary's and its own — and this file is where both halves are measured.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category_memory import CategoryMemory
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import categorization_ml
from app.services.categorization import recategorize_all
from app.services.category_memory import bootstrap_from_consistent_history


async def _account(db: AsyncSession) -> None:
    if await db.get(Account, "acc1") is None:
        db.add(Account(id="acc1", iban="NL91ABNA0417164300", name="acc1", balance=0.0, currency="EUR",
                       is_active=True, is_manual=False, is_own_account=True))
        await db.flush()


def _txn(id_: str, name: str, *, category_id: str | None, manual: bool = False, amount: float = -12.5) -> Transaction:
    return Transaction(
        id=id_, account_id="acc1", booking_date=date(2026, 5, 1), amount=amount, currency="EUR",
        counterparty_name=name, description=f"{name} purchase", category_id=category_id,
        is_manual_override=manual, is_locked_by_user=manual, is_internal_transfer=False,
    )


@pytest.mark.asyncio
async def test_a_rule_that_disagrees_does_not_move_a_hand_filed_row(db_session: AsyncSession) -> None:
    await _account(db_session)
    db_session.add(_txn("t_hand", "Bakkerij Jansen", category_id="cat_groceries", manual=True))
    db_session.add(_txn("t_auto", "Bakkerij Jansen", category_id=None))
    db_session.add(Rule(pattern="Bakkerij Jansen", match_field="counterparty_name",
                        category_id="cat_dining", priority=100, is_active=True))
    await db_session.commit()

    await recategorize_all(db_session)
    await db_session.commit()

    hand = await db_session.get(Transaction, "t_hand")
    auto = await db_session.get(Transaction, "t_auto")
    assert hand is not None and hand.category_id == "cat_groceries"   # the reader said groceries
    assert auto is not None and auto.category_id == "cat_dining"       # the rule files the rest


@pytest.mark.asyncio
async def test_the_model_trains_on_the_readers_choices_and_on_nothing_else(
    db_session: AsyncSession, tmp_path,
) -> None:
    # Sixty rows the engine filed, twenty-five the reader did. Trained on everything the model
    # would see 85; trained on the reader it sees 25 — and 25 clears the floor of 20.
    await _account(db_session)
    names = ["Albert Heijn", "Jumbo", "Shell", "Etos", "Kruidvat"]
    cats = ["cat_groceries", "cat_groceries", "cat_transport", "cat_health", "cat_health"]
    for i in range(60):
        db_session.add(_txn(f"t_engine_{i}", f"{names[i % 5]} {i}", category_id=cats[i % 5]))
    for i in range(25):
        db_session.add(_txn(f"t_reader_{i}", f"{names[i % 5]} {i}", category_id=cats[i % 5], manual=True))
    await db_session.commit()

    original = categorization_ml._cache.model_path
    categorization_ml._cache.model_path = lambda: tmp_path / "model.pkl"
    try:
        trained = await categorization_ml.retrain_model(db_session)
    finally:
        categorization_ml._cache.model_path = original
    assert trained == 25


@pytest.mark.asyncio
async def test_the_memory_learns_from_hand_filed_rows_only(db_session: AsyncSession) -> None:
    # Three engine verdicts agree on a counterparty; nothing the reader did. No memory row.
    await _account(db_session)
    for i in range(3):
        db_session.add(_txn(f"t_e{i}", "Fietsenmaker De Vries", category_id="cat_transport"))
    await db_session.commit()
    await bootstrap_from_consistent_history(db_session)
    rows = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert rows == []

    # Two rows the reader filed by hand, and the memory remembers the counterparty.
    for i in range(2):
        db_session.add(_txn(f"t_h{i}", "Fietsenmaker De Vries", category_id="cat_transport", manual=True))
    await db_session.commit()
    await bootstrap_from_consistent_history(db_session)
    rows = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert {r.category_id for r in rows} == {"cat_transport"}
