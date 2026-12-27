"""#421 — a read that persists rows must skip, not stall, when a writer holds the lock.

THE CLASS, not the endpoint. `get_current_session` learned this in #403: the SQLite writer is
single, the connect-listener grants every new connection a 15-second budget, and a GET that
commits inherits that budget. When a long writer holds the lock, every such GET blocks for the
full 15s and then raises — a raw 500 on a path the reader cannot explain, for rows that were
only being persisted as a cache.

Three GETs had the same shape and none of the guard: the envelope board and the close preview
(both persisted envelope/posting rows materialized during the read; since #1643 they write no row
and commit only the spend they refold onto the month's stored rows) and the categorization policy
(persists the default policy it just created). Each of them is re-derivable — that is exactly
why skipping is correct and stalling is not.

The lock is simulated the way #403's own test does it: the failure the guard exists for, minus
the wait. Holding a real lock would test SQLite, not the guard.
"""
from __future__ import annotations

from datetime import datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import best_effort_commit
from app.core.best_effort_commit import LOCK_WAIT_BUDGET_MS, commit_best_effort

pytestmark = pytest.mark.asyncio


class _Recorder:
    """A session stand-in that reports the lock on commit and records what was asked of it."""

    def __init__(self, *, locked: bool, message: str = "database is locked") -> None:
        self._locked = locked
        self._message = message
        self.statements: list[str] = []
        self.rolled_back = False
        self.committed = False

    async def execute(self, statement: object) -> None:
        self.statements.append(str(statement))

    async def commit(self) -> None:
        if self._locked:
            raise OperationalError("COMMIT", {}, Exception(self._message))
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True


async def test_the_budget_is_one_second_not_fifteen() -> None:
    """THE MISSING #403 ASSERTION. The whole remedy is the number: 15s is the connect-listener's
    default and is what made a held lock look like an outage. Nothing pinned it, so a later edit
    could restore the freeze and every test would still pass."""
    session = _Recorder(locked=False)

    await commit_best_effort(session, what="test")

    assert LOCK_WAIT_BUDGET_MS == 1000
    assert any("busy_timeout = 1000" in s for s in session.statements), session.statements


async def test_a_held_lock_is_skipped_not_raised() -> None:
    session = _Recorder(locked=True)

    committed = await commit_best_effort(session, what="test")

    assert committed is False
    assert session.rolled_back is True


async def test_a_non_lock_error_still_raises() -> None:
    """A skip is only correct for contention. A real failure must not be swallowed into a
    silently-empty write."""
    session = _Recorder(locked=True, message="no such table: budget_envelopes")

    with pytest.raises(OperationalError):
        await commit_best_effort(session, what="test")


def _commit_hits_a_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    async def skip(db: AsyncSession, *, what: str) -> bool:
        await db.rollback()
        return False

    monkeypatch.setattr(best_effort_commit, "commit_best_effort", skip)
    for module in ("app.api.v1.endpoints.budgets", "app.api.v1.endpoints.categorization"):
        monkeypatch.setattr(f"{module}.commit_best_effort", skip)


async def test_the_envelope_board_still_answers(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _commit_hits_a_lock(monkeypatch)

    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})

    assert resp.status_code == 200, resp.text


async def test_the_close_preview_still_answers(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _commit_hits_a_lock(monkeypatch)

    resp = await client.get("/api/v1/budgets/envelopes/close-preview", params={"month_key": "2026-06"})

    assert resp.status_code == 200, resp.text


async def test_the_categorization_policy_still_answers(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hardest of the three: the policy row it returns is the one the commit was persisting,
    so a rollback expires the very instance the response is serialized from."""
    _commit_hits_a_lock(monkeypatch)

    # `GET /categorization/policy` was the subject until 21 September 2026; the metrics read
    # creates the same default policy row on first call and serialises its label from it.
    resp = await client.get("/api/v1/categorization/metrics")

    assert resp.status_code == 200, resp.text


async def test_the_auth_touch_uses_the_same_one_second_budget() -> None:
    """#403's remedy, pinned at last. `auth_service` is the origin member of this class and grew
    the budget inline; nothing asserted the number, so a later edit could restore the 15-second
    connect-listener default and every existing test would still pass.

    BOTH LEGS. The retry runs on a FRESH NullPool connection whose listener budget is 15000
    again, so the second leg has to re-apply it — a fix on the first leg alone leaves the freeze
    fully intact on the path that actually hits contention.
    """
    from app.services.auth_service import _commit_session_touch_with_retry

    session = _Recorder(locked=True)

    await _commit_session_touch_with_retry(
        session,
        session_id=1,
        now=datetime(2026, 8, 19, 12, 0, 0),
        idle_timeout_minutes=30,
    )

    budgets = [s for s in session.statements if "busy_timeout" in s]
    assert len(budgets) == 2, f"both legs must set the budget, saw {budgets}"
    assert all(f"= {LOCK_WAIT_BUDGET_MS}" in s for s in budgets), budgets
    assert session.rolled_back is True
