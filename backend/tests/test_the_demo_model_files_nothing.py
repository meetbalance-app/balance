"""In the demo, as in the product, the model files nothing: it proposes (#1982).

Since the cut of #1310 (#1326) an answer of the model is always held: the row waits in Uncategorized
with the answer as its proposal. The demo's explanation history said otherwise. Of the twelve newest
filed rows of each household, every third carried a decision of the model, so the category
explanation of a filed row named the model as the step that decided it, a state the engine never
produces. A decision of the model now belongs only to a row that waits, as the engine leaves it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.constants import CAT_UNCATEGORIZED
from app.models.categorization_governance import CategorizationDecision
from app.models.transaction import Transaction
from app.services import demo_data
from app.services.categorization_governance import STAGE_ML
from tests.schema_template import create_schema

pytestmark = pytest.mark.asyncio


@pytest.fixture(params=demo_data.DEMO_HOUSEHOLDS)
async def household(request: pytest.FixtureRequest) -> AsyncIterator[AsyncSession]:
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


async def test_every_answer_of_the_model_waits_for_the_reader(household: AsyncSession) -> None:
    decided = (
        await household.execute(
            select(Transaction.id, Transaction.category_id, Transaction.categorization_source, CategorizationDecision)
            .join(CategorizationDecision, CategorizationDecision.transaction_id == Transaction.id)
            .where(CategorizationDecision.stage_name == STAGE_ML)
        )
    ).all()

    assert decided, "the demo still shows what the model proposes"
    filed = [row_id for row_id, category, source, _ in decided if (category, source) != (CAT_UNCATEGORIZED, None)]
    assert filed == [], "a row the model filed, which the engine never does"
    assert all((decision.explanation_json or {}).get("held") for *_, decision in decided), "each answer is held"
