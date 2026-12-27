"""#420 — training the ML model must not freeze every other request for its duration.

`retrain_model` called `pipeline.fit` directly in an async function, so the sklearn fit ran ON
the event loop. Nothing else in the process could be served while it ran — not a dashboard read,
not the auth touch, not a health check — and it is reachable from six callers including startup,
a sync completion and two endpoints. The fit's cost grows with the transaction count, so the
freeze gets worse exactly as the box gets more useful.

The fit and the two file operations that follow it touch no session and no ORM instance, so the
whole block moves to a worker thread as one unit. Splitting it would be worse: the pickle would
then race the next `retrain_model` for the same temp path.

This test does not measure sklearn. It measures the LOOP: a task that ticks every 10ms must keep
ticking while the training body blocks.
"""
from __future__ import annotations

import asyncio
import time
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import categorization_ml

pytestmark = pytest.mark.asyncio

_BLOCK_SECONDS = 0.4


async def _enough_training_data(db: AsyncSession) -> None:
    db.add(
        Account(id="acc_ml", iban="NL00MLML0000000001", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    # The reset fixture already seeds the standard leaf categories; only add what is missing.
    have = set((await db.execute(select(Category.id))).scalars().all())
    for cat_id, name in (("cat_groceries", "Groceries"), ("cat_dining", "Dining")):
        if cat_id not in have:
            db.add(Category(id=cat_id, name=name))
    await db.flush()
    db.add_all(
        [
            Transaction(
                id=f"ml{i}", account_id="acc_ml", booking_date=date(2026, 6, 1 + i % 28),
                value_date=date(2026, 6, 1 + i % 28), amount=-10.0 - i, currency="EUR",
                counterparty_name=f"Shop {i % 7}", description=f"purchase {i}",
                category_id="cat_groceries" if i % 2 else "cat_dining",
                # Filed by hand: since 21 September 2026 the reader's own choices are the only
                # training data, so rows the engine filed would leave the fit unreached.
                is_manual_override=True, is_locked_by_user=True,
                is_internal_transfer=False,
            )
            for i in range(categorization_ml.MIN_TRAINING_SAMPLES + 20)
        ]
    )
    await db.flush()


async def test_the_loop_keeps_running_while_the_model_trains(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE ASSERTION. A synchronous block of 0.4s inside the training body must not stop a task
    that ticks every 10ms. On the event loop it ticks once; off it, dozens of times."""
    await _enough_training_data(db_session)

    def blocking_fit(*_args: object, **_kwargs: object) -> None:
        time.sleep(_BLOCK_SECONDS)

    monkeypatch.setattr(categorization_ml, "_fit_and_persist", blocking_fit)

    ticks = 0
    stop = False

    async def ticker() -> None:
        nonlocal ticks
        while not stop:
            ticks += 1
            await asyncio.sleep(0.01)

    task = asyncio.create_task(ticker())
    await asyncio.sleep(0)  # let the ticker start before the training does

    await categorization_ml.retrain_model(db_session)

    stop = True
    await task

    # Generous floor: the loop should manage ~40 ticks in 0.4s. Anything in single digits means
    # the training body ran on the loop and the ticker only resumed afterwards.
    assert ticks > 15, f"the event loop was blocked during training (only {ticks} ticks)"


async def test_the_training_body_is_synchronous_and_sessionless() -> None:
    """It has to be BOTH to be safe in a thread: a coroutine would not run there, and an async
    session used off the loop is undefined behaviour. Pinned so a later edit cannot quietly pass
    the session in for 'just one query'."""
    import inspect

    fn = categorization_ml._fit_and_persist
    assert not inspect.iscoroutinefunction(fn), "a coroutine cannot run in asyncio.to_thread"
    params = set(inspect.signature(fn).parameters)
    assert not {"db", "session", "async_session"} & params, f"session leaked into the thread: {params}"
