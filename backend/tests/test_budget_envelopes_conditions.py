"""Three helpers of the envelopes, condition by condition — issue #1789.

`budget_envelopes` has a mutation run of its own, monthly (`.github/workflows/mutmut-envelopes.yml`):
the money run has no room for its 3,371 mutants. A run over the three helpers the issue names
left ten of their mutants alive and six with no test at all: the refusal of a trace difference
and its message, the counterpart a move is read with, and `effective_budget`, which no test
called. Each gets what needs it here.

Three change nothing `_move_counterparts` returns, so no test here reads them:
  * its query without `source_id IN (…)`: every posting it is asked about carries a source id from
    that list, so the other rows it would read as well are never looked up;
  * the join to the category without its `ON` clause, as `None` or left out (two mutants):
    SQLAlchemy then joins on the one foreign key between the two tables,
    `budget_envelope.category_id`, which is the clause written out.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.services import budget_envelopes
from app.services.budget_envelopes import (
    _refuse_a_difference,
    apply_manual_change,
    effective_budget,
    envelope_movements,
    move_between_envelopes,
)
from tests.conftest import BaseCurrency


def _eur(text: str) -> Money:
    return Money(Decimal(text), "EUR")


@pytest.mark.parametrize(("total", "refused"), [("0.30", False), ("0.31", True), ("0.29", True)])
def test_the_steps_add_up_to_the_figure_in_whole_minor_units(total: str, refused: bool) -> None:
    """0.10 + 0.20 is 0.30 exactly in cents (#1849): a cent is a difference."""
    terms: list[Money | None] = [_eur("0.10"), _eur("0.20")]
    if refused:
        with pytest.raises(ValueError):
            _refuse_a_difference(_eur(total), terms, base="EUR", figure_id="budget.test")
    else:
        _refuse_a_difference(_eur(total), terms, base="EUR", figure_id="budget.test")


def test_a_withheld_term_decides_nothing() -> None:
    _refuse_a_difference(_eur("800.25"), [None], base="EUR", figure_id="budget.test")


def test_the_refusal_names_the_figure_and_no_amount() -> None:
    with pytest.raises(ValueError) as refused:
        _refuse_a_difference(
            _eur("800.25"), [_eur("0")], base="EUR", figure_id=budget_envelopes.BOARD_SPENT_FIGURE_ID
        )

    assert str(refused.value) == (
        f"{budget_envelopes.BOARD_SPENT_FIGURE_ID}: the steps miss the figure, and no term is "
        "rounded on its own"
    )
    assert "800" not in str(refused.value)


async def _categories(db: AsyncSession) -> None:
    db.add_all(
        Category(id=cid, name=name, monthly_budget=0.0)
        for cid, name in (("cat_bc_clothing", "Clothing"), ("cat_bc_groceries", "Groceries"))
    )
    await db.flush()


async def test_a_move_names_the_other_envelopes_category_as_well_as_its_name(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _categories(db_session)
    month = f"{today_local():%Y-%m}"
    await move_between_envelopes(
        db_session, month_key=month, from_category_id="cat_bc_groceries",
        to_category_id="cat_bc_clothing", amount=Money(Decimal(40), base_currency),
    )
    await db_session.commit()

    (move,) = await envelope_movements(db_session, month_key=month, category_id="cat_bc_clothing")

    assert move.amount == Money(Decimal(40), base_currency)
    assert move.counterpart_category_id == "cat_bc_groceries"
    assert move.counterpart_name == "Groceries"


async def test_an_allocation_keeps_its_own_source_id_and_has_no_counterpart(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """An allocation is written with a source id of its own (`manual:…`), which no posting in any
    other envelope shares: it is read beside a move, with no counterpart."""
    await _categories(db_session)
    month = f"{today_local():%Y-%m}"
    await apply_manual_change(
        db_session, month_key=month, category_id="cat_bc_clothing",
        amount=Money(Decimal(100), base_currency), posting_type="allocate", notes=None,
    )
    await move_between_envelopes(
        db_session, month_key=month, from_category_id="cat_bc_groceries",
        to_category_id="cat_bc_clothing", amount=Money(Decimal(40), base_currency),
    )
    await db_session.commit()

    moves = await envelope_movements(db_session, month_key=month, category_id="cat_bc_clothing")

    assert sorted(
        ((m.amount.amount, m.counterpart_category_id, m.counterpart_name) for m in moves),
        key=lambda move: move[0],
    ) == [
        (Decimal("40.00"), "cat_bc_groceries", "Groceries"),
        (Decimal("100.00"), None, None),
    ]
    assert {m.amount.currency for m in moves} == {base_currency}


@pytest.mark.parametrize("base", ["EUR", "USD"])
@pytest.mark.parametrize(
    ("opening", "budgeted", "budget"),
    [
        # What was carried in, and what was assigned this month.
        (120.5, 30.25, "150.75"),
        # A deficit carried in lowers it.
        (-20.0, 50.0, "30.00"),
        # To the cent: a carry-over holding a crumb below it does not show the crumb.
        (100.004, 50.0, "150.00"),
    ],
)
def test_the_budget_available_this_month_is_the_carry_over_and_the_allocation(
    opening: float, budgeted: float, budget: str, base: str
) -> None:
    envelope = BudgetEnvelope(opening_balance=opening, budgeted_amount=budgeted)

    assert effective_budget(envelope, base) == Money(Decimal(budget), base)
