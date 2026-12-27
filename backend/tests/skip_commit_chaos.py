"""Force every best-effort commit to take its SKIP path, for one deliberate test run.

WHY A CHAOS RUN AND NOT A STATIC CHECK. The defect this catches is "an ORM attribute is read
after a write attempt". Statically that is a guess: knowing which local name still refers to a
live ORM instance at a given line means tracking assignments through helper calls, and every
approximation either misses the real cases or flags dozens of safe ones.

At RUNTIME it is exact and needs no heuristic. A rollback expires every instance in the session
— regardless of ``expire_on_commit=False``, which only governs the commit path — so the next
attribute read is an IO on an async session and raises ``MissingGreenlet``. The bug reports
itself; the only thing missing was ever running the skip path. So: run the existing tests with
the skip forced, and the class surfaces by itself.

Enabled by ``BALANCE_CHAOS_SKIP_COMMITS=1``; inert otherwise, so a normal run is unaffected.
Driven by ``scripts/check_read_before_write.py``.
"""

from __future__ import annotations

import os
import sys
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture(autouse=True)
def _force_every_best_effort_commit_to_skip(monkeypatch: pytest.MonkeyPatch) -> None:
    if os.getenv("BALANCE_CHAOS_SKIP_COMMITS") != "1":
        return

    async def skip(db: AsyncSession, *, what: str) -> bool:
        await db.rollback()
        return False

    # Patched per IMPORTING module rather than at the source: the call sites do
    # `from app.core.best_effort_commit import commit_best_effort`, so rebinding the origin
    # would not reach them. Walking sys.modules also means a new call site is covered the day
    # it is written — a hand-kept list would silently stop covering the newest one.
    patched = 0
    for name, module in list(sys.modules.items()):
        if not name.startswith("app."):
            continue
        target: Any = getattr(module, "commit_best_effort", None)
        if target is not None and callable(target):
            monkeypatch.setattr(f"{name}.commit_best_effort", skip)
            patched += 1
    assert patched, "BALANCE_CHAOS_SKIP_COMMITS=1 but no call site was patched"
