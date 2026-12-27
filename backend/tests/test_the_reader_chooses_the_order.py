"""The board's order is the reader's, and a weekly envelope can be topped up rather than added to.

TWO CHANGES, ONE REVISION, and they share a file because they share a table.

WHAT THE ORDER IS FOR, and it is not decoration. Auto-assign fills in board order until Ready to
assign is gone (designer's section 6), so the board's order IS the priority when the pot is short.
Measured on 9 September 2026: that order was `Category.name.asc()`, so Boodschappen was funded
before Huur because B comes before H. Nobody chose it and no reader could predict it. The right order
funds by when the money is NEEDED and falls back on the reader's own order only to break a tie --
and lets them set it.

NULLS LAST IS THE HALF THAT MATTERS on a half-ordered board: what the reader placed stays where they
put it, and everything they have not touched follows underneath in the order it always had. A
database nobody has reordered therefore lists exactly as it did before the column existed, which is
what makes this safe to ship before any screen can write to it.

WHY `weeklyRefill` EXISTS. The other six pair a cadence with a behaviour, but only for the month:
`monthly` sets aside X every month, `refill` tops the balance up TO X. Weekly had only the set-aside
half, so the commonest envelope there is could not be expressed -- 100 for groceries each week,
with what is left over counting toward next week. Under `weekly` that leftover compounds instead of
counting.
"""

from __future__ import annotations

import math

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import TARGET_TYPES, Category
from app.services import exact_figures
from app.services.budget_envelopes import (
    WEEKS_PER_MONTH,
    get_month_envelopes,
    target_needed_in_base,
)

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"


def _needed(target_type: str, *, amount: float, budgeted: float, available: float) -> float:
    """The exact need (#1849), each amount read into the base and the answer read back out."""
    figure = target_needed_in_base(
        target_type=target_type,
        target_amount=exact_figures.read(amount, "EUR"),
        target_date=None,
        budgeted=exact_figures.read(budgeted, "EUR"),
        available=exact_figures.read(available, "EUR"),
        month_key=_MONTH,
        target_snoozed_month=None,
        base="EUR",
    )
    return math.nan if figure is None else float(figure.amount)


async def test_weekly_refill_counts_what_is_already_in_the_envelope() -> None:
    """100 a week is 435 a month. With 300 already in it, it asks for 135 -- not another 435."""
    assert _needed("weeklyRefill", amount=100.0, budgeted=0.0, available=300.0) == pytest.approx(
        WEEKS_PER_MONTH * 100.0 - 300.0
    )


async def test_weekly_still_sets_aside_and_that_is_the_whole_difference() -> None:
    """THE PAIR IS THE POINT. Same 100 a week, same 300 in the envelope: `weekly` reads what was
    ASSIGNED this month (0) and asks for the full 435, so the balance compounds. That behaviour is
    right for a holiday fund and wrong for groceries, and until now it was the only one on offer."""
    assert _needed("weekly", amount=100.0, budgeted=0.0, available=300.0) == pytest.approx(
        WEEKS_PER_MONTH * 100.0
    )


async def test_a_weekly_refill_that_is_already_full_asks_for_nothing() -> None:
    assert _needed("weeklyRefill", amount=100.0, budgeted=0.0, available=500.0) == 0.0


async def test_the_seventh_kind_is_in_the_list_the_database_constraint_is_built_from() -> None:
    """`TARGET_TYPES` builds the CHECK for a fresh database, so a kind the code writes and the
    tuple does not name is a row the database refuses at runtime and nothing catches earlier."""
    assert "weeklyRefill" in TARGET_TYPES
    # AND THE ONE THAT COMPLETED THE THIRD PAIR, a day later: `yearly` tops the balance up, so
    # "put X aside every year regardless of what is in there" had no kind either.
    assert "yearlySetAside" in TARGET_TYPES
    assert len(TARGET_TYPES) == 8


