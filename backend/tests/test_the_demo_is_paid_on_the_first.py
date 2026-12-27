"""Both demo households are paid on the first of the month (#2198).

The salary fell on the 24th, so until then the running month showed no income at all: a visitor
who opened the demo early in the month saw $0 (or €0) coming in. A salary on the first is common
in both countries, and the running month carries it on every day of the month. Each household is
built with the clock on the first, the second, the twenty-third and the last day of a month.
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.constants import CAT_SALARY
from app.models.transaction import Transaction
from app.services import demo_data
from tests.schema_template import create_schema

_DAYS = ("2026-10-01", "2026-10-02", "2026-10-23", "2026-10-31")


def _salaries(household: str, day: str) -> list[date]:
    """The booking dates of `household`'s salary rows, built with the clock at noon on `day`."""
    engine = create_engine("sqlite://")
    with time_machine.travel(f"{day} 12:00:00", tick=False), Session(engine) as session:
        create_schema(engine)
        demo_data.build_household(session, household)
        session.commit()
        return list(
            session.execute(
                select(Transaction.booking_date).where(Transaction.category_id == CAT_SALARY)
            ).scalars()
        )


@pytest.mark.parametrize("household", demo_data.DEMO_HOUSEHOLDS)
@pytest.mark.parametrize("day", _DAYS)
def test_the_running_month_has_its_salary(household: str, day: str) -> None:
    today = date.fromisoformat(day)
    this_month = [d for d in _salaries(household, day) if (d.year, d.month) == (today.year, today.month)]
    assert this_month == [today.replace(day=1)]


@pytest.mark.parametrize("household", demo_data.DEMO_HOUSEHOLDS)
def test_every_salary_falls_on_the_first(household: str) -> None:
    assert {d.day for d in _salaries(household, _DAYS[-1])} == {1}
