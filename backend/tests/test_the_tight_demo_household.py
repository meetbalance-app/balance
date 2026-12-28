"""The recorded demo's third household: a family on a tight budget.

It is on the website to show Balance where money is short, so what is held here is that story: what
is free is positive and never roomy, whatever day the demo is recorded on, and the books close.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
import time_machine
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.api.v1.endpoints.dashboard import get_safe_to_spend
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import demo_data
from app.services import demo_household_tight as tight
from tests.schema_template import create_schema

_OPENING = {tight.CHECKING_ID: tight.CHECKING_OPENING, tight.SAVINGS_ID: tight.SAVINGS_OPENING}


@pytest.fixture
async def empty() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        async with async_sessionmaker(engine, expire_on_commit=False, autoflush=False)() as session:
            yield session
    finally:
        await engine.dispose()


# The 1st (paid, nothing gone out), the middle, the days around the child care, and a leap day.
@pytest.mark.parametrize(
    "day", ["2027-01-01", "2027-01-15", "2027-04-28", "2027-06-30", "2028-02-29", "2026-12-31"]
)
async def test_little_is_free_and_the_books_close(empty: AsyncSession, day: str) -> None:
    with time_machine.travel(f"{day} 12:00:00", tick=False):
        await empty.run_sync(demo_data.build_household, "tight")
        await empty.commit()

        free = (await get_safe_to_spend(empty)).safe_to_spend
        assert free is not None
        assert 0 < free.amount < 1000

        newest = (await empty.execute(select(func.max(Transaction.booking_date)))).scalar_one()
        assert newest <= today_local()
        assert newest >= today_local() - timedelta(days=7)

        booked = dict(
            (await empty.execute(
                select(Transaction.account_id, func.sum(Transaction.amount)).group_by(
                    Transaction.account_id
                )
            )).tuples().all()
        )
        accounts = {a.id: a.balance for a in (await empty.execute(select(Account))).scalars()}
        for account, opening in _OPENING.items():
            assert accounts[account] == pytest.approx(opening + booked[account], abs=0.01)
            assert accounts[account] > 0


def test_no_live_demo_serves_it() -> None:
    assert "tight" not in demo_data.DEMO_HOUSEHOLDS
    assert set(demo_data.RECORDED_HOUSEHOLDS) - set(demo_data.DEMO_HOUSEHOLDS) == {"tight"}
