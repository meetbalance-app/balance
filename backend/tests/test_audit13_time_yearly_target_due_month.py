"""Audit 13 (TIME-7): a `yearly` target is "due this month" only in the year its date was typed.

A `yearly` target's date is a DAY OF THE YEAR, not a deadline: `months_to_target(recurring=True)`
rolls a stored date forward whole years ("a date that has gone by rolls forward whole years until
it is ahead again"; `test_target_needed.py` feeds it a date in 2019). Auto-assign's pill names the
first envelope "with something DUE THIS MONTH that is still empty after the run"
(`_first_dated_envelope_left_empty`, `unfunded_dated_category_*` on the plan), and for `byDate` and
`yearly` it asks `first <= target_date < last` on the stored date, year included. So a yearly
premium on 15 December, set up in 2025, is due in December 2025 and never again: in December 2026
the empty envelope is not named, though its day falls on the 15th of that month.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.money import Money
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.services import budget_envelopes


def _row(target_date: date) -> budget_envelopes.EnvelopeRow:
    category = Category(
        id="cat_a13_insurance", name="Car insurance", target_type="yearly",
        target_amount=600.0, target_date=target_date, target_due_day=None,
    )
    return budget_envelopes.EnvelopeRow(envelope=BudgetEnvelope(id="env_a13", category_id=category.id), category=category)


def _named(target_date: date, month_key: str):
    zero = Money(Decimal(0), "EUR")
    return budget_envelopes._first_dated_envelope_left_empty(
        [_row(target_date)],
        available={"cat_a13_insurance": zero},
        granted={},
        planned={},
        month_key=month_key,
        base="EUR",
    )


def test_a_yearly_target_is_due_in_its_month_the_year_it_was_set() -> None:
    # Control: the year the date was typed, December names the empty envelope.
    assert _named(date(2025, 12, 15), "2025-12") is not None


def test_a_yearly_target_is_due_in_its_month_every_year() -> None:
    named = _named(date(2025, 12, 15), "2026-12")
    assert named is not None, (
        "a yearly target on 15 December (set up in 2025) is empty in December 2026, its day falls "
        "this month, but auto-assign's 'due this month and still empty' pill names nothing: the "
        "stored date is compared with its year"
    )


def test_a_yearly_target_is_not_due_in_other_months_or_before_its_first_year() -> None:
    assert _named(date(2025, 12, 15), "2026-11") is None
    # A yearly date typed for a year still ahead first falls due in that year.
    assert _named(date(2027, 12, 15), "2026-12") is None
    assert _named(date(2027, 12, 15), "2028-12") is not None


def test_a_by_date_target_is_due_only_in_the_month_of_its_date() -> None:
    row = _row(date(2025, 12, 15))
    row.category.target_type = "byDate"
    zero = Money(Decimal(0), "EUR")

    def named(month_key: str) -> object:
        return budget_envelopes._first_dated_envelope_left_empty(
            [row], available={"cat_a13_insurance": zero}, granted={}, planned={},
            month_key=month_key, base="EUR",
        )

    assert named("2025-12") is not None
    assert named("2026-12") is None
