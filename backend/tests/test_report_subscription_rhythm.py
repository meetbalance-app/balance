"""Recurring delivery — her `BOUWERSCHERM.md` §24, the parts that decide WHEN and WHAT.

Three rules from that section, each with the sentence it comes from:

1. **"De periode loopt mee en is geen keuze"** — monthly sends the previous full month, quarterly
   the previous quarter, yearly the previous year. Any other filling produces a delivery that says
   the same thing twice.
2. **"Balance wacht tot drie dagen en verstuurt daarna hoe dan ook"** — a delivery whose figures
   have not all landed waits, but never silently disappears. "Een late zending is te herkennen,
   een overgeslagen zending niet."
3. The subject is **`titel · periode`** and the last line of the mail is the way off the list.

WHY THE WINDOW IS ALSO THE SENT-KEY. `last_sent_period` held the calendar month a mail went out
in, which is the same string for every rhythm — so a quarterly schedule looked unsent again in the
second month of its quarter. The test for that is `sends_one_quarter_once` below, and it fails on
the old key.
"""

from __future__ import annotations

from datetime import date

from app.models.report_template import ReportSubscription
from app.services.report_subscriptions import (
    LATE_DATA_GRACE_DAYS,
    PERIOD_STRATEGIES,
    _period_window,
    is_subscription_due,
    period_sent_key,
)


def _schedule(**over: object) -> ReportSubscription:
    """A schedule with her defaults, so a test names only what it is about."""
    values: dict[str, object] = {
        "id": "rpt_sub_test",
        "user_id": 1,
        "name": "Household cashflow",
        "recipient_email": "reader@example.test",
        "report_format": "pdf",
        "template_id": "tpl_1",
        "period_strategy": "previous_month",
        "locale": "nl",
        "day_of_month": 1,
        "is_active": True,
        "last_sent_at": None,
        "last_sent_period": None,
        "last_error": None,
    }
    values.update(over)
    return ReportSubscription(**values)


class TestTheWindowFollowsTheRhythm:
    def test_monthly_sends_the_previous_full_month(self) -> None:
        assert _period_window("previous_month", date(2026, 8, 1)) == (
            date(2026, 7, 1),
            date(2026, 7, 31),
        )

    def test_quarterly_sends_the_previous_quarter(self) -> None:
        # Run inside Q3 → the window is Q2.
        assert _period_window("previous_quarter", date(2026, 8, 5)) == (
            date(2026, 4, 1),
            date(2026, 6, 30),
        )

    def test_quarterly_in_january_reaches_back_over_the_year(self) -> None:
        """The one boundary a quarter has that a month does not."""
        assert _period_window("previous_quarter", date(2026, 1, 5)) == (
            date(2025, 10, 1),
            date(2025, 12, 31),
        )

    def test_yearly_sends_the_previous_year(self) -> None:
        assert _period_window("previous_year", date(2026, 1, 1)) == (
            date(2025, 1, 1),
            date(2025, 12, 31),
        )

    def test_every_offered_rhythm_produces_a_closed_window_in_the_past(self) -> None:
        """Her rule stated as a property rather than as three examples.

        "Elke andere invulling levert een zending op die twee keer hetzelfde zegt" — a window that
        reaches today overlaps the next one. So for each rhythm the window must END BEFORE the run
        date, and start no later than it ends."""
        run = date(2026, 8, 5)
        for strategy in PERIOD_STRATEGIES:
            start, end = _period_window(strategy, run)
            assert start <= end, strategy
            assert end < run, strategy


class TestTheSentKeyIsTheWindow:
    def test_the_key_names_both_ends(self) -> None:
        assert period_sent_key("previous_month", date(2026, 8, 1)) == "2026-07-01..2026-07-31"

    def test_sends_one_quarter_once(self) -> None:
        """THE DEFECT THIS CLOSES. A quarterly schedule stamped with the calendar month looked
        unsent again in the second and third month of the same quarter — one quarter, three mails,
        each of them correct on its own and identical to the others."""
        july = date(2026, 7, 1)
        schedule = _schedule(
            period_strategy="previous_quarter",
            last_sent_period=period_sent_key("previous_quarter", july),
        )
        # The quarter was delivered in July. August and September are the SAME quarter.
        assert is_subscription_due(schedule, july) is False
        assert is_subscription_due(schedule, date(2026, 8, 1)) is False
        assert is_subscription_due(schedule, date(2026, 9, 1)) is False
        # October opens a new quarter, so it is due again.
        assert is_subscription_due(schedule, date(2026, 10, 1)) is True


