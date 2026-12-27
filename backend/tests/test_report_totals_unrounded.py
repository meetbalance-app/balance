"""A total is the sum of the UNROUNDED values, rounded once — her G2, and what it cost.

THE MEASUREMENT THAT PRODUCED THIS. 3 September 2026, on a ledger planted for her own case: one
report, one period, one datasource, two blocks on the same sheet. The table per category stamped
EUR 1.237.173,55 and the bar per month stamped EUR 1.237.173,56. With eight categories, eight
roundings fall together; with one month, none do. Every dataset builder rounds each row as it
writes it, and `_metric_totals` was adding up THOSE rows.

WHY IT IS TWO RULES AND NOT ONE. The owner, approving the change: *"Haar G2 en G3 horen bij elkaar
en dat is de reden dat het kan: G2 zegt reken het goed uit, G3 zegt het hardop als de zichtbare
delen niet optellen tot het zichtbare totaal. Zonder G2 kan G3 nooit vuren."* A footnote comparing
the drawn parts against a total made the same way the parts were can never find a difference; that
is measured here as well, because it is the reason the footnote existed for six days without ever
appearing.
"""

from __future__ import annotations

import inspect
from decimal import Decimal
from typing import Any

import pytest

from app.core.money import Money, Unrounded
from app.services import report_planner
from app.services.report_planner import _forget_unrounded, _metric_totals, _money_cell

#: Exact money (#1849) on both bases: the rule is the base's grid, whichever it is.
_BASES = pytest.mark.parametrize("base", ["EUR", "USD"])


def _row(base: str, **metrics: str) -> dict[str, Any]:
    row: dict[str, Any] = {}
    for metric, text in metrics.items():
        _money_cell(row, metric, Unrounded(Decimal(text), base))
    return row


def _money(text: str, base: str) -> Money:
    return Money(Decimal(text), base)


_THIRDS = ("333.33333333", "333.33333333", "333.33333334")


@_BASES
def test_a_total_is_the_sum_of_the_unrounded_parts_rounded_once(base: str) -> None:
    # Her own example: three thirds of a thousand. The parts print as 333,33 and add up to 999,99.
    rows = [_row(base, amount=third) for third in _THIRDS]
    assert [row["amount"] for row in rows] == [333.33, 333.33, 333.33]
    assert _metric_totals(rows, ["amount"]) == {"amount": _money("1000.00", base)}


@_BASES
def test_and_that_is_a_different_answer_from_adding_the_printed_parts(base: str) -> None:
    """THE INVERSION. Without this the test above would pass on a build that still added the
    rounded rows, in every case where the two happen to agree."""
    rows = [_row(base, amount=third) for third in _THIRDS]
    printed = sum(Decimal(repr(row["amount"])) for row in rows)
    assert printed == Decimal("999.99")
    assert _metric_totals(rows, ["amount"])["amount"] != _money(str(printed), base)


@_BASES
def test_the_two_blocks_that_disagreed_by_a_cent_now_agree(base: str) -> None:
    """The measurement that started this, in miniature: the same money grouped two ways."""
    parts = ("1234567.89", "1260", *_THIRDS, "250", "50", "45.67")
    by_category = [_row(base, expense=v) for v in parts]
    by_month = [_row(base, expense=str(sum(Decimal(v) for v in parts)))]
    assert _metric_totals(by_category, ["expense"]) == _metric_totals(by_month, ["expense"])


@_BASES
def test_a_total_is_an_amount_on_the_grid(base: str) -> None:
    rows = [_row(base, amount="0.1"), _row(base, amount="0.2")]
    assert _metric_totals(rows, ["amount"]) == {"amount": _money("0.30", base)}


def test_a_plain_number_adds_as_itself_and_never_into_money() -> None:
    """A ratio or a formula's value has no shadow and is no amount: it adds as the number it is,
    exactly. Mixed into a metric that holds money it is a population of unlike things, no total."""
    rows: list[dict[str, Any]] = [{"share": 10.1}, {"share": 5.2}]
    assert _metric_totals(rows, ["share"]) == {"share": 15.3}
    assert _metric_totals([_row("EUR", amount="1"), {"amount": 2.0}], ["amount"]) == {}


@_BASES
def test_a_hole_still_refuses_the_whole_total(base: str) -> None:
    """Unchanged, and asserted because the shadow gave this rule a second way to go wrong: a row
    the planner could not measure must void the total rather than count as zero."""
    rows: list[dict[str, Any]] = [_row(base, amount="10"), {"amount": None}]
    assert _metric_totals(rows, ["amount"]) == {}


@_BASES
def test_a_statement_total_row_is_still_not_added_twice(base: str) -> None:
    rows = [_row(base, amount="100"), _row(base, amount="50")]
    total_line = _row(base, amount="150")
    total_line["kind"] = "total"
    assert _metric_totals([*rows, total_line], ["amount"]) == {"amount": _money("150.00", base)}


@_BASES
def test_the_shadow_never_leaves_the_module(base: str) -> None:
    """It is a working value, not a field. A payload carrying it would put an undocumented key in
    every stored run and every export, and `_forget_unrounded` is what stops that."""
    rows = [_row(base, amount="333.33333333"), _row(base, amount="1")]
    assert any("__unrounded" in row for row in rows), "the shadow has to exist to be stripped"
    _forget_unrounded(rows)
    for row in rows:
        assert list(row.keys()) == ["amount"]


def test_no_builder_rounds_a_metric_into_a_row_on_its_own_any_more() -> None:
    """THE ONE THAT CATCHES A SEVENTH BUILDER.

    Six places wrote `row[metric] = round(float(value), 2)` and `_metric_totals` then added those.
    They go through `_money_cell` now. A new builder written the old way would produce a dataset
    whose rows look right and whose total is silently the sum of the rounded parts again — the exact
    defect this file is about, back, with every assertion above still green.

    Read off the source, because there is no other place the absence of a line can be measured.
    """
    source = inspect.getsource(report_planner)
    body = "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("#")
    )
    #: None since #1849: the cell takes `Money`, and the total is `Money` rounded once.
    allowed: set[str] = set()
    strays = [
        line.strip()
        for line in body.splitlines()
        if "] = round(" in line and "_INTEGER" not in line and line.strip() not in allowed
    ]
    assert strays == [], f"a builder rounds a metric into a row directly: {strays}"
