"""What the totals stamp is allowed to add up.

`question.totals` exists so a printed report can say what the rows it did NOT show were worth: the
row limit cuts upstream, so the page can only add up what it was handed. The stamp is therefore the
one figure on the document that no other figure can check, which makes the two things it must
refuse to sum worth their own file.

Both were found by reading, not by failing: the branch that added the stamp shipped with no backend
test at all, and the frontend tests it did ship could not see either defect because both are
produced on the server (#726, findings E and H).
"""

import math
from decimal import Decimal
from typing import Any

import pytest

from app.core.money import Money
from app.services.report_planner import _metric_totals, _metric_unsummed, _money_cell

#: Exact money (#1849): the totals are `Money` of the base, whichever it is.
_BASES = pytest.mark.parametrize("base", ["EUR", "USD"])


def _money(text: str, base: str) -> Money:
    return Money(Decimal(text), base)


def _row(base: str, *, money: dict[str, str | None], **plain: Any) -> dict[str, Any]:
    """A row as a dataset builds it: each amount through `_money_cell`, the rest as it is."""
    row: dict[str, Any] = dict(plain)
    for metric, text in money.items():
        _money_cell(row, metric, None if text is None else _money(text, base))
    return row


@_BASES
def test_sums_a_flow_metric_over_every_row(base: str) -> None:
    dataset = [
        _row(base, category="Rent", money={"expense": "-900.00"}),
        _row(base, category="Food", money={"expense": "-350.50"}),
    ]
    assert _metric_totals(dataset, ["expense"]) == {"expense": _money("-1250.50", base)}


@_BASES
def test_refuses_to_sum_a_stock_metric(base: str) -> None:
    """A balance is a reading at a moment. Summing the window's daily snapshots produces a number
    the size of the household's net worth times the number of days in the period, and the page
    subtracts the rows it drew from it — so a household worth EUR 180.000 was told its unshown rows
    came to tens of millions.

    The metric is ABSENT rather than zero: the client falls back to the bare count when the server
    stamped no total, and a zero would have been read as a measurement."""
    dataset = [
        _row(base, month="2026-01", money={"net_worth": "180000"}, snapshot_count=31),
        _row(base, month="2026-02", money={"net_worth": "181500"}, snapshot_count=28),
    ]
    totals = _metric_totals(dataset, ["net_worth", "snapshot_count"])
    assert "net_worth" not in totals
    # The countable metric beside it is unaffected — the refusal is per metric, not per dataset.
    assert totals == {"snapshot_count": 59}


@_BASES
def test_refuses_to_sum_a_stock_metric_under_every_one_of_its_names(base: str) -> None:
    names = ("assets", "liabilities", "net_worth", "value_eur", "balance")
    stock = _row(base, money={name: str(n) for n, name in enumerate(names, start=1)})
    assert _metric_totals([stock], sorted(names)) == {}


@_BASES
def test_skips_the_subtotal_rows_a_statement_writes_into_its_own_dataset(base: str) -> None:
    """The P&L and balance-sheet datasources emit their totals AS ROWS — "Total income", "Total
    expenses", "Net result". Adding every row up therefore counts the same money twice, once in its
    line and once in the line that already added it, and a magnitude statement adds income to
    expenses on top of that. Here: 3000 + 1000 + 1500 + 500 = 6000, not 14.000."""
    dataset = [
        _row(base, group="income", kind="line", label="Salary", money={"amount": "3000"}),
        _row(base, group="income", kind="line", label="Rent received", money={"amount": "1000"}),
        _row(base, group="income", kind="total", label="Total income", money={"amount": "4000"}),
        _row(base, group="expense", kind="line", label="Housing", money={"amount": "1500"}),
        _row(base, group="expense", kind="line", label="Food", money={"amount": "500"}),
        _row(base, group="expense", kind="total", label="Total expenses", money={"amount": "2000"}),
        _row(base, group="result", kind="total", label="Net result", money={"amount": "2000"}),
    ]
    assert _metric_totals(dataset, ["amount"]) == {"amount": _money("6000", base)}


@_BASES
def test_stamps_nothing_for_a_metric_it_could_not_measure(base: str) -> None:
    """A row whose amount is None is the "no exchange rate" line the statement datasources keep on
    purpose. Coercing it to zero would make the total look complete."""
    dataset = [
        _row(base, label="GBP holdings", money={"amount": None}),
        _row(base, label="Cash", money={"amount": None}),
    ]
    assert _metric_totals(dataset, ["amount"]) == {}


def test_a_bool_is_not_a_number() -> None:
    # `isinstance(True, int)` is True in Python, which is exactly how a flag becomes a euro.
    assert _metric_totals([{"amount": True}], ["amount"]) == {}


