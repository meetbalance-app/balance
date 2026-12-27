"""A level carries its own window; a flow never does.

HER RULING (`besluiten/ANTWOORD-blok-eigen-periode.md`): "vermogen is per definitie een verloop over
meerdere periodes, en een maandrapport dat het vermogen van een maand toont zegt niets."

THE DEFECT THIS PINS is the mirror of the one she named. She saw eight quarters printed under a head
promising one month; here the planner windows every series to the report period, so the same block
in an August report returns ONE POINT — a net-worth "trend" that is a single dot. Hers is visibly
wrong and ours is not, which makes ours the worse of the two.

Every assertion below fails on the planner as it stood: `_stock_window` did not exist, and each of
the four narrowing conditions is a case where widening would itself be the defect.
"""

from datetime import date

from app.services.report_planner import _stock_window

AUGUST = (date(2026, 8, 1), date(2026, 8, 29))


def _window(key: str, dimensions: list[str], metrics: list[str], period=AUGUST):
    return _stock_window(
        datasource_key=key,
        dimensions=dimensions,
        metrics=metrics,
        from_date=period[0],
        to_date=period[1],
    )


def test_a_month_of_net_worth_reads_two_years() -> None:
    """Her example report, and her two years — twenty-four months ending with the report's last."""
    assert _window("net_worth_history", ["month"], ["net_worth"]) == (
        date(2024, 9, 1),
        date(2026, 8, 29),
    )


def test_the_invested_value_series_is_the_same_kind_of_figure() -> None:
    assert _window("investment_value_history", ["month"], ["value_eur"]) == (
        date(2024, 9, 1),
        date(2026, 8, 29),
    )


def test_a_flow_keeps_the_report_window() -> None:
    """A month of income is a complete answer to a month's question. Widening one would print
    two years of spending under a head that promises August."""
    assert _window("income_vs_expense_trend", ["month"], ["income", "expense"]) == AUGUST
    assert _window("top_merchants", ["merchant"], ["amount"]) == AUGUST


def test_an_allocation_without_a_time_axis_keeps_the_report_window() -> None:
    """`investment_value_history` grouped by kind is each holding's value on the window's last day
    (#1610), so widening it would change no figure and stamp two years over a donut that one day
    decides. A level is only a course when something plots it over time.
    """
    assert _window("investment_value_history", ["investment_kind"], ["value_eur"]) == AUGUST


def test_a_count_beside_the_level_is_not_a_level() -> None:
    """`snapshot_count` is a flow: how many readings there were is a thing that accumulates."""
    assert _window("net_worth_history", ["month"], ["snapshot_count"]) == AUGUST


def test_an_unstated_metric_is_a_stock_question() -> None:
    """An empty list means the datasource's own defaults, and for both of these that is the level."""
    assert _window("net_worth_history", [], []) == (date(2024, 9, 1), date(2026, 8, 29))


def test_a_window_that_already_spans_is_left_alone() -> None:
    """Two points is a course. A quarterly report's net-worth line already answers its own head."""
    quarter = (date(2026, 7, 1), date(2026, 9, 30))
    assert _window("net_worth_history", ["month"], ["net_worth"], quarter) == quarter


def test_widening_never_takes_ground_away() -> None:
    """A report whose own window starts before the widened one keeps its own start. Measured on a
    single-year report grouped by year, where the report is longer and the bucket count is one."""
    long_report = (date(2019, 1, 1), date(2026, 8, 29))
    assert _window("net_worth_history", ["year"], ["net_worth"], long_report) == long_report


def test_a_single_day_report_widens_on_the_date_axis_too() -> None:
    one_day = (date(2026, 8, 14), date(2026, 8, 14))
    assert _window("net_worth_history", ["date"], ["net_worth"], one_day) == (
        date(2024, 9, 1),
        date(2026, 8, 14),
    )


def test_a_year_boundary_counts_months_and_not_calendar_years() -> None:
    """December into January is two months, so it is a course — a bucket count that compared years
    would have called it one and widened a report that did not need it."""
    turn_of_year = (date(2025, 12, 1), date(2026, 1, 31))
    assert _window("net_worth_history", ["month"], ["net_worth"], turn_of_year) == turn_of_year
