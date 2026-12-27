"""The money of a detected recurring group a test hands to a reader, written as the amounts the test
states (#1849): the detector keeps a group's money in its `figures` alone."""
from __future__ import annotations

from app.core.money import Money
from app.services.exact_figures import read
from app.services.recurring_expenses import ExpenseFigures


def figures(
    average: float | None,
    last: float | None = None,
    *,
    monthly: float | None = None,
    annual: float | None = None,
    year_ago: float | None = None,
    base: str = "EUR",
) -> ExpenseFigures | None:
    """Each amount read once onto the base's grid, as the detector rounds its figures; the last,
    the monthly and the annual default to the average, a month and twelve of it. None where the
    average is None: a group no rate converts carries no figures."""
    if average is None:
        return None

    def money(value: float) -> Money:
        figure = read(abs(value), base)
        assert figure is not None
        return figure

    month = average if monthly is None else monthly
    return ExpenseFigures(
        average=money(average),
        last=money(average if last is None else last),
        monthly_equivalent=money(month),
        annual_cost=money(month * 12 if annual is None else annual),
        monthly_equivalent_year_ago=None if year_ago is None else money(year_ago),
    )