async def test_the_board_follows_the_reader_and_then_the_alphabet(
    db_session: AsyncSession,
) -> None:
    """THE CASE THE ALPHABET GOT WRONG. Rent placed first, groceries and fuel untouched: rent leads
    even though R is last, and the two the reader never moved keep their own order underneath."""
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db_session.add_all(
        [
            Category(id="cat_rent", name="Rent (order)", monthly_budget=1200.0, sort_order=1),
            Category(id="cat_fuel", name="Fuel (order)", monthly_budget=120.0),
            Category(id="cat_food", name="Boodschappen (order)", monthly_budget=400.0),
        ]
    )
    await db_session.commit()

    rows = await get_month_envelopes(db_session, _MONTH)
    names = [row.category.name for row in rows]

    assert names == ["Rent (order)", "Boodschappen (order)", "Fuel (order)"], (
        "what the reader placed comes first; what they did not follows alphabetically"
    )


async def test_a_board_nobody_ordered_reads_exactly_as_it_did(
    db_session: AsyncSession,
) -> None:
    """THE SAFETY OF SHIPPING THE COLUMN BEFORE ANY SCREEN WRITES TO IT. Every row NULL means every
    row falls through to the name, which is the order this board has always had."""
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db_session.add_all(
        [
            Category(id="cat_c", name="Clothing (order)", monthly_budget=80.0),
            Category(id="cat_a", name="Boodschappen (order)", monthly_budget=400.0),
            Category(id="cat_b", name="Fuel (order)", monthly_budget=120.0),
        ]
    )
    await db_session.commit()

    rows = await get_month_envelopes(db_session, _MONTH)

    assert [row.category.name for row in rows] == ["Boodschappen (order)", "Clothing (order)", "Fuel (order)"]


async def test_reordering_writes_the_position_of_every_id_given(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE WHOLE LIST, NOT ONE MOVE. The order that lands is the order the reader was looking at."""
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db_session.add_all(
        [
            Category(id="cat_r1", name="Rent (reorder)", monthly_budget=1200.0),
            Category(id="cat_r2", name="Boodschappen (reorder)", monthly_budget=400.0),
            Category(id="cat_r3", name="Fuel (reorder)", monthly_budget=120.0),
        ]
    )
    await db_session.commit()

    response = await client.post(
        "/api/v1/categories/reorder",
        json={"category_ids": ["cat_r1", "cat_r3", "cat_r2"]},
    )
    assert response.status_code == 204, response.text

    rows = await get_month_envelopes(db_session, _MONTH)
    assert [row.category.name for row in rows] == [
        "Rent (reorder)",
        "Fuel (reorder)",
        "Boodschappen (reorder)",
    ]


async def test_an_id_that_is_not_a_category_writes_nothing_at_all(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A PARTIAL RENUMBER IS AN ORDER NOBODY CHOSE, and afterwards it looks deliberate. So the ids
    are checked before anything is written, and a bad one leaves the board exactly as it was."""
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db_session.add_all(
        [
            Category(id="cat_k1", name="Rent (keep)", monthly_budget=1200.0),
            Category(id="cat_k2", name="Boodschappen (keep)", monthly_budget=400.0),
        ]
    )
    await db_session.commit()

    response = await client.post(
        "/api/v1/categories/reorder",
        json={"category_ids": ["cat_k1", "cat_nope"]},
    )
    assert response.status_code == 404

    rows = await get_month_envelopes(db_session, _MONTH)
    assert [row.category.name for row in rows] == ["Boodschappen (keep)", "Rent (keep)"], (
        "still the alphabet, because nothing was written"
    )


async def test_the_category_list_carries_the_order_the_settings_screen_draws(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE LIST HAS TO SAY THE ORDER (#1078, F54). The Categories settings screen drags the order
    the board reads, so the list it is drawn from carries it -- and a category nobody placed says
    so with a null rather than a number nobody chose."""
    db_session.add_all(
        [
            Category(id="cat_l1", name="Rent (list)"),
            Category(id="cat_l2", name="Groceries (list)"),
            Category(id="cat_l3", name="Fuel (list)"),
        ]
    )
    await db_session.commit()

    response = await client.post(
        "/api/v1/categories/reorder", json={"category_ids": ["cat_l2", "cat_l1"]}
    )
    assert response.status_code == 204, response.text

    listed = {row["id"]: row for row in (await client.get("/api/v1/categories")).json()}
    assert listed["cat_l2"]["sort_order"] == 0
    assert listed["cat_l1"]["sort_order"] == 1
    assert listed["cat_l3"]["sort_order"] is None
