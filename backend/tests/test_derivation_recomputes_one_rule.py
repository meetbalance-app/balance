"""`DerivationTrace.recomputes` rounds by the one rule, a half away from zero (#1849, ADR-0045).

The self-check re-applies a derivation and rounds the result to the precision it was shipped at.
It rounded with `round()`, which takes the binary value of a float to the nearest, ties to even;
the figures it checks are rounded by the money core's rule since #1849 (the daily allowance is
`money.divide`, a half away from zero). Safe to spend of 5.35 over two days is 2.675 a day, shipped
as 2.68, and `round(2.675, 2)` is 2.67: the check refused a correct figure. It now rounds the
decimal the float reads back as, a half away from zero, at any precision (a runway in tenths of a
month, a score in whole points).
"""
from __future__ import annotations

from datetime import datetime

import pytest

from app.schemas.figure_trace import OP_RATIO, DerivationInput, DerivationTrace
from app.services import exact_figures
from app.services.safe_to_spend import build_per_day_traced

_NOW = datetime(2026, 10, 1, 12, 0)


def _ratio(numerator: float, denominator: float, result: float, precision: int) -> DerivationTrace:
    return DerivationTrace(
        figure_id="test.ratio", result=result, unit="ratio", operation=OP_RATIO, formula="a ÷ b",
        computed_at=_NOW, spec_version="test.v1", result_precision=precision,
        inputs=[
            DerivationInput(name="a", label="a", value=numerator, unit="EUR", role="numerator"),
            DerivationInput(name="b", label="b", value=denominator, unit="EUR", role="denominator"),
        ],
    )


def test_a_daily_allowance_on_half_a_cent_recomputes() -> None:
    trace = build_per_day_traced(
        base="EUR", safe=exact_figures.read(5.35, "EUR"), remaining_days=2,
        per_day=exact_figures.read(2.68, "EUR"), computed_at=_NOW,
    )
    assert trace.recomputes()


def test_the_neighbour_the_old_rule_gave_does_not() -> None:
    trace = build_per_day_traced(
        base="EUR", safe=exact_figures.read(5.35, "EUR"), remaining_days=2,
        per_day=exact_figures.read(2.67, "EUR"), computed_at=_NOW,
    )
    assert not trace.recomputes()


@pytest.mark.parametrize(
    ("numerator", "denominator", "result", "precision"),
    [
        (0.125, 1.0, 0.13, 2),  # an exact half goes away from zero, not to the even cent
        (-2.675, 1.0, -2.68, 2),  # away from zero below it too
        (0.25, 1.0, 0.3, 1),  # a runway in tenths
        (2.5, 1.0, 3.0, 0),  # a score in whole points
        (1.0, 3.0, 0.33, 2),  # no tie: the nearest
    ],
)
def test_every_precision_rounds_a_half_away_from_zero(
    numerator: float, denominator: float, result: float, precision: int
) -> None:
    assert _ratio(numerator, denominator, result, precision).recomputes()
