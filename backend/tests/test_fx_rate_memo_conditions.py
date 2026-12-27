"""The rate memo of `load_rates`, condition by condition — issue #1789.

`test_perf_be_fx.py` holds what the memo is for: a warm read serves the snapshot, a refresh drops
it, a caller gets a copy. The nightly mutation run left five mutants of the memo alive that no file
named. One is a rule, pinned here with a clock of its own: the snapshot is stale at the moment its
sixty seconds are up, not a moment later.

Four change nothing `load_rates` returns, so no test reads them:
  * `_invalidate_rates_cache` clears the memo twice over, and either half alone is a miss. The
    snapshot as `""` in place of `None` still misses, because its expiry is 0.0 and the monotonic
    clock never reads below it; an expiry of `None` or 1.0 in place of 0.0 is never compared,
    because a snapshot of `None` has already decided the read (three mutants). Since 7 November
    2026 the two lines carry `# pragma: no mutate`: an equivalent mutant still counted
    against the run's survivor ceiling, which only comes down;
  * `rate >= 0` for `rate > 0` where the rows are read: `rate and` in front of it has already
    passed over a rate of zero, the one value the two comparisons tell apart.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.exchange_rate import ExchangeRate
from app.services import fx

pytestmark = pytest.mark.asyncio


async def test_the_memo_is_stale_the_moment_its_sixty_seconds_are_up(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = ExchangeRate(currency="USD", rate=0.9, source="test")
    db_session.add(row)
    await db_session.commit()
    clock = [1000.0]
    monkeypatch.setattr(fx, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(fx, "_RATES_CACHE_ENABLED", True)
    fx._invalidate_rates_cache()
    try:
        assert await fx.load_rates(db_session) == {"EUR": 1.0, "USD": 0.9}
        row.rate = 0.5
        await db_session.commit()

        clock[0] = 1000.0 + fx._RATES_CACHE_TTL - 1.0
        assert await fx.load_rates(db_session) == {"EUR": 1.0, "USD": 0.9}

        clock[0] = 1000.0 + fx._RATES_CACHE_TTL
        assert await fx.load_rates(db_session) == {"EUR": 1.0, "USD": 0.5}
    finally:
        fx._invalidate_rates_cache()
