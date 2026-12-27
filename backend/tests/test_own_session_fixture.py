"""The `own_session` fixture actually redirects — for both ways a module can hold the factory.

Nineteen scheduled jobs have no test that runs them, and this fixture is what stands between them
and a normal one. So it is pinned here rather than trusted: a fixture that silently patched nothing
would leave every test that requests it reading an empty database and passing, which is the exact
shape of the defect it was written after (#1206, #1207).

Two shapes, because the codebase has both:
  · `app/main.py` and `services/receipt_ocr.py` do `from app.core.database import
    AsyncSessionLocal` at import time and hold their own reference;
  · `endpoints/sync.py` and `endpoints/transactions.py` import it inside the function, so they read
    `app.core.database` at the moment they run.
Patching one and not the other would half-work, and half-working is what nobody notices.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.asyncio


async def test_it_redirects_a_module_level_holder(own_session: None) -> None:
    import app.main as main_module

    async with main_module.AsyncSessionLocal() as session:
        # The table exists only in the database the fixtures built. Without the fixture this is
        # "no such table: categories" against a second, empty :memory: database.
        count = (await session.execute(text("SELECT COUNT(*) FROM categories"))).scalar()

    assert count is not None


async def test_it_redirects_a_lookup_made_when_the_function_runs(own_session: None) -> None:
    from app.core.database import AsyncSessionLocal  # read now, as `_run_sync` reads it

    async with AsyncSessionLocal() as session:
        count = (await session.execute(text("SELECT COUNT(*) FROM accounts"))).scalar()

    assert count is not None


async def test_without_the_fixture_the_same_call_reaches_a_different_database() -> None:
    """The red half: this is what every one of those nineteen jobs sees in a test today."""
    import app.main as main_module

    with pytest.raises(Exception, match="no such table"):
        async with main_module.AsyncSessionLocal() as session:
            await session.execute(text("SELECT COUNT(*) FROM categories"))