@_BASES
def test_a_population_with_a_hole_in_it_has_no_total(base: str) -> None:
    """A metric one row could not be measured for is not summed over the rows that could.

    A page reading "the other 3 — EUR 1.840,00" was making a statement about a population it had
    not measured: seven measurable rows out of ten were enough to publish their sum as the total
    of ten. The client half of this rule has always been right — `buildKpiValue` in
    `report-print-document.tsx` returns `null` the moment one row is `null`, under the comment
    "a sum with a hole is a hole". This is the server half of the same sentence.

    REFUSING IS AN ABSENT KEY, not a zero: a remainder line with nothing to print says nothing,
    and a zero would be the exact falsehood the refusal exists to avoid.
    """
    whole = [_row(base, money={"expense": "1200"}), _row(base, money={"expense": "640"})]
    holed = [*whole[:1], _row(base, money={"expense": None}), *whole[1:]]

    # THE INSTRUMENT. Without this the assertion below could pass on a function that never
    # totals anything at all.
    assert _metric_totals(whole, ["expense"]) == {"expense": _money("1840", base)}

    assert _metric_totals(holed, ["expense"]) == {}, (
        "a metric with an unmeasurable row was summed over the rows that happened to convert"
    )


@_BASES
def test_a_statement_line_nobody_could_value_withdraws_the_whole_total(base: str) -> None:
    """The same rule where it bites hardest: a statement keeps its unmeasurable line on the page.

    `_statement_row` deliberately emits `amount: None` for a line whose currency has no rate, so
    the reader sees the line and a dash rather than a silently shorter statement. That row is a
    hole in exactly this sense, and the totals stamp must not step over it.
    """
    statement = [
        _row(base, label="Salary", kind="line", money={"amount": "4000"}),
        _row(base, label="Rent", kind="line", money={"amount": None}),
        _row(base, label="Total income", kind="total", money={"amount": "4000"}),
    ]
    assert _metric_totals(statement, ["amount"]) == {}, (
        "the unmeasurable line was skipped and the statement claimed a total anyway"
    )


@_BASES
def test_counts_the_rows_a_total_refused_and_only_those(base: str) -> None:
    """Her F13's reason line, from the planner: the same rows the total skipped, over the whole
    dataset — a subtotal row is not a hole, a stock metric is not counted, and a metric every row
    could value is absent, like its total is present."""
    dataset = [
        _row(base, label="Cash", money={"amount": "100"}, count=1),
        _row(base, label="GBP holdings", money={"amount": None}, count=1),
        _row(base, label="Gold", money={"amount": None}, count=1),
        _row(base, label="Total", kind="total", money={"amount": None}, count=None),
    ]
    assert _metric_unsummed(dataset, ["amount", "count"]) == {"amount": 2}
    assert _metric_totals(dataset, ["amount", "count"]) == {"count": 3}
    assert _metric_unsummed([{"net_worth": None}], ["net_worth"]) == {}


@_BASES
@pytest.mark.parametrize(
    ("column", "refused"),
    [
        # A NaN and an infinity are holes to the total, one row each (#1954).
        (["nan", "12.5"], 1),
        (["inf", "-inf", "3.25"], 2),
        # A column mixing kinds has no total either: the rows outside its largest kind are the
        # fewest it would have to leave out to add up.
        (["money:900", "money:350", "4"], 1),
        (["7", "2.5", "1.5"], 1),
        (["money:10", "3"], 1),
    ],
)
def test_the_reason_line_refuses_what_the_total_refuses(
    base: str, column: list[str], refused: int
) -> None:
    """`_metric_totals` leaves a non-finite or a mixed column out, and `_metric_unsummed` counted it
    as summable, so the print document fell back to adding the rows it drew and printed that as the
    whole (#1954). Whatever the total refuses, the reason line now counts at least one row for."""
    dataset: list[dict[str, Any]] = []
    for cell in column:
        if cell.startswith("money:"):
            dataset.append(_row(base, money={"amount": cell.removeprefix("money:")}))
        else:
            number = float(cell)
            whole = math.isfinite(number) and number.is_integer() and "." not in cell
            dataset.append({"amount": int(number) if whole else number})

    assert "amount" not in _metric_totals(dataset, ["amount"])
    assert _metric_unsummed(dataset, ["amount"]) == {"amount": refused}


@_BASES
def test_a_column_the_total_adds_has_no_reason_line(base: str) -> None:
    """The other half of the same gate: a column of one kind adds up and counts nothing refused."""
    for dataset in (
        [_row(base, money={"amount": "900"}), _row(base, money={"amount": "-350.25"})],
        [{"amount": 3}, {"amount": 4}],
        [{"amount": 0.25}, {"amount": 1.5}],
    ):
        assert "amount" in _metric_totals(dataset, ["amount"])
        assert _metric_unsummed(dataset, ["amount"]) == {}
