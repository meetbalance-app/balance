"""A retrain over rows the reader filed in ONE category trains nothing, and the re-sort goes on.

A tester on a fresh install filed a group of 240 rows by hand, all in one category, and pressed
*Re-sort*: the logistic regression refused the fit ("needs samples of at least 2 classes"), the
retrain raised, and the re-sort stopped before the transfers and the categories were ever reached.
One class is nothing to tell apart, so it is the same finished run that trained nothing as too
few rows — and the job around it carries on.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.categorization_governance import ModelTrainingRun
from app.models.transaction import Transaction
from app.services import categorization_ml


async def _one_category(db: AsyncSession, count: int) -> None:
    db.add(Account(id="acc1", iban="NL91ABNA0417164300", name="acc1", balance=0.0, currency="EUR",
                   is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    for i in range(count):
        db.add(Transaction(
            id=f"t_{i}", account_id="acc1", booking_date=date(2026, 5, 1 + i % 28), amount=-12.5 - i,
            currency="EUR", counterparty_name=f"Albert Heijn {i}", description="groceries",
            category_id="cat_groceries", is_manual_override=True, is_locked_by_user=True,
            is_internal_transfer=False,
        ))
    await db.commit()


@pytest.mark.asyncio
async def test_one_category_is_a_finished_run_that_trained_nothing(
    db_session: AsyncSession, tmp_path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _one_category(db_session, 25)
    monkeypatch.setattr(categorization_ml._cache, "model_path", lambda: tmp_path / "model.pkl")

    trained = await categorization_ml.retrain_model(db_session)

    assert trained == 0
    assert not (tmp_path / "model.pkl").exists()
    run = (await db_session.execute(select(ModelTrainingRun))).scalar_one()
    assert run.status == "completed"
    assert run.metrics_json["model_updated"] is False


@pytest.mark.asyncio
async def test_the_re_sort_reaches_the_categories_past_a_one_category_retrain(
    db_session: AsyncSession, tmp_path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.v1.endpoints import tasks
    from app.services.task_queue import Task

    await _one_category(db_session, 25)
    monkeypatch.setattr(categorization_ml._cache, "model_path", lambda: tmp_path / "model.pkl")

    class _Session:
        async def __aenter__(self) -> AsyncSession:
            return db_session

        async def __aexit__(self, *exc: object) -> None:
            return None

    monkeypatch.setattr(tasks, "AsyncSessionLocal", _Session)
    task = Task(kind="recategorize")

    out = await tasks._recategorize(task)

    assert task.phase == "categories"
    assert set(out) == {"memory_rows_touched", "matched", "recategorized"}
