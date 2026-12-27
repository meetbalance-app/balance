"""A re-sort lets the event loop run while it works through a batch (#1597).

With the run's caches warm, nothing `apply_categorization` awaited inside a batch of 1,000 rows
suspended, and the models were asked about the whole batch in one synchronous call: a re-sort held
the event loop for a whole batch at a time, and every other request of the app waited behind it.
Each of its three steps (the deterministic stages, the models, the filing) now lets the loop run
every hundred rows, and the models are asked a hundred rows at a time.

A test ledger is too small and too quick to show the stall, so each row is given a fixed synchronous
cost of a millisecond in each step, and a ticker counts how much of that work was done between two of
its runs: the longest the loop was held, in the time it takes on a quiet box. A count, not a clock,
so a busy box cannot fail it (the full preflight and CI both did, on the clock). Without the change
the loop is held for the whole batch at once, 1.8 s here, and without any one of the three turns at
least 0.6 s; the acceptance is half a second. What the re-sort does before its first row and after
its last (the whole-ledger passes) costs nothing here, so it was measured on its own instead, with a
real re-sort and a clock (29 September 2026, a quiet 20-core box): on a ledger of 60,000 rows over
five years, the longest any of them held the loop was 0.16 s (`preload_memory_index`), 0.15 s
(`_propagate_employer_salary`), 0.35 s (`_refresh_flags`, which reads the last 400 days only) and
0.002 s (`prune_categorization_decisions`, SQL in the driver's thread); on 20,000 rows 0.01, 0.04,
0.16 and 0.002 s. All under the half second, so they stay as they are and outside this count.
"""
from __future__ import annotations

import asyncio
import time
from datetime import date
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services import categorization

pytestmark = pytest.mark.asyncio

_ROWS = 600  # one batch
_COST = 0.001  # seconds of synchronous work per row, in each step
_LIMIT = 0.5  # the issue's acceptance: no stall longer than half a second


async def test_a_resort_never_holds_the_event_loop_for_half_a_second(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_session.add_all(
        [
            Transaction(
                id=f"t1597_{i:04d}", account_id=None, booking_date=date(2026, 5, 3), amount=-10.0,
                currency="EUR", counterparty_name="Plimsy Grob", description=None,
                is_manual_override=False, is_locked_by_user=False, is_internal_transfer=False,
            )
            for i in range(_ROWS)
        ]
    )
    await db_session.commit()

    done = [0]  # rows worked through, counted once per step

    async def stages(**_kwargs: Any) -> tuple[None, list[dict[str, Any]]]:
        time.sleep(_COST)  # the deterministic stages on warm caches: nothing they await suspends
        done[0] += 1
        return None, []

    def models(rows: list[Transaction]) -> list[categorization._Predicted]:
        time.sleep(_COST * len(rows))  # one synchronous question for the rows it is given
        done[0] += len(rows)
        return [categorization._Predicted(own=[], places=None, places_threshold=None) for _ in rows]

    real_fallback = categorization._evaluate_default_fallback

    def filing(tx: Transaction) -> Any:
        time.sleep(_COST)  # the filing of each row
        done[0] += 1
        return real_fallback(tx)

    monkeypatch.setattr(categorization, "_collect_deterministic_evidence", stages)
    monkeypatch.setattr(categorization, "_predict_batch", models)
    monkeypatch.setattr(categorization, "_evaluate_default_fallback", filing)

    seen = [0]  # the work done by each run of the ticker
    running = True

    async def ticker() -> None:
        while running:
            await asyncio.sleep(0.005)
            seen.append(done[0])

    task = asyncio.create_task(ticker())
    await asyncio.sleep(0)  # the ticker is running before the re-sort starts
    try:
        await categorization.recategorize_all(db_session, refresh_subscriptions=False)
    finally:
        running = False
        await task

    assert done[0] == 3 * _ROWS, "every row goes through the three steps once"
    held = max(b - a for a, b in zip(seen, [*seen[1:], done[0]], strict=True)) * _COST
    assert held < _LIMIT, f"the event loop was held for {held:.2f} s of work at once (limit {_LIMIT} s)"
