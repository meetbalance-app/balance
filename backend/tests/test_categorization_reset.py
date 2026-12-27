"""Start over (#1289): a backup first, two levels, and what each one leaves alone."""
from __future__ import annotations

import pathlib
import sqlite3
from datetime import date

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.categorization_governance import CategorizationFeedback
from app.models.category_memory import CategoryMemory
from app.models.merchant import Merchant, MerchantAlias
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import categorization_ml, shipped_rules
from app.services import categorization_reset as reset
from app.services.categorization_governance import record_feedback_bulk
from app.services.category_memory import bootstrap_from_consistent_history, bootstrap_from_overrides
from app.services.merchant_lookup import learn_merchant_alias


async def _count(db: AsyncSession, model, **where) -> int:
    stmt = select(func.count()).select_from(model)
    for k, v in where.items():
        stmt = stmt.where(getattr(model, k) == v)
    return int((await db.execute(stmt)).scalar_one())


async def _seed(db: AsyncSession) -> None:
    """A reader who corrected one row, wrote one rule, and has a trained model on disk."""
    if await db.get(Account, "acc1") is None:
        db.add(Account(id="acc1", iban="NL91ABNA0417164300", name="acc1", balance=0.0, currency="EUR",
                       is_active=True, is_manual=False, is_own_account=True))
    db.add(Transaction(id="t_hand", account_id="acc1", booking_date=date(2026, 5, 1), amount=-12.5,
                       currency="EUR", counterparty_name="Firma Q", category_id="cat_groceries",
                       is_manual_override=True, is_locked_by_user=True, is_internal_transfer=False))
    db.add(Transaction(id="t_auto", account_id="acc1", booking_date=date(2026, 5, 2), amount=-8.0,
                       currency="EUR", counterparty_name="Handel Z", category_id="cat_dining",
                       is_manual_override=False, is_locked_by_user=False, is_internal_transfer=False))
    # A pair the matcher found once and a reset deliberately leaves flagged (#1300): the sentence
    # must be able to say how many stayed, or its "0 found" reads as "the matcher lost them".
    db.add(Transaction(id="t_move_out", account_id="acc1", booking_date=date(2026, 5, 3), amount=-50.0,
                       currency="EUR", counterparty_name="Eigen spaarrekening", category_id="cat_internal",
                       is_manual_override=False, is_locked_by_user=False, is_internal_transfer=True))
    db.add(Transaction(id="t_move_in", account_id="acc1", booking_date=date(2026, 5, 3), amount=50.0,
                       currency="EUR", counterparty_name="Eigen betaalrekening", category_id="cat_internal",
                       is_manual_override=False, is_locked_by_user=False, is_internal_transfer=True))
    await db.flush()
    db.add(Rule(pattern="Handel", match_field="counterparty_name", category_id="cat_dining",
                priority=10, is_active=True))
    db.add(CategoryMemory(key_kind="name", key_value="firmaq", category_id="cat_groceries"))
    db.add(CategorizationFeedback(id="catfb_test", transaction_id="t_hand", previous_category_id=None,
                                  corrected_category_id="cat_groceries", feedback_source="user_override",
                                  status="approved"))
    await db.flush()
    await learn_merchant_alias(db, "Firma Q", None, "cat_groceries")
    await db.commit()
    categorization_ml.model_file().write_bytes(b"not a real model")


def _ledger(tmp_path: pathlib.Path) -> str:
    db = tmp_path / "ledger.db"
    sqlite3.connect(db).close()
    return f"sqlite:///{db}"


@pytest.mark.asyncio
async def test_forgetting_keeps_every_category_and_every_rule(db_session: AsyncSession, tmp_path: pathlib.Path) -> None:
    await _seed(db_session)
    assert await _count(db_session, MerchantAlias, source="user") == 1
    phases: list[str] = []

    out = await reset.reset_categorisation(
        db_session, level="learning", database_url=_ledger(tmp_path), on_phase=phases.append,
    )

    assert phases == ["backup", "clear"]
    backups = list((tmp_path / "backups" / "manual").glob("ledger.db.pre-reset-learning.*.bak"))
    assert len(backups) == 1
    assert out["aliases_removed"] == 1 and out["memory_removed"] == 1 and out["feedback_removed"] == 1
    assert out["model_removed"] == 1 and not categorization_ml.model_file().exists()
    assert await _count(db_session, MerchantAlias, source="user") == 0
    assert await _count(db_session, Merchant, source="user") == 0
    assert await _count(db_session, CategoryMemory) == 0
    assert await _count(db_session, Rule) == 1                     # a rule is the reader's choice
    hand = await db_session.get(Transaction, "t_hand")
    assert hand is not None and hand.category_id == "cat_groceries" and hand.is_manual_override
    assert out["recategorized"] == 0                               # nothing re-filed on this level


