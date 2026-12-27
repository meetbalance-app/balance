"""The demo's envelopes put aside keep what they did not spend (#2117, item 4).

Both households seed the wedding (given 4,200, spent 3,968.40) and the move (given 1,500, spent
1,412.75) as closed envelope rows, and booked no transaction in either category. The balance a
hidden envelope keeps is walked from the bookings (`budget_envelopes.hidden_envelopes`), so the
Budgets screen's hidden line showed 4,200 and 1,500 kept, the whole budget. The spend is booked now,
in the month each envelope ended, so the walk keeps 231.60 and 87.25, the rows' own closing balances.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.timezone import today_local
from app.models.budget_envelope import BudgetEnvelope
from app.services import demo_data
from app.services.budget_envelopes import hidden_envelopes, month_key_for_date
from tests.schema_template import create_schema

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture(params=demo_data.DEMO_HOUSEHOLDS)
async def household(request: pytest.FixtureRequest) -> AsyncIterator[AsyncSession]:
    """A fresh demo household in a database of its own."""
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            await session.run_sync(demo_data.build_household, request.param)
            await session.commit()
            yield session
    finally:
        await engine.dispose()


async def test_each_envelope_put_aside_keeps_what_it_did_not_spend(household: AsyncSession) -> None:
    kept = {
        envelope.category_id: envelope.balance
        for envelope in await hidden_envelopes(household, month_key_for_date(today_local()))
    }
    assert {category: None if money is None else money.amount for category, money in kept.items()} == {
        "cat_wedding": Decimal("231.60"),
        "cat_moving": Decimal("87.25"),
    }


async def test_the_balance_kept_is_the_closed_rows_own(household: AsyncSession) -> None:
    """The walk and the stored rows tell one story: what each closed row says it left."""
    rows = (
        await household.execute(
            select(BudgetEnvelope).where(BudgetEnvelope.category_id.in_(["cat_wedding", "cat_moving"]))
        )
    ).scalars().all()
    assert {row.category_id: row.closing_balance for row in rows} == {
        "cat_wedding": pytest.approx(231.60),
        "cat_moving": pytest.approx(87.25),
    }
