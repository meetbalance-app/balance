"""Neither demo household carries a date that runs out (#2003).

The Dutch household's two envelope targets were fixed days, 1 December 2026 and 15 January 2027,
and both households' gym contract ended on 31 December 2026. Once those days passed a target stood
in the past, and the notice warning the landing sells ("warns you before a notice deadline slips
by") could show only from 17 October to 1 December 2026, never after. Each household is built with
the clock on days years apart; every date it carries stays ahead of that day, and the gym's cancel-by
day falls inside the window in which `alerts` warns about it.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import cache

import pytest
import time_machine
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.category import Category
from app.models.subscription_profile import SubscriptionProfile
from app.services import alerts, demo_data
from tests.schema_template import create_schema

_DAYS = ("2026-10-04", "2027-01-31", "2028-02-29", "2031-07-15")


@cache
def _dates(household: str, day: str) -> tuple[list[tuple[str, date]], list[tuple[date, int]]]:
    """`(category id, target date)` and `(contract end, notice days)` of `household` built on `day`."""
    engine = create_engine("sqlite://")
    with time_machine.travel(f"{day} 12:00:00", tick=False), Session(engine) as session:
        create_schema(engine)
        demo_data.build_household(session, household)
        session.commit()
        targets = [
            (cid, due)
            for cid, due in session.execute(select(Category.id, Category.target_date)).tuples()
            if due is not None
        ]
        contracts = [
            (end, notice)
            for end, notice in session.execute(
                select(SubscriptionProfile.contract_end_date, SubscriptionProfile.notice_period_days)
            ).tuples()
            if end is not None
        ]
    engine.dispose()
    return targets, contracts


@pytest.mark.parametrize("household", demo_data.DEMO_HOUSEHOLDS)
@pytest.mark.parametrize("day", _DAYS)
def test_every_target_date_lies_ahead(household: str, day: str) -> None:
    targets, _contracts = _dates(household, day)
    assert targets, "no target carries a date, so nothing was measured"
    today = date.fromisoformat(day)
    behind = [(cid, due) for cid, due in targets if due <= today]
    assert behind == [], f"target(s) dated on or before {today}: {behind}"


@pytest.mark.parametrize("household", demo_data.DEMO_HOUSEHOLDS)
@pytest.mark.parametrize("day", _DAYS)
def test_a_contract_end_is_warned_about_on_the_day_it_is_built(household: str, day: str) -> None:
    _targets, contracts = _dates(household, day)
    assert contracts, "no subscription has a contract end, so the notice warning has nothing to show"
    today = date.fromisoformat(day)
    for end, notice in contracts:
        days_until = (end - timedelta(days=notice) - today).days
        assert 0 <= days_until <= alerts.NOTICE_WINDOW_DAYS, (
            f"a contract ending {end} with {notice} days' notice is cancelled by a day "
            f"{days_until} days from {today}, outside the warning's window"
        )
