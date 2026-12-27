"""Every engine that runs a counterparty's conditions folds a non-ASCII capital (#1969).

`counterparty_conditions` compares `unicode_lower(counterparty_name)` with Python's `str.lower`,
because SQLite's own `lower()` folds ASCII only. The function is registered per connection, so an
engine without it fails the page and the copilot's answers with "no such function": the app's
engine, the suite's engine and each demo household's engine are asked here, so the suite cannot
pass on a function the running app lacks.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.services import demo_data

pytestmark = pytest.mark.asyncio

_FOLD = select(func.unicode_lower("MÜLLER ÉCOLE ΣΟΦΊΑ"), func.unicode_lower(None), func.lower("MÜLLER"))


async def _folded(session: AsyncSession) -> tuple[object, ...]:
    return tuple((await session.execute(_FOLD)).one())


async def test_the_apps_engine(db_session: AsyncSession) -> None:
    async with AsyncSessionLocal() as session:
        # SQLite's own lower() is left as it is: other queries and old migrations read it.
        assert await _folded(session) == ("müller école σοφία", None, "mÜller")


async def test_the_suites_engine(db_session: AsyncSession) -> None:
    assert await _folded(db_session) == ("müller école σοφία", None, "mÜller")


@pytest.mark.parametrize("household", demo_data.DEMO_HOUSEHOLDS)
async def test_each_demo_households_engine(household: str) -> None:
    maker = await demo_data.get_demo_sessionmaker(household)
    async with maker() as session:
        assert await _folded(session) == ("müller école σοφία", None, "mÜller")
