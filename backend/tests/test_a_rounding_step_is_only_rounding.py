"""A trace's steps add up to its figure, and nothing absorbs a difference (#1720, #1849).

The board's traces ended on a rounding step so the steps reconciled to the figure exactly. It had no
bound: the board's total is summed apart from the terms it is explained by, so a row that is
wrong (#1257) arrived as "Rounding adjustment 800" and the trace still reconciled -- a trace
describing a sum other than its figure, which `traced_figures.py` says a trace cannot do. #1720
bounded the step by half a cent per rounded term. Since #1849 every term is exact on the base's
grid and each total is their sum, so there is nothing for a rounding step to absorb: the builders
compare the steps with the figure in whole minor units and refuse any difference, a cent included.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from app.core.money import Money
from app.schemas.figure_trace import FigureTrace
from app.services import budget_envelopes

_NOW = datetime(2026, 6, 20, 9, 0, 0)


def _eur(amount: float) -> Money:
    return Money(Decimal(repr(amount)), "EUR")


def _available(total_available: float) -> FigureTrace:
    return budget_envelopes.build_board_available_traced(
        total_opening=_eur(0.0),
        total_budgeted=_eur(400.0),
        total_spent=_eur(331.5),
        total_available=_eur(total_available),
        envelope_count=1,
        computed_at=_NOW,
        base="EUR",
    )


def test_the_available_trace_refuses_a_difference_its_terms_do_not_hold() -> None:
    """The issue's numbers: opening 0, budget 400, spent 331.50 is 68.50, and 868.50 shown."""
    with pytest.raises(ValueError, match="miss the figure"):
        _available(868.5)


def test_a_cent_is_refused_too_and_the_exact_sum_needs_no_rounding_step() -> None:
    with pytest.raises(ValueError, match="miss the figure"):
        _available(68.51)
    trace = _available(68.5)
    assert not [s for s in trace.steps if s.op == "rounding_adjustment"]
    assert trace.reconciles()


def test_the_spent_trace_refuses_a_difference_its_rows_do_not_hold() -> None:
    entries: list[tuple[str, str, Money | None]] = [("cat_a", "A", _eur(120.0)), ("cat_b", "B", _eur(211.5))]
    for total in (1131.5, 331.51):
        with pytest.raises(ValueError, match="miss the figure"):
            budget_envelopes.build_board_spent_traced(
                entries=entries, total=_eur(total), computed_at=_NOW, base="EUR"
            )

    trace = budget_envelopes.build_board_spent_traced(
        entries=entries, total=_eur(331.5), computed_at=_NOW, base="EUR"
    )
    assert trace.reconciles()


def test_the_close_trace_refuses_a_difference_its_entries_do_not_hold() -> None:
    entries = [("cat_a", "A", _eur(300.0)), ("cat_b", "B", _eur(-50.0))]
    for total in (1050.0, 250.01):
        with pytest.raises(ValueError, match="miss the figure"):
            budget_envelopes.build_envelope_close_traced(
                figure_id=budget_envelopes.ROLLOVER_OUT_FIGURE_ID,
                entries=entries,
                total=_eur(total),
                computed_at=_NOW,
                noun="rollover",
                base="EUR",
            )

    trace = budget_envelopes.build_envelope_close_traced(
        figure_id=budget_envelopes.ROLLOVER_OUT_FIGURE_ID,
        entries=entries,
        total=_eur(250.0),
        computed_at=_NOW,
        noun="rollover",
        base="EUR",
    )
    assert trace.reconciles()
