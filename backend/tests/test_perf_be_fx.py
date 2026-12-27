"""Performance: load_rates() short-TTL in-process memo.

load_rates() runs a SELECT on exchange_rates on every call, and a single
dashboard page load recomputes live net worth several times (each calling it).
A short-TTL module-level memo collapses those redundant identical reads while
keeping output byte-identical. These tests lock in:

- correctness is unchanged (the returned mapping is what the DB holds),
- when the cache is enabled a warm call serves the memoized snapshot without
  re-querying the DB, and a fresh DB value is hidden until the TTL elapses,
- refresh_rates() invalidation drops the memo immediately,
- the returned dict is a copy, so a caller mutating it can't poison the cache.

The memo is disabled under pytest by default (so the per-test DB reset stays
authoritative); these tests flip the flag explicitly to exercise the cache path
and always restore it.
"""
from __future__ import annotations

import contextlib

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.exchange_rate import ExchangeRate
from app.services import fx

pytestmark = pytest.mark.asyncio


@contextlib.contextmanager
def _cache_enabled():
    """Enable the load_rates memo for the duration of the block, then reset it."""
    prev = fx._RATES_CACHE_ENABLED
    fx._RATES_CACHE_ENABLED = True
    fx._invalidate_rates_cache()
    try:
        yield
    finally:
        fx._RATES_CACHE_ENABLED = prev
        fx._invalidate_rates_cache()


async def test_load_rates_correct_and_disabled_under_pytest(db_session: AsyncSession) -> None:
    # Default (pytest) state: cache disabled, so each call reflects the live DB.
    assert fx._RATES_CACHE_ENABLED is False

    db_session.add(ExchangeRate(currency="USD", rate=0.9, source="test"))
    await db_session.commit()

    rates = await fx.load_rates(db_session)
    assert rates == {"EUR": 1.0, "USD": 0.9}

    # Disabled: a new row is visible on the very next call (no stale memo).
    db_session.add(ExchangeRate(currency="GBP", rate=1.2, source="test"))
    await db_session.commit()
    assert await fx.load_rates(db_session) == {"EUR": 1.0, "USD": 0.9, "GBP": 1.2}


async def test_warm_cache_serves_memo_without_requerying(db_session: AsyncSession) -> None:
    row = ExchangeRate(currency="USD", rate=0.9, source="test")
    db_session.add(row)
    await db_session.commit()

    with _cache_enabled():
        first = await fx.load_rates(db_session)
        assert first == {"EUR": 1.0, "USD": 0.9}

        # Change the underlying data; a warm memo must keep serving the snapshot
        # until the TTL expires (proves the second call did not hit the DB).
        row.rate = 0.5
        await db_session.commit()

        warm = await fx.load_rates(db_session)
        assert warm == first  # still 0.9 from the memo, not the new 0.5

        # After TTL expiry the next call re-reads and sees the new value.
        fx._rates_cache_expires = 0.0
        assert await fx.load_rates(db_session) == {"EUR": 1.0, "USD": 0.5}


async def test_returned_dict_is_a_copy(db_session: AsyncSession) -> None:
    db_session.add(ExchangeRate(currency="USD", rate=0.9, source="test"))
    await db_session.commit()

    with _cache_enabled():
        first = await fx.load_rates(db_session)
        first["USD"] = 999.0  # caller mutates its copy
        first["JPY"] = 0.006

        # The cached snapshot is unaffected; the next warm read is still clean.
        assert await fx.load_rates(db_session) == {"EUR": 1.0, "USD": 0.9}


async def test_refresh_rates_invalidates_cache(db_session: AsyncSession, monkeypatch) -> None:
    db_session.add(ExchangeRate(currency="USD", rate=0.9, source="test"))
    await db_session.commit()

    # ECB feed: 1 EUR = 2 USD  ->  EUR per 1 USD = 0.5.
    ecb_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"'
        ' xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">'
        '<Cube><Cube time="2026-06-25">'
        '<Cube currency="USD" rate="2.0"/>'
        '</Cube></Cube></gesmes:Envelope>'
    )

    class _Resp:
        text = ecb_xml

        def raise_for_status(self) -> None:
            return None

    class _Client:
        def __init__(self, *a, **k) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, _url):
            return _Resp()

    monkeypatch.setattr(fx.httpx, "AsyncClient", _Client)

    with _cache_enabled():
        # Warm the memo with the old value.
        assert await fx.load_rates(db_session) == {"EUR": 1.0, "USD": 0.9}

        updated = await fx.refresh_rates(db_session)
        assert updated == 1

        # refresh_rates must have invalidated the memo, so the next read reflects
        # the new ECB rate immediately (no waiting for the TTL).
        assert await fx.load_rates(db_session) == {"EUR": 1.0, "USD": 0.5}