@pytest.mark.asyncio
async def test_forgetting_takes_the_models_signature_along(db_session: AsyncSession, tmp_path: pathlib.Path) -> None:
    """#1780: the signature #1770 writes beside the model goes with the model."""
    await _seed(db_session)
    signature = categorization_ml.signature_file(categorization_ml.model_file())
    signature.write_bytes(b"0" * 64)

    await reset.reset_categorisation(db_session, level="learning", database_url=_ledger(tmp_path))

    assert not categorization_ml.model_file().exists()
    assert not signature.exists(), "the model's signature outlived the model"


@pytest.mark.asyncio
async def test_starting_over_hands_every_row_back_to_the_engine(db_session: AsyncSession, tmp_path: pathlib.Path) -> None:
    await _seed(db_session)
    phases: list[str] = []

    out = await reset.reset_categorisation(
        db_session, level="all", database_url=_ledger(tmp_path), on_phase=phases.append,
    )

    assert phases == ["backup", "clear", "transfers", "categories"]
    assert out["rules_removed"] == 1 and out["transactions_reset"] == 4
    # THE TWO NUMBERS THE SENTENCE NEEDS (#1300): what the matcher found NEW, and what stayed
    # flagged. On the owner's ledger the first was 0 and the second 3,902, and the screen said only
    # the 0 — which read as "the recognition found nothing" for rows that were never in danger.
    assert out["matched"] == 0, "the flags were kept, so there was nothing new to find"
    assert out["transfers_kept"] == 2
    # THE READER'S RULE GOES, WHAT BALANCE SHIPS COMES BACK (#1889): the five shipped rules whose
    # category this tree holds, and no other.
    rules = (await db_session.execute(select(Rule))).scalars().all()
    assert {(r.pattern, r.match_field) for r in rules} == {
        s.key for s in shipped_rules.SHIPPED_RULES
        if s.category_id in {"cat_groceries", "cat_transport", "cat_dining", "cat_salary", "cat_housing"}
    }
    assert out["rules_restored"] == 5
    for tid in ("t_hand", "t_auto"):
        row = await db_session.get(Transaction, tid)
        assert row is not None
        await db_session.refresh(row)
        assert not row.is_manual_override and not row.is_locked_by_user
        # Nothing learned, no rule, no alias: the engine's fallback files a payment as Uncategorised.
        assert row.category_id == "cat_uncategorized"


@pytest.mark.asyncio
async def test_forgotten_memory_stays_forgotten_after_the_next_sync(
    db_session: AsyncSession, tmp_path: pathlib.Path
) -> None:
    """#1966: Forget keeps the hand-filed rows, and the bootstrap a sync runs rebuilt the memory from them."""
    for tid in ("t_bakery_1", "t_bakery_2"):
        db_session.add(Transaction(id=tid, account_id=None, booking_date=date(2026, 5, 4), amount=-3.5,
                                   currency="EUR", counterparty_name="Bakkerij Brood",
                                   counterparty_iban="NL20INGB0001234567", category_id="cat_groceries",
                                   is_manual_override=True, is_locked_by_user=True, is_internal_transfer=False))
    await db_session.commit()
    await bootstrap_from_consistent_history(db_session)
    await db_session.commit()
    assert await _count(db_session, CategoryMemory) == 2           # the IBAN and the name

    await reset.reset_categorisation(db_session, level="learning", database_url=_ledger(tmp_path))
    assert await _count(db_session, CategoryMemory) == 0

    await bootstrap_from_consistent_history(db_session)            # after every sync that touched rows
    await bootstrap_from_overrides(db_session)                     # and Re-sort's first step
    await db_session.commit()
    assert await _count(db_session, CategoryMemory) == 0, "the next sync rebuilt what Forget cleared"
    training = select(func.count()).select_from(Transaction).where(*categorization_ml._TRAINING_ROWS)
    assert int((await db_session.execute(training)).scalar_one()) == 0, "the next retrain learns them again"
    bakery = await db_session.get(Transaction, "t_bakery_1")
    assert bakery is not None and bakery.category_id == "cat_groceries" and bakery.is_manual_override

    # A correction after it teaches again, the rebuild included: filing the row anew is a new lesson.
    await record_feedback_bulk(db_session, [bakery], "cat_dining", remember=True)
    await db_session.commit()
    assert bakery.memory_declined is False
    await db_session.execute(delete(CategoryMemory))
    await bootstrap_from_overrides(db_session)
    await db_session.commit()
    assert await _count(db_session, CategoryMemory, category_id="cat_dining") == 2


@pytest.mark.asyncio
async def test_no_backup_means_no_reset(db_session: AsyncSession) -> None:
    await _seed(db_session)
    with pytest.raises(RuntimeError):
        await reset.reset_categorisation(db_session, level="learning", database_url="sqlite:///:memory:")
    assert await _count(db_session, MerchantAlias, source="user") == 1   # untouched
