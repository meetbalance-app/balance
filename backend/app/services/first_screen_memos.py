"""The first screen's memos, each worked out once, before the bundle's readers (#2973).

The rule and its measurements: `docs/rules/backend-architecture.md`, "The first screen's memos are worked out once".
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import date

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core import write_stamp
from app.core.database import AsyncSessionLocal
from app.core.timezone import today_local
from app.services import questions, recurring_expenses

logger = logging.getLogger(__name__)

READERS = frozenset(
    {
        "/api/v1/questions/strip",
        "/api/v1/dashboard/alerts",
        "/api/v1/dashboard/insights",
        "/api/v1/dashboard/safe-to-spend",
        "/api/v1/dashboard/financial-health",
    }
)

_filling: asyncio.Task[None] | None = None
# The database, stamp and day of the last fill that ended without a failure: under them its memos stand.
_filled: tuple[int, str, object, date] | None = None


async def _fill_one(work: Callable[[AsyncSession], Awaitable[object]]) -> None:
    async with AsyncSessionLocal() as db:
        await work(db)


async def _fill() -> None:
    try:
        await _fill_once()
    except Exception as exc:  # noqa: BLE001 - a failed fill leaves each reader to work its memo out
        logger.warning("first-screen memo fill failed: %s", type(exc).__name__)


async def _fill_once() -> None:
    global _filled
    bind = AsyncSessionLocal.kw.get("bind")
    if not isinstance(bind, AsyncEngine) or not write_stamp.watches(bind):
        return
    today = today_local()
    async with AsyncSessionLocal() as db:
        stamp = await write_stamp.memo_stamp(db)
    filed = (id(bind), str(bind.url), stamp, today)
    if stamp is None or stamp == write_stamp.PENDING or filed == _filled:
        return
    outcomes = await asyncio.gather(
        _fill_one(lambda db: recurring_expenses.detect_recurring_expenses(db, reference=today)),
        _fill_one(
            lambda db: recurring_expenses.detect_recurring_expenses(db, reference=today, loan_payments=True)
        ),
        _fill_one(questions.fill_memo),
        return_exceptions=True,
    )
    failures = [type(outcome).__name__ for outcome in outcomes if isinstance(outcome, BaseException)]
    for name in failures:
        logger.warning("first-screen memo fill failed: %s", name)
    _filled = None if failures else filed


def filling() -> asyncio.Task[None]:
    """The fill that is running, or a new one: a memo already filed is read, not worked out again."""
    global _filling
    loop = asyncio.get_running_loop()
    task = _filling
    if task is None or task.done() or task.get_loop() is not loop:
        task = _filling = loop.create_task(_fill())
    return task


async def settled() -> None:
    """Wait for a running fill: one cancelled mid-query has its connection torn down under the pool."""
    task = _filling
    if task is not None and not task.done() and task.get_loop() is asyncio.get_running_loop():
        await asyncio.wait({task})
