"""The Insights card on the landing is the demo's own finding 01 (#1897).

The owner, 1 October 2026 (evening): the Insights story on the landing gets a new drawing and better
words, and the report for the accountant is named briefly, never as the main thing. Its card
(`StoodOutCard` in `landing/src/App.tsx`) is the app's finding 01, the category that ran furthest
above its normal in the last whole month, and it holds thirteen months of that category
(`STOOD_OUT`): the twelve its normal is made of, then the month itself. The landing derives the
rest by the server's rules and draws the last twelve as the app draws a finding (#2063), and
`scripts/check_landing_render.mjs` holds the rendered card to that derivation, that drawing and the
app's words.

Held here, because no landing gate can seed a household: those thirteen months are what
`insights_page.build_month` answers for September 2026 on the clock of 1 October 2026, the day the
other cards' amounts were seeded (the American household's Shopping on the English page, the Dutch
household's groceries on the Dutch and German pages); finding 01 is that category, above its normal;
the twelve months the card draws are that finding's own `spark`, the line the app draws under it;
and the normal and the difference the card derives are the server's. A change to the demo seed
that moves one of those months turns this red, instead of leaving the landing to tell a story the
demo no longer tells.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest
import time_machine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.services import demo_data, insights_page
from tests.schema_template import create_schema

APP = (Path(__file__).resolve().parents[2] / "landing" / "src" / "App.tsx").read_text(encoding="utf-8")
CENT = Decimal("0.01")
#: The page each household's months are shown on, and the category the card names there.
CARDS = {"us": "cat_shopping", "nl": "cat_groceries"}


def _landing_months(household: str) -> list[Decimal]:
    """The thirteen months `STOOD_OUT` holds for ``household``, as App.tsx writes them."""
    block = re.search(r"export const STOOD_OUT = \{(?P<body>.*?)\} as const;", APP, re.S)
    assert block, "landing/src/App.tsx exports no `STOOD_OUT = {…} as const`"
    found = re.search(rf"\b{household}: \[(?P<values>[^\]]*)\]", block["body"])
    assert found, f"STOOD_OUT has no {household}: […]"
    return [Decimal(v.strip()) for v in found["values"].split(",") if v.strip()]


def _cents(value: Any) -> Decimal:
    """An amount the page answers with (a `Money`), as the card writes it: to the cent."""
    return Decimal(value.amount).quantize(CENT, rounding=ROUND_HALF_UP)


async def _september(household: str) -> dict[str, Any]:
    """What the Insights page answers for September 2026, seeded and asked on 1 October 2026."""
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        with time_machine.travel("2026-10-01 12:00:00", tick=False):
            async with engine.begin() as conn:
                await conn.run_sync(create_schema)
            maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
            async with maker() as session:
                await session.run_sync(demo_data.build_household, household)
                await session.commit()
                return await insights_page.build_month(session, "2026-09")
    finally:
        await engine.dispose()


def _derived(months: Sequence[Decimal]) -> tuple[Decimal, Decimal]:
    """The card's derivation, by the server's rules: the normal is the mean of the twelve before
    (`insights.normal_of`), the difference the month less the normal."""
    before = list(months[:12])
    normal = (sum(before, Decimal(0)) / len(before)).quantize(CENT, rounding=ROUND_HALF_UP)
    return normal, months[12] - normal


@pytest.mark.parametrize("household", sorted(CARDS))
async def test_the_insights_card_holds_the_demo_households_september(household: str) -> None:
    months = _landing_months(household)
    page = await _september(household)

    category = next(c for c in page["categories"] if c["id"] == CARDS[household])
    shown = page["months"].index("2026-09")
    assert len(months) == 13
    assert [_cents(v) for v in category["values"][shown - 12 : shown + 1]] == months

    first = page["findings"][0]
    assert (first["kind"], first["category_id"]) == ("category_above_normal", CARDS[household])
    assert [_cents(v) for v in first["spark"]] == months[1:]
    normal, difference = _derived(months)
    assert _cents(first["normal_month"]) == normal
    assert _cents(first["difference"]) == difference
