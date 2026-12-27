"""The Dutch demo household's exchange rates and learned memories (#1828).

Found while the American household was built (#1822):

1. THE RATES WERE THE WRONG WAY ROUND. The ECB publishes units per euro — 1.085 dollars to the
   euro — and `fx.refresh_rates` stores the inverse, EUR per unit, which is what `fx.to_eur`
   multiplies by. The Dutch household stored the publication as it stands, so a dollar amount in it
   was converted with the wrong side of the rate: 108.50 dollars came to 117.72 euros, where the
   ECB's table means 100.
2. THE MEMORIES NEVER MATCHED. The engine looks a counterparty up under `normalize_name` (lower
   case, letters and digits only) and `normalize_iban` (upper case, no spaces); the household wrote
   its keys by hand as "albert heijn", "bol.com" and a lower-case IBAN, and two of them named no
   counterparty of the demo at all. The story "as last time" had no hit to tell.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.constants import MONEY_EPSILON
from app.core.timezone import today_local
from app.models.category_memory import CategoryMemory
from app.models.transaction import Transaction
from app.services import demo_data, fx
from app.services.category_memory import derive_keys, lookup_category
from tests.schema_template import create_schema

pytestmark = pytest.mark.asyncio

#: The ECB's reference rate the household seeds: dollars to the euro.
_USD_PER_EUR = 1.085


@pytest.fixture
async def household() -> AsyncIterator[AsyncSession]:
    """The Dutch household, seeded into a database of its own that the test may write to."""
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            await session.run_sync(demo_data.build_household, "nl")
            await session.commit()
            yield session
    finally:
        await engine.dispose()


async def test_a_dollar_row_is_converted_as_the_ecb_table_means_it(household: AsyncSession) -> None:
    day = today_local() - timedelta(days=1)
    household.add(Transaction(
        id="demo-test-dollar-1828", account_id=demo_data._CHECKING_ID, booking_date=day,
        value_date=day, amount=-108.50, currency="USD", counterparty_name="Amazon.com",
    ))
    await household.commit()

    row = await household.get(Transaction, "demo-test-dollar-1828")
    assert row is not None
    rates = await fx.load_rates(household)
    assert fx.to_eur(row.amount, row.currency, rates) == pytest.approx(-108.50 / _USD_PER_EUR, abs=MONEY_EPSILON)
    assert rates["USD"] == pytest.approx(1.0 / _USD_PER_EUR)


async def test_every_learned_memory_hits_a_row_of_the_demo(household: AsyncSession) -> None:
    memories = list((await household.execute(select(CategoryMemory))).scalars())
    assert memories, "the household learned nothing"
    rows = list((await household.execute(select(Transaction))).scalars())
    keys = {key for row in rows for key in derive_keys(row.counterparty_iban, row.counterparty_name, row.description)}
    missing = [(memory.key_kind, memory.key_value) for memory in memories if (memory.key_kind, memory.key_value) not in keys]
    assert missing == [], f"memories no demo row is looked up under: {missing}"


async def test_an_albert_heijn_row_is_filed_as_last_time(household: AsyncSession) -> None:
    row = (
        await household.execute(
            select(Transaction).where(Transaction.counterparty_name == "Albert Heijn").limit(1)
        )
    ).scalar_one()
    category = await lookup_category(
        household, row.counterparty_iban, row.counterparty_name, description=row.description
    )
    assert category == "cat_groceries"
