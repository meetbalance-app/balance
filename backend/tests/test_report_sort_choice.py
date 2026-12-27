"""Her "Sorteren op" (section 20, variant 1), and the reason it could not live in the drawer.

A table is cut to its row limit on this side of the wire. Sorting in the renderer would therefore
order a SLICE that a different order chose: ask for the twenty-five largest amounts and then sort
them by date, and you get "the newest of the twenty-five largest", printed under a heading that
says "newest first". Nothing on the page says which twenty-five, and no reader can tell.

So every test here asks for a LIMIT SMALLER THAN THE DATA and checks WHICH rows survived, never
merely how the survivors are arranged. An assertion about arrangement alone passes on a
renderer-side sort, which is the bug.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.report_planner import _apply_row_limit, _dataset_for_widget

pytestmark = pytest.mark.asyncio

_FROM = date(2026, 6, 1)
_TO = date(2026, 6, 30)

# Amount rank and date rank are DELIBERATELY OPPOSITE, and the alphabet is a third order again.
# A test whose three orders agree cannot tell them apart.
_SPEND = [
    # name,        amount, day
    ("Zenith",      500.0,  2),
    ("Meridian",    400.0,  8),
    ("Delta",       300.0, 14),
    ("Borealis",    200.0, 20),
    ("Aurora",      100.0, 26),
]


async def _seed(db: AsyncSession) -> None:
    db.add(
        Account(
            id="a_sort", iban="NL00SRT0000000001", name="Main", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db.flush()
    db.add_all([
        Transaction(
            id=f"t_sort_{name}", account_id="a_sort",
            booking_date=date(2026, 6, day), value_date=date(2026, 6, day),
            amount=-amount, currency="EUR",
            counterparty_name=name, is_internal_transfer=False,
        )
        for name, amount, day in _SPEND
    ])
    await db.commit()


async def _merchants(db: AsyncSession, sort: str | None, limit: int) -> list[str]:
    filters: dict[str, object] = {"limit": limit}
    if sort is not None:
        filters["sort"] = sort
    rows = await _dataset_for_widget(
        db=db,
        datasource_key="top_merchants_by_volume",
        from_date=_FROM,
        to_date=_TO,
        dimensions=["merchant"],
        metrics=["amount"],
        merged_filters=filters,
    )
    return [str(row.get("merchant") or "") for row in _apply_row_limit(rows, filters)]


async def test_the_default_order_is_the_one_the_planner_has_always_produced(
    db_session: AsyncSession,
) -> None:
    """No `sort` key means no change. A saved report may not reorder because a control shipped."""
    await _seed(db_session)
    assert await _merchants(db_session, None, 2) == ["Zenith", "Meridian"]
    assert await _merchants(db_session, "amount_desc", 2) == ["Zenith", "Meridian"]


async def test_lowest_first_keeps_the_smallest_rows_not_the_largest_ones_reversed(
    db_session: AsyncSession,
) -> None:
    """THE ASSERTION THIS FILE EXISTS FOR.

    Sorted in the renderer, a limit of two would hand back Zenith and Meridian — the two LARGEST —
    and then print them smallest-first, so the page would read "Meridian, Zenith" under a heading
    saying "amount, lowest first" while the household's two smallest counterparties were never in
    the payload at all. Sorted here, the two smallest survive the cut.
    """
    await _seed(db_session)
    assert await _merchants(db_session, "amount_asc", 2) == ["Aurora", "Borealis"]


async def _months(db: AsyncSession, sort: str | None, limit: int) -> list[str]:
    filters: dict[str, object] = {"limit": limit}
    if sort is not None:
        filters["sort"] = sort
    rows = await _dataset_for_widget(
        db=db,
        datasource_key="income_vs_expense_trend",
        from_date=date(2026, 4, 1),
        to_date=date(2026, 6, 30),
        dimensions=["month"],
        metrics=["expense"],
        merged_filters=filters,
    )
    return [str(row.get("month") or "") for row in _apply_row_limit(rows, filters)]


async def _seed_months(db: AsyncSession) -> None:
    """Three months whose SIZE ranking is the reverse of their DATE ranking."""
    db.add(
        Account(
            id="a_month", iban="NL00MTH0000000001", name="Main", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db.flush()
    db.add_all([
        Transaction(
            id=f"t_month_{month}", account_id="a_month",
            booking_date=date(2026, month, 10), value_date=date(2026, month, 10),
            amount=-amount, currency="EUR",
            counterparty_name="Shop", is_internal_transfer=False,
        )
        for month, amount in ((4, 900.0), (5, 600.0), (6, 300.0))
    ])
    await db.commit()


async def test_newest_first_keeps_the_newest_rows(db_session: AsyncSession) -> None:
    """THE SECOND HALF OF THE SAME POINT, on a dataset that has a date to sort by.

    April is the biggest month and June the smallest, so a cut made on size keeps April and May
    while a cut made on date keeps June and May. The two answers share one row, which is exactly
    enough for a wrong implementation to look plausible and not enough for it to pass.
    """
    await _seed_months(db_session)
    assert await _months(db_session, "date_desc", 2) == ["2026-06", "2026-05"]
    assert await _months(db_session, "amount_desc", 2) == ["2026-04", "2026-05"]


async def test_alphabetical_keeps_the_first_names(db_session: AsyncSession) -> None:
    await _seed(db_session)
    assert await _merchants(db_session, "label_asc", 2) == ["Aurora", "Borealis"]


async def test_an_unknown_order_changes_nothing(db_session: AsyncSession) -> None:
    """A sort nobody recognises must not reorder anything.

    The alternative — falling back to "some" order — is how a saved report starts printing a
    different set of rows after a rename that nobody connected to it.
    """
    await _seed(db_session)
    assert await _merchants(db_session, "by_vibes", 2) == ["Zenith", "Meridian"]


async def test_a_date_order_on_a_dataset_with_no_date_leaves_the_rows_alone(
    db_session: AsyncSession,
) -> None:
    """`top_merchants_by_volume` carries one dimension and it is not a date.

    Asked to sort by a column it does not have, the honest answer is the order it already had —
    not a partial order that looks like an answer. The rows a limit keeps are then still the rows
    the reader's other setting asked for.
    """
    await _seed(db_session)
    assert await _merchants(db_session, "date_desc", 5) == [
        "Zenith", "Meridian", "Delta", "Borealis", "Aurora",
    ]
