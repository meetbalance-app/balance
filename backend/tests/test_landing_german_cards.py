"""The German story cards' amounts are the Dutch demo household's September (#1903).

The owner, 1 October 2026 (evening): the German landing shows German shops and German accounts, with
the amounts in euros from the Dutch demo household; only the names become German. The English cards
became American the same way (#1877), with what the American household books. The German figures
are one constant in `landing/src/App.tsx` (`GERMAN_SEPTEMBER`), which the Transfer and Subscriptions
cards read on the German page (the Transactions card, and its REWE, Otto, Amazon.de and salary, left
the page on 11 October 2026).

Held here, because no landing gate can seed a household: each figure is a booking the Dutch
household makes in September 2026, seeded on the clock of 1 October 2026 as the other cards were,
under the Dutch name the German row stands for. The cards printed the Dutch page's own figures
instead, which the household does not book: Spotify at 9.99 on one card and 11.99 on the next, a
salary of 4,200 and an Albert Heijn below its smallest shop. A change to the seed that moves one of
these bookings turns this red, instead of leaving the German page with figures nobody books.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pytest
import time_machine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.models.transaction import Transaction
from app.services import demo_data
from tests.schema_template import create_schema

APP = (Path(__file__).resolve().parents[2] / "landing" / "src" / "App.tsx").read_text(encoding="utf-8")

#: What each German figure stands for in the Dutch household's September: the booking it is.
STANDS_FOR: dict[str, tuple[str, Callable[[Transaction], bool]]] = {
    "spotify": ("Spotify", lambda t: t.counterparty_name == "Spotify"),
    "savings": (
        "the savings deposit (the transfer)",
        lambda t: t.description == "Inleg vakantiesparen",  # allow-dutch: the demo bank's own words
    ),
    "internet": ("Ziggo Internet (Telekom Internet)", lambda t: t.counterparty_name == "Ziggo Internet"),
    "adobe": ("Adobe Creative Cloud", lambda t: t.counterparty_name == "Adobe Creative Cloud"),
    "gym": ("the gym", lambda t: t.counterparty_name == "Gym Membership"),
    "netflix": ("Netflix", lambda t: t.counterparty_name == "Netflix"),
}


def _landing_figures() -> dict[str, Decimal]:
    """`GERMAN_SEPTEMBER` as App.tsx writes it."""
    block = re.search(r"\nconst GERMAN_SEPTEMBER = \{(?P<body>[^}]*)\} as const;", APP)
    assert block, "landing/src/App.tsx has no `const GERMAN_SEPTEMBER = {…} as const`"
    return {k: Decimal(v) for k, v in re.findall(r"(\w+): (\d+(?:\.\d+)?)", block["body"])}


async def _september() -> list[Transaction]:
    """The Dutch household's bookings in September 2026, seeded on 1 October 2026."""
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        with time_machine.travel("2026-10-01 12:00:00", tick=False):
            async with engine.begin() as conn:
                await conn.run_sync(create_schema)
            maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
            async with maker() as session:
                await session.run_sync(demo_data.build_household, "nl")
                await session.commit()
                rows = (await session.execute(select(Transaction))).scalars().all()
                return [t for t in rows if f"{t.booking_date:%Y-%m}" == "2026-09"]
    finally:
        await engine.dispose()


async def test_every_german_figure_is_a_booking_of_the_dutch_households_september() -> None:
    figures = _landing_figures()
    assert sorted(figures) == sorted(STANDS_FOR), "GERMAN_SEPTEMBER holds exactly the German cards' figures"
    september = await _september()
    wrong = []
    for key, (what, is_it) in STANDS_FOR.items():
        booked = sorted({abs(Decimal(str(t.amount))) for t in september if is_it(t)})
        assert booked, f"the Dutch household books no {what} in September 2026"
        if figures[key] not in booked:
            wrong.append(f"{key}: {figures[key]} is not {what} in September ({', '.join(map(str, booked))})")
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize("key", sorted(STANDS_FOR))
def test_the_german_cards_read_each_figure_from_the_one_constant(key: str) -> None:
    """A figure written beside the constant instead would be one nobody holds to the household."""
    assert f"GERMAN_SEPTEMBER.{key}" in APP, f"no German card reads GERMAN_SEPTEMBER.{key}"