class TestTheThreeDayGrace:
    def test_sends_on_the_day_when_the_figures_are_in(self) -> None:
        schedule = _schedule(day_of_month=1)
        assert is_subscription_due(schedule, date(2026, 8, 1), data_through=date(2026, 7, 31))

    def test_waits_while_the_figures_are_still_missing(self) -> None:
        schedule = _schedule(day_of_month=1)
        # The window ends 31 July and the data only reaches 29 July.
        assert not is_subscription_due(schedule, date(2026, 8, 1), data_through=date(2026, 7, 29))
        assert not is_subscription_due(schedule, date(2026, 8, 3), data_through=date(2026, 7, 29))

    def test_sends_anyway_after_three_days(self) -> None:
        """Her rule's second half, and the half that matters: a late delivery is recognisable, a
        skipped one is not."""
        schedule = _schedule(day_of_month=1)
        late = date(2026, 8, 1 + LATE_DATA_GRACE_DAYS)
        assert is_subscription_due(schedule, late, data_through=date(2026, 7, 29))

    def test_the_grace_counts_from_the_chosen_day_not_from_the_period(self) -> None:
        """A schedule set to the 5th has already given the data four days of its own."""
        schedule = _schedule(day_of_month=5)
        assert not is_subscription_due(schedule, date(2026, 8, 5), data_through=date(2026, 7, 29))
        assert not is_subscription_due(schedule, date(2026, 8, 7), data_through=date(2026, 7, 29))
        assert is_subscription_due(schedule, date(2026, 8, 8), data_through=date(2026, 7, 29))

    def test_an_unknown_data_edge_never_holds_a_delivery_back(self) -> None:
        """A rule that cannot tell must not block. `None` means the caller does not know."""
        schedule = _schedule(day_of_month=1)
        assert is_subscription_due(schedule, date(2026, 8, 1), data_through=None)

    def test_a_stopped_schedule_sends_nothing_however_late_it_is(self) -> None:
        schedule = _schedule(is_active=False)
        assert not is_subscription_due(schedule, date(2026, 8, 28), data_through=date(2026, 7, 31))

    def test_the_last_day_waits_its_three_days_into_the_next_month(self) -> None:
        """#1629. The three days were a sum of day numbers, and a schedule due on the 31st asked
        for day 34 -- no month has one, so it waited out its month and was never sent. They are
        calendar days now, and they run past the month's end."""
        schedule = _schedule(day_of_month=31)
        late = date(2026, 9, 20)  # the window is September; the ledger stops on the 20th
        for held in (date(2026, 10, 31), date(2026, 11, 1), date(2026, 11, 2)):
            assert not is_subscription_due(schedule, held, data_through=late), held
        assert is_subscription_due(schedule, date(2026, 11, 3), data_through=late)

    def test_figures_that_land_inside_the_carried_days_send_that_morning(self) -> None:
        """August went out on 30 September; September's figures land on 1 November, inside the
        three days of 31 October, and September goes that morning."""
        schedule = _schedule(day_of_month=31, last_sent_period="2026-08-01..2026-08-31")
        assert is_subscription_due(schedule, date(2026, 11, 1), data_through=date(2026, 9, 30))

    def test_the_last_day_of_february_carries_its_days_into_march(self) -> None:
        schedule = _schedule(day_of_month=31)
        late = date(2026, 1, 20)
        assert not is_subscription_due(schedule, date(2026, 3, 2), data_through=late)
        assert is_subscription_due(schedule, date(2026, 3, 3), data_through=late)

    def test_after_the_carried_days_last_months_day_is_over(self) -> None:
        """From the 4th the schedule waits for its own day again, as it always did: a send the
        three days held has gone out by then."""
        schedule = _schedule(day_of_month=31)
        assert not is_subscription_due(schedule, date(2026, 11, 4), data_through=date(2026, 9, 20))
        assert not is_subscription_due(schedule, date(2026, 11, 4), data_through=None)

    def test_the_carried_days_never_reach_behind_what_already_went_out(self) -> None:
        """Moved from the 1st to the last day on 2 November, after the 1st had sent October, the
        schedule last fell due on 31 October -- whose window is September, sent a month before.
        Looking back to last month's day must not send it twice (#1629)."""
        moved = _schedule(day_of_month=31, last_sent_period="2026-10-01..2026-10-31")
        assert not is_subscription_due(moved, date(2026, 11, 2), data_through=date(2026, 11, 1))
        quarterly = _schedule(
            day_of_month=31,
            period_strategy="previous_quarter",
            last_sent_period="2025-10-01..2025-12-31",
        )
        assert not is_subscription_due(quarterly, date(2026, 1, 2), data_through=date(2026, 1, 1))


class TestTheMailNamesItsWindowAndItsWayOut:
    def test_the_subject_is_title_then_period(self) -> None:
        from app.services.report_mailer import _build_email_subject

        assert _build_email_subject("Household cashflow", "1–31 juli 2026") == (
            "Household cashflow · 1–31 juli 2026"
        )

    def test_a_subject_without_a_window_is_just_the_title(self) -> None:
        from app.services.report_mailer import _build_email_subject

        assert _build_email_subject("Household cashflow") == "Household cashflow"

    def test_the_text_body_carries_the_way_off_the_list(self) -> None:
        from app.services.report_mailer import _build_email_text

        body = _build_email_text(
            report_name="Household cashflow",
            generated_at=__import__("datetime").datetime(2026, 8, 1, 7, 0),
            custom_message=None,
            attachment_label="A PDF copy of your report",
            unsubscribe_note="Reply to this message to stop this delivery.",
        )
        assert "stop this delivery" in body

    def test_a_one_off_share_carries_no_unsubscribe_line(self) -> None:
        """There is no list to leave. The line is not decoration; it is a promise about a list."""
        from app.services.report_mailer import _build_email_text

        body = _build_email_text(
            report_name="Household cashflow",
            generated_at=__import__("datetime").datetime(2026, 8, 1, 7, 0),
            custom_message=None,
            attachment_label="A PDF copy of your report",
        )
        assert "stop this delivery" not in body
