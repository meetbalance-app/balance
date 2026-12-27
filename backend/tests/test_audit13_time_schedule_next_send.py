"""Audit 13 (TIME-5): a schedule set up after its day of the month goes out at once, while the dialog
says next month.

`next_run` (the dialog's "Next", `GET /reports/subscriptions` -> `next_run_date`) promises that it
and `is_subscription_due` "never disagree about which day comes next". For a schedule whose day
this month has already passed and that has not sent yet -- every schedule created after its day --
`next_run` names next month's day, while `is_subscription_due` reads this month's passed day as due
(only LAST month's day is bounded by the three days' grace), so the next daily pass sends a report
of an older window the dialog never mentioned: August on 13 September for a monthly schedule on the
1st, the second quarter for a quarterly one.
"""
from __future__ import annotations

from datetime import date

from app.models.report_template import ReportSubscription
from app.services import report_subscriptions as subscription_service

_TODAY = date(2026, 9, 12)
_DATA_THROUGH = date(2026, 9, 11)  # the ledger is current: no late-data wait


def _schedule(day: int, strategy: str) -> ReportSubscription:
    return ReportSubscription(
        id="rpt_sub_a13", user_id=1, name="Monthly", recipient_email="a@b.com", report_format="pdf",
        template_id="tpl", period_strategy=strategy, locale="en", day_of_month=day, is_active=True,
    )


def _say_the_same(day: int, strategy: str) -> None:
    schedule = _schedule(day, strategy)
    shown = subscription_service.next_run(schedule, _TODAY)
    sends_today = subscription_service.is_subscription_due(schedule, _TODAY, _DATA_THROUGH)
    window_sent = subscription_service._period_window(strategy, subscription_service._last_due_date(schedule, _TODAY))

    assert not sends_today or shown[0] == _TODAY, (
        f"new {strategy} schedule on day {day}, set up on {_TODAY}: the dialog says the next send is "
        f"{shown[0]} carrying {shown[1]}..{shown[2]}, but the daily pass sends today, carrying "
        f"{window_sent[0]}..{window_sent[1]}"
    )


def test_a_new_monthly_schedule_past_its_day_sends_when_the_dialog_says() -> None:
    _say_the_same(1, "previous_month")


def test_a_new_quarterly_schedule_past_its_day_sends_when_the_dialog_says() -> None:
    _say_the_same(5, "previous_quarter")


def test_the_dialog_names_the_window_the_next_pass_sends() -> None:
    # Set up on the 12th for the 1st: the next pass sends August, and the dialog says so.
    assert subscription_service.next_run(_schedule(1, "previous_month"), _TODAY) == (
        _TODAY, date(2026, 8, 1), date(2026, 8, 31),
    )


def test_a_schedule_that_sent_its_window_waits_for_next_month() -> None:
    schedule = _schedule(1, "previous_month")
    schedule.last_sent_period = subscription_service.period_sent_key("previous_month", date(2026, 9, 1))
    assert not subscription_service.is_subscription_due(schedule, _TODAY, _DATA_THROUGH)
    assert subscription_service.next_run(schedule, _TODAY) == (
        date(2026, 10, 1), date(2026, 9, 1), date(2026, 9, 30),
    )


def test_last_months_day_inside_its_grace_is_today_and_after_it_next_month() -> None:
    # Switched back on on 2 October for the 31st: September's send is still in its three days.
    schedule = _schedule(31, "previous_month")
    assert subscription_service.next_run(schedule, date(2026, 10, 2)) == (
        date(2026, 10, 2), date(2026, 8, 1), date(2026, 8, 31),
    )
    # On the 5th those days are over: the pass sends nothing, and the dialog names the 31st.
    assert not subscription_service.is_subscription_due(schedule, date(2026, 10, 5))
    assert subscription_service.next_run(schedule, date(2026, 10, 5)) == (
        date(2026, 10, 31), date(2026, 9, 1), date(2026, 9, 30),
    )
