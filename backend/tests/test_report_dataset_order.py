"""The report datasets state their own row order (#742).

`_grouped_transaction_dataset` grouped without ordering, so six of the fourteen datasources
returned rows in whatever order the engine produced. Two things downstream read that order:
`_apply_row_limit` keeps `dataset[:limit]`, deciding which rows a limited widget drops, and the
`latest` aggregation takes the last row.

WHAT COULD NOT BE PROVEN, AND IT IS THE HONEST HALF OF THIS FILE. A behavioural test cannot fail
here: SQLite answers a `GROUP BY` through a sorter keyed on the grouping expressions, so the rows
come back in group-key order whether or not an `ORDER BY` is written. The first version of this
file asserted the visible order and passed with the `order_by` REMOVED — an assertion that cannot
fail, in the same session whose whole subject is assertions that cannot fail.

So the behavioural tests below pin the CONTRACT (the order is the grouped dimensions, and a row
limit therefore keeps a stated subset) and would catch a change of dimension order or of the
limit's direction. What guards the clause itself is the source assertion at the bottom, for the
reason `cashflow-bar-invariants.test.ts` gives: an ordering nobody wrote down is not a promise,
it is today's query plan. A future index, a schema change, or another engine moves it.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_planner import _apply_row_limit, _dataset_for_widget

pytestmark = pytest.mark.asyncio

_FROM = date(2026, 6, 1)
_TO = date(2026, 6, 30)

# Ids and names are given OPPOSITE sort orders on purpose: a test that confuses which of the two
# the query orders by cannot then pass by coincidence.
_CATEGORIES = [("c_1_zinc", "Zinc"), ("c_2_alpha", "Alpha"), ("c_3_mango", "Mango"),
               ("c_4_beta", "Beta"), ("c_5_yarrow", "Yarrow"), ("c_6_cedar", "Cedar")]


async def _seed(db: AsyncSession, *, reverse: bool) -> None:
    db.add(
        Account(id="a_ord", iban="NL00ORD0000000001", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    rows = list(reversed(_CATEGORIES)) if reverse else list(_CATEGORIES)
    db.add_all([Category(id=cid, name=name) for cid, name in rows])
    await db.flush()
    db.add_all([
        Transaction(
            id=f"t_{cid}", account_id="a_ord",
            booking_date=date(2026, 6, 5), value_date=date(2026, 6, 5),
            amount=-100.0 - i, currency="EUR", category_id=cid,
            counterparty_name="Shop", is_internal_transfer=False,
        )
        for i, (cid, _name) in enumerate(rows)
    ])
    await db.commit()


async def _rows(db: AsyncSession) -> list[dict]:
    return await _dataset_for_widget(
        db=db,
        datasource_key="cashflow_by_category",
        from_date=_FROM,
        to_date=_TO,
        dimensions=["category"],
        metrics=["expense"],
        merged_filters={},
    )


# The query groups (and now orders) by `coalesce(Category.name, "Uncategorized")` — the NAME, not
# the id. Measured rather than assumed: an earlier version of this file ordered by id on the
# strength of a `category_names` lookup that belongs to the split-aware branch, not to this query.
_EXPECTED = sorted(name for _cid, name in _CATEGORIES)


async def test_rows_come_back_in_the_grouped_dimension_order(db_session: AsyncSession) -> None:
    """The order is the dimension the query groups by, which for `category` is the NAME."""
    await _seed(db_session, reverse=False)
    assert [r.get("category") for r in await _rows(db_session)] == _EXPECTED


async def test_insertion_order_does_not_change_the_answer(db_session: AsyncSession) -> None:
    """The #514 shape: same rows in, opposite insertion order, same answer out."""
    await _seed(db_session, reverse=True)
    assert [r.get("category") for r in await _rows(db_session)] == _EXPECTED


async def test_a_row_limit_keeps_a_stated_subset(db_session: AsyncSession) -> None:
    """A cut over an unordered set drops arbitrary rows; over a stated one it drops named rows."""
    await _seed(db_session, reverse=True)
    kept = _apply_row_limit(await _rows(db_session), {"limit": 3})
    assert [r.get("category") for r in kept] == _EXPECTED[:3]


def test_the_helper_writes_its_order_down() -> None:
    """THE ONE ASSERTION HERE THAT CAN FAIL, and the reason the others are not enough.

    Every behavioural test above passes with the `order_by` deleted, because today's engine
    happens to return group-key order. An order that holds by accident is not a contract: it is
    one index or one engine away from moving, and it moves silently — two runs of the same report
    printing different rows, with nothing in the app having changed.
    """
    src = Path(__file__).resolve().parents[1] / "app/services/report_planner.py"
    body = src.read_text(encoding="utf-8")
    assert ".group_by(*group_exprs).order_by(*group_exprs)" in body, (
        "the shared grouped-dataset helper must state its row order, not inherit today's query plan"
    )


def test_the_extreme_is_measured_before_the_cut() -> None:
    """A superlative is a claim about the whole set, so it is measured on the whole set.

    The page's "Top {dimension}" line ranked the rows it was handed. With a row limit that is the
    biggest of a slice under a label that says the biggest of everything — and the winner is
    exactly the row a cut is most likely to drop when the order is not by size.
    """
    from app.services.report_planner import _metric_extremes

    dataset = [
        {"category": "Alpha", "expense": 100.0},
        {"category": "Beta", "expense": 250.0},
        {"category": "Zinc", "expense": 900.0},   # the real winner, and last in name order
    ]
    drawn = _apply_row_limit(dataset, {"limit": 2})
    assert [r["category"] for r in drawn] == ["Alpha", "Beta"], "the cut drops the winner"

    extreme = _metric_extremes(dataset, ["category"], ["expense"])["expense"]
    assert extreme["category"] == "Zinc"
    assert extreme["value"] == 900.0
    # And the page, ranking only what it was handed, would have said Beta.
    assert max(drawn, key=lambda r: abs(r["expense"]))["category"] == "Beta"


def test_a_hole_makes_the_superlative_unanswerable() -> None:
    """Same rule as the total beside it: the biggest of a set with a hole is not the biggest."""
    from app.services.report_planner import _metric_extremes

    holed = [
        {"category": "Alpha", "expense": 100.0},
        {"category": "Beta", "expense": None},
    ]
    assert "expense" not in _metric_extremes(holed, ["category"], ["expense"])


def test_a_subtotal_row_cannot_win() -> None:
    """A datasource that writes its own total must not be ranked against its own members."""
    from app.services.report_planner import _metric_extremes

    with_total = [
        {"category": "Alpha", "expense": 100.0},
        {"category": "Total", "expense": 9999.0, "kind": "total"},
    ]
    assert _metric_extremes(with_total, ["category"], ["expense"])["expense"]["category"] == "Alpha"
