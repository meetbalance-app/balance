"""A refused total's reason line counts its holes, not the exact figures beside them (#1849).

`_metric_totals` and `_metric_unsummed` walk the same rows: the first adds what it can and refuses
a metric at its first hole, the second counts the holes so the KPI can say why the total is
missing. Exact money taught the first to add a `Money` or `Unrounded` shadow (a recurring bucket
keeps one) and not the second, which counted each of them as a row it could not sum: one month
the detector could not convert read as every month refused.
"""

from decimal import Decimal
from typing import Any

from app.core.money import Money, Unrounded
from app.services.report_planner import (
    _UNROUNDED,
    _metric_totals,
    _metric_unsummed,
    _money_cell,
    _recurring_bucket_add,
    _recurring_cells,
)


def test_a_recurring_month_nobody_could_convert_is_the_only_hole() -> None:
    months: list[dict[str, Any]] = [{"month": f"2026-0{n}"} for n in (1, 2, 3)]
    _recurring_bucket_add(months[0], "amount", 49.99, base="EUR")
    _recurring_bucket_add(months[0], "amount", 12.5, base="EUR")
    _recurring_bucket_add(months[1], "amount", 49.99, base="EUR")
    # A group with no amount in the base leaves its month unmeasurable.
    _recurring_bucket_add(months[2], "amount", None, base="EUR")
    _recurring_cells(months, ["amount"])

    # THE INSTRUMENT, green before the fix: the two measured months keep an exact shadow and add
    # up, and the third is the hole that refuses the whole total.
    measured = months[:2]
    assert all(isinstance(month[_UNROUNDED]["amount"], Unrounded) for month in measured)
    assert _metric_totals(measured, ["amount"]) == {"amount": Money(Decimal("112.48"), "EUR")}
    assert _metric_totals(months, ["amount"]) == {}

    assert _metric_unsummed(months, ["amount"]) == {"amount": 1}, (
        "every exact month was counted as a row the total could not sum"
    )
    assert _metric_unsummed(measured, ["amount"]) == {}


def test_a_converted_cell_is_not_a_hole() -> None:
    rows: list[dict[str, Any]] = [{"label": "Rent"}, {"label": "Gold"}]
    _money_cell(rows[0], "amount", Money(Decimal("900.00"), "EUR"))
    _money_cell(rows[1], "amount", Unrounded(Decimal("12.345"), "EUR"))

    assert _metric_totals(rows, ["amount"]) == {"amount": Money(Decimal("912.35"), "EUR")}
    assert _metric_unsummed(rows, ["amount"]) == {}
