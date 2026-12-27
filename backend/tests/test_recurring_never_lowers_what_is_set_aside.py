"""Safe to spend must never come out too high because a payee's days were misread (#2656).

Telling one counterparty's debits apart by their days of the month can lose a bill two ways: one bill
that moves between two days is cut into parts that each look stopped or quarterly, and two bills
whose whole passes the amount check are cut into parts that each fail it. Where the days cannot tell,
the money stays reserved: a bill may be set aside twice, never lost against the whole. Each ledger holds 3,000 on the
payment account, and each test says on which side it lands.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import build_month_forecast
from app.core.money import Money, to_minor
from app.models.account import Account
from app.models.category import Category
from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.services import alerts
from app.services.budget_planned import planned_for_month
from app.services.recurring_expenses import (
    _by_day_of_month,
    _together,
    bills_due,
    detect_recurring_expenses,
    invalidate_recurring_cache,
    projected_bill,
    sync_subscription_profiles,
)
from tests.test_fixed_costs_set_aside_what_is_due import _PAYMENT, _SAVINGS, _ledger, _safe_to_spend


def _paid(*days: date, amount: float = 100.0) -> list[tuple[date, float]]:
    return [(day, amount) for day in days]


async def _read(
    client: AsyncClient, db: AsyncSession, payments: list[tuple[date, float]], today: str
) -> tuple[float, float, list[float]]:
    await _ledger(db, payments, iban="NL11BOTH0002656000", name="Betaling aan dezelfde partij")
    body = await _safe_to_spend(client, f"{today} 12:00:00")
    return body["safe_to_spend"], body["upcoming_bills"], sorted(b["amount"] for b in body["bills"])


# ── a. one bill moving between two days is one bill: exactly what is due ────────────────────────


@pytest.mark.parametrize(
    ("days", "today"),
    [
        # Cut, the parts were a quarterly one next due 3 December and a monthly one that had stopped.
        (
            [date(2025, 2, 3), date(2025, 3, 3), date(2025, 3, 28), date(2025, 4, 28), date(2025, 6, 3),
             date(2025, 6, 28), date(2025, 7, 28), date(2025, 9, 3)],
            "2025-10-01",
        ),
        # Cut, three payments were due against the one that is.
        (
            [date(2025, 1, 28), date(2025, 2, 28), date(2025, 3, 28), date(2025, 5, 3), date(2025, 5, 28),
             date(2025, 7, 3), date(2025, 8, 3), date(2025, 9, 3), date(2025, 9, 28), date(2025, 10, 28)],
            "2025-11-01",
        ),
    ],
    ids=["was-none-due", "was-three-due"],
)
async def test_one_bill_moving_between_two_days_sets_aside_one_payment(
    client: AsyncClient, db_session: AsyncSession, days: list[date], today: str
) -> None:
    safe, bills, amounts = await _read(client, db_session, _paid(*days), today)

    assert amounts == [100.0]
    assert bills == pytest.approx(100.0)
    assert safe == pytest.approx(2900.0)


def _on(*days: str) -> list[date]:
    return [date.fromisoformat(f"20{day}") for day in days]


@pytest.mark.parametrize(
    ("days", "today"),
    [
        (_on("25-02-03", "25-03-03", "25-04-03", "25-05-03", "25-06-03", "25-06-28", "25-08-03", "25-08-28",
             "25-09-28", "25-10-28"), "2025-11-01"),
        (_on("25-01-28", "25-02-28", "25-03-28", "25-04-28", "25-06-03", "25-06-28", "25-08-03", "25-08-28",
             "25-10-03", "25-11-03", "25-12-03", "26-01-03"), "2026-02-01"),
        (_on("25-02-03", "25-03-03", "25-04-03", "25-05-03", "25-05-28", "25-07-03", "25-07-28", "25-09-03",
             "25-09-28", "25-10-28", "25-11-28", "25-12-28"), "2026-01-01"),
        (_on("25-02-03", "25-03-03", "25-04-03", "25-05-03", "25-06-03", "25-06-28", "25-08-03", "25-08-28",
             "25-09-28", "25-10-28", "25-11-28", "25-12-28"), "2026-01-01"),
        (_on("25-02-03", "25-03-03", "25-04-03", "25-05-03", "25-06-03", "25-07-03", "25-08-03", "25-08-28",
             "25-10-03", "25-10-28", "25-11-28", "25-12-28"), "2026-01-01"),
    ],
    ids=["five-1", "five-2", "five-3", "five-4", "five-5"],
)
async def test_the_five_that_pay_both_days_in_a_month_and_none_in_the_next_are_one_bill(
    client: AsyncClient, db_session: AsyncSession, days: list[date], today: str
) -> None:
    """Over half the calendar months their spans share hold both days, and each part reads monthly:
    A's rule alone cut them. Counted from the 28th no month holds two payments."""
    safe, _bills, amounts = await _read(client, db_session, _paid(*days), today)
    groups = await detect_recurring_expenses(db_session, reference=date.fromisoformat(today))

    assert amounts == [100.0]
    assert safe == pytest.approx(2900.0)
    assert [g.parts for g in groups] == [()]


# ── b. two bills that still split: both set aside, nothing lost ─────────────────────────────────


async def test_a_new_bill_beside_an_old_one_sets_aside_both(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    payments = _paid(*[date(2025, 8 + i, 1) for i in range(5)], amount=500.0)
    payments += _paid(*[date(2026, month, 1) for month in range(1, 8)], amount=500.0)
    payments += _paid(*[date(2026, month, 25) for month in (5, 6, 7)], amount=450.0)

    safe, _bills, amounts = await _read(client, db_session, payments, "2026-08-01")

    assert amounts == [450.0, 500.0]
    assert safe == pytest.approx(2050.0)


async def test_two_bills_a_weekend_moved_set_aside_both_for_far_apart_amounts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    firsts = [date(2026, 1, 30), date(2026, 3, 2), date(2026, 4, 1), date(2026, 5, 1), date(2026, 6, 1),
              date(2026, 7, 1), date(2026, 7, 31), date(2026, 9, 1), date(2026, 10, 1)]
    others = [date(2026, 1, 27), date(2026, 2, 27), date(2026, 3, 27), date(2026, 4, 27), date(2026, 5, 27),
              date(2026, 6, 26), date(2026, 7, 27), date(2026, 8, 27), date(2026, 9, 25), date(2026, 10, 27)]

    safe, _bills, amounts = await _read(
        client, db_session, _paid(*firsts, amount=100.0) + _paid(*others, amount=900.0), "2026-11-01"
    )

    assert amounts == [100.0, 900.0]
    assert safe == pytest.approx(2000.0)


async def test_a_quarterly_bill_beside_a_monthly_one_is_set_aside_in_its_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Paid on both days in three months of the seven their spans share: under half, yet two bills.
    Read whole the amounts failed the check and neither was set aside."""
    payments = _paid(*[date(2025, 10 + i, 1) for i in range(3)], amount=100.0)
    payments += _paid(*[date(2026, month, 1) for month in range(1, 7)], amount=100.0)
    payments += _paid(date(2025, 10, 25), date(2026, 1, 25), date(2026, 4, 25), amount=300.0)

    safe, _bills, amounts = await _read(client, db_session, payments, "2026-07-01")

    assert amounts == [100.0, 300.0]
    assert safe == pytest.approx(2600.0)


async def test_the_months_shared_decide_at_exactly_two(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Counted from the 25th, both days are paid in two months, every month their spans share. Two
    bills, however little the history, with the whole kept beside them for what it set aside."""
    firsts = [date(2026, 4, 1), date(2026, 5, 1), date(2026, 6, 1)]
    others = [date(2026, 4, 25), date(2026, 5, 25), date(2026, 6, 25)]

    safe, _bills, amounts = await _read(
        client, db_session, _paid(*firsts, amount=400.0) + _paid(*others, amount=600.0), "2026-07-01"
    )
    reading = _by_day_of_month([SimpleNamespace(booking_date=day) for day in sorted(firsts + others)])

    assert amounts == [400.0, 600.0]
    assert safe == pytest.approx(2000.0)
    assert len(reading.bills) == 2
    assert reading.as_one is not None  # What it read before the cut stays beside the parts.


async def test_one_month_shared_may_set_aside_too_much_never_too_little(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """One bill moved from the 26th to the 1st, 6 days apart once. Over-reserving is allowed here."""
    days = [date(2026, 1, 26), date(2026, 2, 26), date(2026, 3, 26), date(2026, 4, 1), date(2026, 5, 1),
            date(2026, 6, 1)]

    safe, _bills, amounts = await _read(client, db_session, _paid(*days), "2026-07-01")

    assert sum(amounts) >= 100.0
    assert safe <= 2900.0


async def test_a_bill_paid_twice_once_is_not_lost(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """One month's bill paid on both days makes two parts, the one still running not due until December:
    the whole beside them keeps it set aside."""
    days = _on("25-01-28", "25-02-28", "25-03-03", "25-03-28", "25-04-28", "25-05-28", "25-07-03", "25-07-28",
               "25-09-03")

    safe, _bills, amounts = await _read(client, db_session, _paid(*days), "2025-10-01")

    assert sum(amounts) >= 100.0
    assert safe <= 2900.0


# ── c. the amount check: a part's odd payment does not fail it ─────────────────────────────────────


@pytest.mark.parametrize(
    ("firsts", "twenty_fifths", "months", "due"),
    [
        # Both still due on 1 August: the last amount where it rose, else the part's median.
        ((40.0, 100.0, 100.0), (100.0, 100.0, 170.0), (5, 6, 7), [100.0, 170.0]),
        ((100.0, 100.0, 160.0), (100.0, 100.0, 40.0), (5, 6, 7), [100.0, 160.0]),
        # The history starts on the 25th and the 1st has been paid: the 25th is what is left.
        ((40.0, 100.0, 100.0), (100.0, 100.0, 170.0), (6, 7, 8), [170.0]),
        ((100.0, 100.0, 160.0), (100.0, 100.0, 40.0), (6, 7, 8), [100.0]),
    ],
    ids=["a-from-the-first", "b-from-the-first", "a-from-the-25th", "b-from-the-25th"],
)
async def test_parts_that_each_fail_the_amount_check_are_still_set_aside(
    client: AsyncClient,
    db_session: AsyncSession,
    firsts: tuple[float, float, float],
    twenty_fifths: tuple[float, float, float],
    months: tuple[int, int, int],
    due: list[float],
) -> None:
    """The whole passes the check, trimmed of its two ends; a part of three payments trims nothing."""
    payments = [(date(2026, m, 1), a) for m, a in zip(months, firsts, strict=True)]
    payments += [(date(2026, m, 25), a) for m, a in zip((5, 6, 7), twenty_fifths, strict=True)]
    today = "2026-08-01" if months[0] == 5 else "2026-08-02"

    safe, _bills, amounts = await _read(client, db_session, payments, today)

    assert amounts == due
    assert safe == pytest.approx(3000.0 - sum(due))


async def test_the_alert_names_each_bill_on_its_own_day(db_session: AsyncSession) -> None:
    """1,275 due on 1 August for 400 on the 1st and 875 on the 25th, where 400 is due then."""
    payments = _paid(*[date(2026, m, 1) for m in (5, 6, 7)], amount=400.0)
    payments += _paid(*[date(2026, m, 25) for m in (5, 6, 7)], amount=875.0)
    await _ledger(db_session, payments, iban="NL11BOTH0002656000", name="Betaling aan dezelfde partij")

    first = await alerts.upcoming_bill_alerts(db_session, date(2026, 7, 30))
    second = await alerts.upcoming_bill_alerts(db_session, date(2026, 8, 23))

    assert [(a.deadline, a.amount) for a in first] == [(date(2026, 8, 1), Money(Decimal(400), "EUR"))]
    assert [(a.deadline, a.amount) for a in second] == [(date(2026, 8, 25), Money(Decimal(875), "EUR"))]


# ── d. a steady charge walks over the month: one charge ─────────────────────────────────────────


@pytest.mark.parametrize(
    ("step", "times", "start"),
    [(24, 10, date(2025, 3, 23)), (26, 13, date(2025, 8, 10))],
    ids=["every-24-days", "every-26-days"],
)
async def test_a_steady_charge_is_not_cut_into_bills(
    client: AsyncClient, db_session: AsyncSession, step: int, times: int, start: date
) -> None:
    days = [start + timedelta(days=step * i) for i in range(times)]
    today = (days[-1].replace(day=1) + timedelta(days=31)).replace(day=1).isoformat()

    safe, _bills, amounts = await _read(client, db_session, _paid(*days), today)
    groups = await detect_recurring_expenses(db_session, reference=date.fromisoformat(today))

    assert amounts == [100.0]
    assert safe == pytest.approx(2900.0)
    assert [g.parts for g in groups] == [()]


# ── e. days closer than a weekend moves: the months still tell two bills ────────────────────────


@pytest.mark.parametrize(
    ("first_months", "last_months", "due"),
    [
        # From a 1st to a 28th the whole read as one monthly bill.
        ((4, 5, 6, 7, 8, 9), (4, 5, 6, 7, 8, 9), [400.0, 875.0]),
        # From a 28th to a 28th.
        ((4, 5, 6, 7, 8, 9), (3, 4, 5, 6, 7, 8, 9), [400.0, 875.0]),
        # From a 28th to a 1st the whole had no cadence, and neither bill was set aside.
        ((4, 5, 6, 7, 8, 9), (3, 4, 5, 6, 7, 8), [400.0, 875.0, 875.0]),
    ],
    ids=["first-to-last", "last-to-last", "last-to-first"],
)
async def test_two_bills_on_the_28th_and_the_1st_set_aside_both(
    client: AsyncClient,
    db_session: AsyncSession,
    first_months: tuple[int, ...],
    last_months: tuple[int, ...],
    due: list[float],
) -> None:
    payments = _paid(*[date(2025, m, 1) for m in first_months], amount=400.0)
    payments += _paid(*[date(2025, m, 28) for m in last_months], amount=875.0)

    safe, _bills, amounts = await _read(client, db_session, payments, "2025-10-01")

    assert amounts == due
    assert safe == pytest.approx(3000.0 - sum(due))


async def test_two_bills_a_weekend_moved_onto_a_day_of_their_own_set_aside_both(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Friday 28 February paid Saturday 1 March, and is the only 28th not paying the 27th: close days."""
    firsts = [date(2025, 1, 31), date(2025, 2, 28), date(2025, 4, 1), date(2025, 5, 1), date(2025, 6, 2), date(2025, 7, 1)]
    others = [date(2025, 2, 27), date(2025, 3, 27), date(2025, 4, 28), date(2025, 5, 27), date(2025, 6, 27), date(2025, 7, 28)]

    safe, _bills, amounts = await _read(
        client, db_session, _paid(*firsts, amount=100.0) + _paid(*others, amount=900.0), "2025-08-01"
    )

    assert amounts == [100.0, 900.0]
    assert safe == pytest.approx(2000.0)


async def test_two_bills_on_one_date_at_the_end_of_february_stay_two(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """28 February pays the 28th and the 30th: both rows on one day cost the 30th its last payment."""
    thirtieths = [date(2025, m, 30) for m in range(3, 13)] + [date(2026, 1, 30), date(2026, 2, 28)]
    twenty_eighths = [date(2025, m, 28) for m in range(4, 13)] + [date(2026, m, 28) for m in (1, 2, 3)]

    safe, _bills, amounts = await _read(
        client, db_session, _paid(*twenty_eighths, amount=400.0) + _paid(*thirtieths, amount=875.0), "2026-04-01"
    )

    assert amounts == [400.0, 875.0, 875.0]
    assert safe == pytest.approx(850.0)


# ── f. a missed month: a bill among bills stays that bill ───────────────────────────────────────


@pytest.mark.parametrize(
    ("firsts", "others", "today"),
    [
        # Three payments with a gap: steps of 30 and 61, no cadence of their own.
        (
            [date(2026, 4, 1), date(2026, 5, 1), date(2026, 7, 1)],
            [date(2026, m, 25) for m in (2, 3, 4, 5, 6, 7)],
            "2026-08-01",
        ),
        # Four with a gap: steps of 61, 31 and 28, too unsteady a spread.
        (
            [date(2025, 11, 1), date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1)],
            [date(2025, 10, 25), date(2025, 11, 25), date(2025, 12, 25), date(2026, 1, 25), date(2026, 2, 25),
             date(2026, 3, 25)],
            "2026-04-01",
        ),
    ],
    ids=["three-with-a-gap", "four-with-a-gap"],
)
async def test_a_part_with_a_missed_month_whose_whole_fails_the_amounts_is_set_aside(
    client: AsyncClient, db_session: AsyncSession, firsts: list[date], others: list[date], today: str
) -> None:
    payments = _paid(*firsts, amount=400.0) + _paid(*others, amount=875.0)

    safe, _bills, amounts = await _read(client, db_session, payments, today)

    assert amounts == [400.0, 875.0]
    assert safe == pytest.approx(1725.0)


async def test_a_bill_that_missed_its_last_month_stays_due_beside_the_other(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Paid to 1 February, so 1 March and 1 April are owed; February's 28 days called it stopped."""
    payments = _paid(*[date(2025, m, 1) for m in range(9, 13)], amount=400.0)
    payments += _paid(date(2026, 1, 1), date(2026, 2, 1), amount=400.0)
    payments += _paid(*[date(2025, m, 25) for m in range(9, 13)], amount=875.0)
    payments += _paid(date(2026, 1, 25), date(2026, 2, 25), date(2026, 3, 25), amount=875.0)

    safe, _bills, amounts = await _read(client, db_session, payments, "2026-04-01")

    assert amounts == [400.0, 400.0, 875.0]
    assert safe == pytest.approx(1325.0)


async def test_a_single_bill_is_owed_up_to_its_next_day_however_short_february(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    days = [date(2025, m, 1) for m in range(9, 13)] + [date(2026, 1, 1), date(2026, 2, 1)]

    safe, _bills, amounts = await _read(client, db_session, _paid(*days), "2026-03-31")

    assert amounts == [100.0]
    assert safe == pytest.approx(2900.0)


# ── g. a steady charge can land twice in a month ────────────────────────────────────────────────


async def test_a_charge_every_24_days_sets_aside_each_landing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Last on 10 September: 4 and 28 October, where the calendar reading sees the 10th alone."""
    days = [date(2025, 2, 6) + timedelta(days=24 * i) for i in range(10)]

    safe, _bills, amounts = await _read(client, db_session, _paid(*days), "2025-10-01")

    assert amounts == [100.0, 100.0]
    assert safe == pytest.approx(2800.0)


# ── h. never below what the group read before it was cut ────────────────────────────────────────


@pytest.mark.parametrize("today", ["2026-11-01", "2026-11-05"])
async def test_this_history_with_a_day_bridging_a_gap_costs_neither_bill(
    client: AsyncClient, db_session: AsyncSession, today: str
) -> None:
    """Moved to the 3rd and the 7th, 400 reads as the 1st once the moves count, and the gaps close."""
    firsts = [date(2026, m, 1) for m in (4, 5, 6, 7, 10)] + [date(2026, 8, 3), date(2026, 9, 7)]
    twentieths = [date(2026, m, d) for m, d in ((4, 20), (5, 20), (6, 22), (7, 20), (8, 20), (9, 21), (10, 20))]

    safe, bills, amounts = await _read(
        client, db_session, _paid(*firsts, amount=400.0) + _paid(*twentieths, amount=875.0), today
    )

    assert amounts == [400.0, 875.0]
    assert bills == pytest.approx(1275.0)
    assert safe == pytest.approx(1725.0)


async def test_two_bills_keep_what_the_whole_set_aside_at_a_readers_price(db_session: AsyncSession) -> None:
    """Weighed at the average the parts win with 130; a profile reads the last, 50, against 100."""
    payments = _paid(*[date(2026, m, 1) for m in range(1, 7)], amount=130.0) + [(date(2026, 7, 1), 50.0)]
    payments += _paid(date(2026, 1, 25), date(2026, 4, 25), date(2026, 7, 25), amount=100.0)
    await _ledger(db_session, payments, iban="NL11BOTH0002656000", name="Betaling aan dezelfde partij")
    today = date(2026, 8, 1)
    group = next(iter(await detect_recurring_expenses(db_session, reference=today)))

    set_aside = sum(
        to_minor(amount)
        for bill, _day in bills_due(group, today=today, until=date(2026, 8, 31), has_profile=True)
        if (amount := projected_bill(bill, has_profile=True)) is not None
    )

    assert group.as_one is not None
    assert set_aside == 10000


async def test_two_bills_without_a_profile_answer_with_the_parts(db_session: AsyncSession) -> None:
    """Without the profile the same ledger answers with the parts, 130 on the 1st."""
    payments = _paid(*[date(2026, m, 1) for m in range(1, 7)], amount=130.0) + [(date(2026, 7, 1), 50.0)]
    payments += _paid(date(2026, 1, 25), date(2026, 4, 25), date(2026, 7, 25), amount=100.0)
    await _ledger(db_session, payments, iban="NL11BOTH0002656000", name="Betaling aan dezelfde partij")
    today = date(2026, 8, 1)
    group = next(iter(await detect_recurring_expenses(db_session, reference=today)))

    due = bills_due(group, today=today, until=date(2026, 8, 31))

    assert [(day, projected_bill(bill, has_profile=False)) for bill, day in due] == [
        (date(2026, 8, 1), Money(Decimal(130), "EUR"))
    ]


async def test_alerts_of_two_bills_on_one_date_have_ids_of_their_own(db_session: AsyncSession) -> None:
    """28 February is the next date of the 28th and the 30th alike."""
    twenty_eighths = [date(2025, m, 28) for m in range(4, 13)] + [date(2026, 1, 28)]
    thirtieths = [date(2025, m, 30) for m in range(3, 13)] + [date(2026, 1, 30)]
    payments = _paid(*twenty_eighths, amount=400.0) + _paid(*thirtieths, amount=875.0)
    await _ledger(db_session, payments, iban="NL11BOTH0002656000", name="Betaling aan dezelfde partij")

    found = await alerts.upcoming_bill_alerts(db_session, date(2026, 2, 26))

    assert [a.deadline for a in found] == [date(2026, 2, 28)] * 2
    assert len({a.id for a in found}) == 2


# ── i. these histories get nothing reserved ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("visits", "today"),
    [
        (
            "2025-09-04:45 2025-10-06:210 2025-11-05:18 2025-12-18:320 2026-01-19:25 2026-02-20:60 2026-03-18:140",
            "2026-04-01",
        ),
        (
            "2025-06-13:92 2025-06-26:17 2025-07-11:158 2025-07-29:17 2025-08-17:109 2025-08-29:174 2025-09-16:30 "
            "2025-09-26:177 2025-10-12:118 2025-10-31:26 2025-11-17:333 2025-11-27:78 2025-12-10:32 2025-12-23:38 "
            "2026-01-02:33 2026-01-14:182 2026-02-03:101 2026-02-16:18 2026-02-27:358 2026-03-18:79 2026-04-04:42 "
            "2026-04-18:105 2026-05-06:63 2026-05-25:368 2026-06-12:245",
            "2026-07-01",
        ),
    ],
    ids=["about-monthly", "every-10-to-20-days"],
)
async def test_a_shop_with_wild_amounts_on_wandering_days_gets_nothing_reserved(
    client: AsyncClient, db_session: AsyncSession, visits: str, today: str
) -> None:
    payments = [
        (date.fromisoformat(visit.split(":")[0]), float(visit.split(":")[1])) for visit in visits.split()
    ]

    safe, bills, amounts = await _read(client, db_session, payments, today)

    assert amounts == []
    assert bills == pytest.approx(0.0)
    assert safe == pytest.approx(3000.0)


async def test_this_fuel_history_on_wandering_days_gets_nothing_reserved(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Every 12 to 18 days at 47 to 64: the amounts pass the check, so here only the days keep it out."""
    visits = (
        "2025-06-04:49.88 2025-06-18:47.4 2025-07-03:52.3 2025-07-18:57.21 2025-08-02:58.06 2025-08-17:51.69 "
        "2025-08-29:63.39 2025-09-12:57.72 2025-09-26:50.23 2025-10-10:62.21 2025-10-26:59.08 2025-11-08:49.52 "
        "2025-11-20:62.5 2025-12-07:53.54 2025-12-21:55.14 2026-01-02:47.08 2026-01-18:54.38 2026-02-04:63.37 "
        "2026-02-18:53.94 2026-03-02:61.01 2026-03-19:50.89 2026-04-04:63.18 2026-04-21:49.79 2026-05-05:58.61 "
        "2026-05-22:55.02 2026-06-06:47.91"
    )
    payments = [
        (date.fromisoformat(visit.split(":")[0]), float(visit.split(":")[1])) for visit in visits.split()
    ]

    safe, bills, amounts = await _read(client, db_session, payments, "2026-07-01")

    assert amounts == []
    assert bills == pytest.approx(0.0)
    assert safe == pytest.approx(3000.0)


async def test_a_steady_bill_beside_odd_payments_keeps_only_the_bill(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """38 on the 18th stays set aside; the three odd payments around it reserve nothing."""
    payments = _paid(
        *[date(2025, m, 18) for m in range(6, 13)], *[date(2026, m, 18) for m in range(1, 6)], amount=38.0
    )
    payments += [(date(2025, 6, 9), 114.0), (date(2025, 7, 14), 401.0), (date(2026, 4, 11), 89.0)]

    safe, _bills, amounts = await _read(client, db_session, payments, "2026-06-01")

    assert amounts == [38.0]
    assert safe == pytest.approx(2962.0)


# ── the reader's own filter: what main set aside, each reader still sets aside ─────────────────


async def _booked(db: AsyncSession, rows: list[tuple[date, float, str, str, str | None]]) -> None:
    """(day, amount, account, name on the row, category), all to one IBAN, on the usual two accounts."""
    await _ledger(db, [], iban="NL11BOTH0002656000", name="unused")
    for i, (day, amount, account, name, category) in enumerate(rows):
        db.add(
            Transaction(
                id=f"txn_2656_{i}", account_id=account, booking_date=day, value_date=day, amount=-amount,
                currency="EUR", counterparty_iban="NL11BOTH0002656000", counterparty_name=name,
                category_id=category, is_internal_transfer=False,
            )
        )
    await db.commit()
    invalidate_recurring_cache()


def _first_and_25th(
    months_25th: tuple[int, ...], *, first_from: str, first_category: str | None = None, on_25th: str | None = None
) -> list[tuple[date, float, str, str, str | None]]:
    """130 on the 1st from January to October 2026, and 100 on the 25th of the months named."""
    return [(date(2026, m, 1), 130.0, first_from, "Same payee", first_category) for m in range(1, 11)] + [
        (date(2026, m, 25), 100.0, _PAYMENT, "Same payee", on_25th) for m in months_25th
    ]


@pytest.mark.parametrize(
    ("months_25th", "safe", "upcoming"),
    [((1, 4, 7, 10), 2870.0, 130.0), (tuple(range(1, 11)), 2885.0, 115.0)],
    ids=["quarterly-part-not-due", "monthly-part-due"],
)
async def test_a_part_the_buffer_never_reaches_does_not_outweigh_the_whole(
    client: AsyncClient, db_session: AsyncSession, months_25th: tuple[int, ...], safe: float, upcoming: float
) -> None:
    """The part from savings is left out after the answer, so it may not win the answer: read as one
    bill leaving the payment account, this is what was set aside before the parts. Over, if these
    really are two bills; never the 3,000 and 2,900 the weighing gave."""
    await _booked(db_session, _first_and_25th(months_25th, first_from=_SAVINGS))

    body = await _safe_to_spend(client, "2026-11-01 12:00:00")

    assert body["safe_to_spend"] == pytest.approx(safe)
    assert body["upcoming_bills"] == pytest.approx(upcoming)


async def test_a_part_that_fell_away_does_not_leave_the_other_s_name_for_a_card_to_match(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """VISA, the card's payee, is a part; HUUR is too new to be one, and is the last row, so the group
    is HUUR's as it always was. Under VISA's name the card took the whole group off the bills."""
    await _booked(
        db_session,
        [
            *[(date(2025, m, 3), 100.0, _PAYMENT, "VISA", None) for m in (11, 12)],
            *[(date(2026, m, 3), 100.0, _PAYMENT, "VISA", None) for m in range(1, 7)],
            *[(date(2026, m, 28), 130.0, _PAYMENT, "HUUR", None) for m in (5, 6)],
        ],
    )
    db_session.add(
        Account(
            id="acc_card_2656", iban="NL91CARD0002006000", name="Card", balance=0.0, currency="EUR",
            is_active=True, is_manual=True, is_own_account=True, manual_account_kind="card",
            settlement_payee="VISA",
        )
    )
    await db_session.commit()

    body = await _safe_to_spend(client, "2026-07-01 12:00:00")

    assert body["safe_to_spend"] == pytest.approx(2870.0)
    assert body["upcoming_bills"] == pytest.approx(130.0)


async def _planned_totals(db: AsyncSession, *envelopes: str) -> dict[str, Money]:
    got = await planned_for_month(db, month_key="2026-11", category_ids=list(envelopes), today=date(2026, 11, 1))
    return {envelope: charges.total_in_base for envelope, charges in got.items()}


async def test_an_envelope_keeps_the_whole_where_the_other_part_has_no_category(db_session: AsyncSession) -> None:
    """The part of 130 has no category, so no envelope lists it; the one in X is not due in November.
    Read as one the group stands in X for 130, as it always did; weighed over all parts, X had nothing."""
    db_session.add(Category(id="cat_x_2656", name="Envelope X", monthly_budget=300.0))
    await _booked(db_session, _first_and_25th((1, 4, 7, 10), first_from=_PAYMENT, on_25th="cat_x_2656"))

    totals = await _planned_totals(db_session, "cat_x_2656")

    assert {k: to_minor(v) for k, v in totals.items()} == {"cat_x_2656": 13000}


async def test_each_envelope_weighs_for_itself_and_may_set_aside_too_much(db_session: AsyncSession) -> None:
    """The part of 130 stands in Y, the whole in X. X keeps what it had and Y gets its bill: over by
    130 between them if this is one bill, and no envelope below what it had."""
    db_session.add(Category(id="cat_x_2656", name="Envelope X", monthly_budget=300.0))
    db_session.add(Category(id="cat_y_2656", name="Envelope Y", monthly_budget=300.0))
    await _booked(
        db_session,
        _first_and_25th((1, 4, 7, 10), first_from=_PAYMENT, first_category="cat_y_2656", on_25th="cat_x_2656"),
    )

    totals = await _planned_totals(db_session, "cat_x_2656", "cat_y_2656")

    assert {k: to_minor(v) for k, v in totals.items()} == {"cat_x_2656": 13000, "cat_y_2656": 13000}


async def test_the_forecast_does_not_take_a_bill_out_of_its_baseline_twice(db_session: AsyncSession) -> None:
    """Read as one, this payee's monthly figure leaves room for what else is spent. The parts' sum is
    larger, took that room out of the baseline, and projected fewer expenses than before the parts."""
    await _booked(db_session, _first_and_25th((1, 4, 7, 10), first_from=_PAYMENT))

    forecast = await build_month_forecast(db_session, date(2026, 11, 1))

    assert forecast.exact.projected_expenses is not None
    assert to_minor(forecast.exact.projected_expenses) == 15417


# ── what only the waiver let in is set aside, and decides nothing else ─────────────────────────

_WILD = [40.0, 210.0, 75.0, 300.0, 60.0, 250.0, 90.0, 320.0, 55.0, 280.0, 45.0, 260.0, 80.0]
_CARD_PAYMENT = "cat_card_payment"


def _on_day(
    months: range | tuple[int, ...], day: int, amounts: float | list[float], *, name: str = "Same payee",
    category: str | None = None,
) -> list[tuple[date, float, str, str, str | None]]:
    """A payment on ``day`` of the months of 2026 named, the amounts in turn."""
    each = amounts if isinstance(amounts, list) else [amounts]
    return [
        (date(2026, m, day), each[i % len(each)], _PAYMENT, name, category) for i, m in enumerate(months)
    ]


def _card(db: AsyncSession, number: int = 0, payee: str | None = None) -> None:
    db.add(
        Account(
            id=f"acc_card_{number}", iban=f"NL91CARD000265600{number}", name=f"Card {number}", balance=0.0,
            currency="EUR", is_active=True, is_manual=True, is_own_account=True, manual_account_kind="card",
            settlement_payee=payee,
        )
    )


async def test_a_waived_part_lends_the_group_no_name_for_a_card(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """HUUR is a bill; VISA's wild amounts pass only by the waiver, and it has stopped. Under its name
    the card that VISA pays took the group, HUUR with it, off the bills."""
    await _booked(
        db_session,
        _on_day((2, 5, 8), 3, 100.0, name="HUUR") + _on_day(range(1, 9), 25, _WILD, name="VISA"),
    )
    _card(db_session, payee="VISA")
    await db_session.commit()

    body = await _safe_to_spend(client, "2026-11-01 12:00:00")

    assert body["safe_to_spend"] == pytest.approx(2900.0)


async def test_a_waived_part_lends_the_group_no_category_for_a_card(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The same by category: the wild part's card category made the group the hand-kept card's payment."""
    db_session.add(Category(id=_CARD_PAYMENT, name="Card payment"))
    await _booked(
        db_session, _on_day((2, 5, 8), 3, 100.0) + _on_day(range(1, 9), 25, _WILD, category=_CARD_PAYMENT)
    )
    _card(db_session)
    await db_session.commit()

    body = await _safe_to_spend(client, "2026-11-01 12:00:00")

    assert body["safe_to_spend"] == pytest.approx(2900.0)


async def test_a_waived_part_does_not_free_a_card_for_another_payee(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The waived part, being last, took this group out of the card's count: the other payee's 200 then
    fitted the one card, and left the bills."""
    db_session.add(Category(id=_CARD_PAYMENT, name="Card payment"))
    await _booked(
        db_session, _on_day(range(1, 11), 3, 100.0, category=_CARD_PAYMENT) + _on_day(range(1, 11), 25, _WILD)
    )
    _card(db_session)
    for i, (day, amount, account, _name, category) in enumerate(
        _on_day(range(1, 10), 28, 200.0, category=_CARD_PAYMENT)
    ):
        db_session.add(
            Transaction(
                id=f"txn_other_{i}", account_id=account, booking_date=day, value_date=day, amount=-amount,
                currency="EUR", counterparty_iban="NL22OTHR0002656000", counterparty_name="Other payee",
                category_id=category, is_internal_transfer=False,
            )
        )
    await db_session.commit()
    invalidate_recurring_cache()

    body = await _safe_to_spend(client, "2026-10-26 12:00:00")

    assert body["safe_to_spend"] == pytest.approx(2800.0)


async def test_a_part_makes_no_profile_the_whole_would_not(client: AsyncClient, db_session: AsyncSession) -> None:
    """A part read as a subscription made a profile, which prices a bill at its last amount: 95.20,
    under the 102.51 the whole sets aside."""
    db_session.add(Category(id="cat_x_2656", name="Envelope X", monthly_budget=300.0))
    await _booked(
        db_session,
        _on_day((10, 11), 5, 130.0, name="HUUR", category="cat_x_2656")
        + _on_day(
            range(1, 12),
            20,
            [93.62, 91.27, 105.97, 98.83, 105.62, 102.51, 97.17, 109.06, 105.21, 97.05, 95.2],
            name="VISA",
            category="cat_x_2656",
        ),
    )
    await sync_subscription_profiles(db_session, reference=date(2026, 12, 7))
    await db_session.commit()
    invalidate_recurring_cache()

    body = await _safe_to_spend(client, "2026-12-07 12:00:00")

    assert body["safe_to_spend"] == pytest.approx(2897.49)


@pytest.mark.parametrize(
    ("rows", "expenses"),
    [
        (_on_day(range(1, 12), 3, 100.0) + _on_day(range(1, 12), 25, _WILD), 16767),
        (_on_day(range(1, 6), 5, _WILD) + _on_day(range(6, 12), 20, _WILD[5:]), 6767),
    ],
    ids=["a-waived-part", "a-waived-whole"],
)
async def test_the_forecast_takes_nothing_waived_out_of_its_baseline(
    db_session: AsyncSession, rows: list[tuple[date, float, str, str, str | None]], expenses: int
) -> None:
    """Both are paid for the month, so only the baseline moves: what the waiver let in came out of it."""
    await _booked(db_session, rows)

    forecast = await build_month_forecast(db_session, date(2026, 11, 26))

    assert forecast.exact.projected_expenses is not None
    assert to_minor(forecast.exact.projected_expenses) == expenses


_MOVED = [
    (date(2026, m, d), 100.0, _PAYMENT, "Same payee", None)
    for m, d in ((1, 5), (2, 3), (3, 3), (4, 3), (5, 3), (6, 3), (7, 3), (8, 3), (9, 3), (10, 3))
] + [
    (date(2026, m, d), 875.0, _PAYMENT, "Same payee", None)
    for m, d in ((1, 18), (2, 19), (4, 18), (6, 20), (8, 18), (9, 20), (10, 18))
]


@pytest.mark.parametrize(
    ("rows", "today", "expenses"),
    [
        (_on_day(range(1, 6), 2, 100.0) + _on_day(range(1, 6), 27, 200.0), date(2026, 5, 28), 32903),
        (_on_day(range(1, 8), 1, [160.0, 400.0, 400.0, 400.0, 400.0, 400.0, 400.0]) + _on_day((1, 4, 7), 25, 130.0), date(2026, 9, 3), 38925),
        (_on_day(range(1, 7), 3, [99.49, 99.8, 102.25, 101.85, 90.82, 93.67]) + _on_day((5, 6), 28, [313.52, 327.73]), date(2026, 7, 1), 29592),
        (_MOVED, date(2026, 10, 28), 104819),
    ],
    ids=["two-parts-paid", "one-part-beside-a-stopped-one", "one-part-alone", "a-whole-with-no-cadence"],
)
async def test_the_forecast_keeps_a_bill_only_the_cut_found_in_its_baseline(
    db_session: AsyncSession, rows: list[tuple[date, float, str, str, str | None]], today: date, expenses: int
) -> None:
    """The whole did not pass the checks, so before the cut there was no bill and all of
    it stayed in the baseline. Its bills are now set aside; the month-end must not read higher for them."""
    await _booked(db_session, rows)

    forecast = await build_month_forecast(db_session, today)

    assert forecast.exact.projected_expenses is not None
    assert to_minor(forecast.exact.projected_expenses) == expenses


async def test_the_alert_keeps_the_whole_s_day_where_no_part_is_near(db_session: AsyncSession) -> None:
    """The whole is due on 1 September; the 25th's part stopped and the 1st's is quarterly, due later."""
    await _booked(db_session, _on_day(range(1, 7), 25, 200.0) + _on_day((2, 5, 8), 1, 200.0))

    found = await alerts.upcoming_bill_alerts(db_session, date(2026, 9, 1))

    assert [alert.deadline for alert in found] == [date(2026, 9, 1)]


async def test_the_forecast_takes_no_quiet_whole_out_of_its_baseline(db_session: AsyncSession) -> None:
    """The monthly part stopped in June, so the whole has gone quiet while the quarterly part runs on.
    Read as active, its 130 would come out of the baseline and the month would read 100.00."""
    await _booked(db_session, _on_day(range(1, 7), 1, 130.0) + _on_day((1, 4, 7), 25, 100.0))

    forecast = await build_month_forecast(db_session, date(2026, 10, 5))

    assert forecast.exact.projected_expenses is not None
    assert to_minor(forecast.exact.projected_expenses) == 20903


async def test_a_waived_part_decides_no_flag(db_session: AsyncSession) -> None:
    """A profile is made on these flags, and it changes a bill's price. The whole says, else what passed."""
    await _booked(db_session, _on_day(range(1, 12), 3, 100.0) + _on_day(range(1, 12), 25, _WILD))
    group = (await detect_recurring_expenses(db_session, reference=date(2026, 11, 1)))[0]
    kept, waived = sorted(group.parts, key=lambda part: part.amount_waived)
    assert waived.amount_waived and not kept.amount_waived

    no_whole = _together(
        [
            replace(kept, is_fixed_cost=False, is_subscription=False),
            replace(waived, is_fixed_cost=True, is_subscription=True),
        ]
    )
    with_whole = _together(
        [
            replace(kept, is_fixed_cost=True, is_subscription=False),
            replace(waived, is_fixed_cost=True, is_subscription=False),
        ],
        as_one=replace(kept, is_fixed_cost=False, is_subscription=True),
    )

    assert (no_whole.is_fixed_cost, no_whole.is_subscription) == (False, False)
    assert (with_whole.is_fixed_cost, with_whole.is_subscription) == (False, True)


def _listed(
    name: str, category: str | None, account: str, *paid: tuple[str, float]
) -> list[tuple[date, float, str, str, str | None]]:
    return [(date.fromisoformat(day), amount, account, name, category) for day, amount in paid]


_SYNCED_ALONG = [
    pytest.param(
        "month", "2026-11-01", [], 2067.0, -966.11,
        [
            *_listed("Same payee", None, _PAYMENT,
                ("2026-01-05", 20.0), ("2026-02-05", 60.0), ("2026-03-05", 30.0), ("2026-04-05", 70.0),
                ("2026-05-05", 25.0), ("2026-06-05", 65.0), ("2026-07-05", 35.0), ("2026-08-05", 55.0),
                ("2026-09-05", 22.0), ("2026-10-05", 58.0), ("2026-02-20", 875.0), ("2026-03-20", 875.0),
                ("2026-04-20", 875.0), ("2026-05-20", 875.0), ("2026-06-20", 875.0), ("2026-07-20", 875.0),
                ("2026-08-20", 875.0), ("2026-09-20", 875.0), ("2026-10-20", 525.0),
            ),
        ],
        id="rent-beside-a-wild-fee",
    ),
    pytest.param(
        "month", "2027-01-02", [], 2870.0, -130.0,
        [
            *_listed("Same payee", None, _PAYMENT,
                ("2025-01-05", 40.0), ("2025-02-05", 120.0), ("2025-03-05", 70.0), ("2025-04-20", 45.0),
                ("2025-05-20", 100.0), ("2025-06-20", 130.0), ("2025-07-20", 130.0), ("2025-08-20", 130.0),
                ("2025-09-20", 130.0), ("2025-10-20", 130.0), ("2025-11-20", 130.0), ("2025-12-20", 130.0),
                ("2026-01-20", 130.0), ("2026-02-20", 130.0), ("2026-03-20", 130.0), ("2026-04-20", 130.0),
                ("2026-05-20", 130.0), ("2026-06-20", 130.0), ("2026-07-20", 130.0), ("2026-08-20", 130.0),
                ("2026-09-20", 130.0), ("2026-10-20", 130.0), ("2026-11-20", 130.0), ("2026-12-20", 90.0),
            ),
        ],
        id="one-bill-no-cut",
    ),
    pytest.param(
        "month", "2026-01-23", ["HUUR"], 2125.0, -975.0,
        [
            *_listed("HUUR", "cat_subscriptions", _PAYMENT,
                ("2025-01-05", 40.0), ("2025-02-05", 100.0), ("2025-03-05", 100.0), ("2025-04-05", 100.0),
                ("2025-05-05", 100.0), ("2025-06-05", 100.0), ("2025-07-05", 100.0), ("2025-08-05", 100.0),
                ("2025-09-05", 100.0), ("2025-10-05", 100.0), ("2025-11-05", 100.0), ("2025-12-05", 100.0),
                ("2025-12-01", 191.64),
            ),
            *_listed("HUUR", _CARD_PAYMENT, _PAYMENT,
                ("2025-01-20", 875.0), ("2025-02-20", 875.0), ("2025-03-20", 875.0), ("2025-04-21", 875.0),
                ("2025-05-20", 875.0), ("2025-06-20", 875.0), ("2025-07-21", 875.0), ("2025-08-20", 875.0),
                ("2025-08-22", 875.0), ("2025-09-22", 875.0), ("2025-10-20", 875.0), ("2025-11-20", 875.0),
                ("2025-12-22", 525.0),
            ),
        ],
        id="a-moved-bill-beside-an-odd-first",
    ),
    pytest.param(
        "month", "2026-06-11", [None, None, "VISA"], 2783.41, -276.59,
        [
            *_listed("VISA", None, _PAYMENT,
                ("2026-01-02", 312.01), ("2026-02-02", 158.1), ("2026-03-02", 216.59),
                ("2026-04-02", 235.73), ("2026-05-02", 68.82),
            ),
            *_listed("HUUR", "cat_x_2656", _PAYMENT,
                ("2026-01-27", 30.0), ("2026-02-27", 30.0), ("2026-03-27", 30.0), ("2026-04-27", 30.0),
            ),
        ],
        id="a-wild-part-beside-a-flat-one",
    ),
    pytest.param(
        "month", "2026-06-19", ["VISA", "VISA"], 2675.96, -324.04,
        [
            *_listed("HUUR", None, _PAYMENT,
                ("2026-01-01", 264.04), ("2026-02-01", 94.31), ("2026-03-01", 345.84), ("2026-04-01", 311.8),
                ("2026-05-01", 206.28), ("2026-01-25", 30.0), ("2026-02-25", 30.0), ("2026-03-25", 30.0),
                ("2026-04-25", 30.0),
            ),
        ],
        id="the-same-under-one-name",
    ),
    pytest.param(
        "booking", "2026-12-01", [None, "VISA"], 2690.71, -339.29,
        [
            *_listed("VISA", "cat_xc_2656", _SAVINGS,
                ("2026-01-03", 12.0), ("2026-02-03", 30.0), ("2026-03-03", 30.0), ("2026-04-03", 30.0),
                ("2026-05-03", 30.0), ("2026-06-03", 30.0), ("2026-07-03", 30.0), ("2026-08-03", 30.0),
                ("2026-09-03", 30.0), ("2026-10-03", 30.0), ("2026-11-03", 30.0),
            ),
            *_listed("HUUR", "cat_xc_2656", _PAYMENT,
                ("2026-01-14", 101.88), ("2026-02-14", 98.68), ("2026-03-14", 92.55), ("2026-04-14", 102.53),
                ("2026-05-14", 108.75), ("2026-06-14", 91.25), ("2026-07-14", 103.5), ("2026-08-14", 102.48),
                ("2026-09-14", 94.28), ("2026-10-14", 95.81), ("2026-11-14", 96.86),
            ),
            *_listed("HUUR", _CARD_PAYMENT, _PAYMENT,
                ("2026-01-25", 183.6), ("2026-02-25", 192.18), ("2026-03-25", 204.86),
                ("2026-04-25", 193.14), ("2026-05-25", 204.79), ("2026-06-25", 186.23),
                ("2026-07-25", 195.59), ("2026-08-25", 180.02), ("2026-09-25", 185.96),
                ("2026-10-25", 185.0), ("2026-11-25", 210.61),
            ),
        ],
        id="three-parts-synced-each-booking",
    ),
    pytest.param(
        "booking", "2026-08-12", [None, None, "VISA"], 2863.41, -154.82,
        [
            *_listed("HUUR", "cat_x_2656", _PAYMENT,
                ("2026-01-10", 12.0), ("2026-02-10", 30.0), ("2026-03-10", 30.0), ("2026-04-10", 30.0),
                ("2026-05-10", 30.0), ("2026-06-10", 30.0),
            ),
            *_listed("HUUR", "cat_y_2656", _PAYMENT,
                ("2026-01-25", 132.14), ("2026-02-25", 136.59), ("2026-03-25", 132.8),
                ("2026-04-25", 137.32), ("2026-05-25", 140.78), ("2026-06-25", 138.66),
                ("2026-07-25", 131.67),
            ),
        ],
        id="a-part-that-stopped",
    ),
    pytest.param(
        "booking", "2026-06-08", ["VISA"], 3000.0, -134.63,
        [
            *_listed("HUUR", _CARD_PAYMENT, _SAVINGS,
                ("2026-01-05", 12.0), ("2026-02-05", 30.0), ("2026-03-05", 30.0), ("2026-04-05", 30.0),
                ("2026-05-05", 30.0),
            ),
            *_listed("VISA", "cat_x_2656", _SAVINGS,
                ("2026-01-20", 104.63), ("2026-02-20", 94.18), ("2026-03-20", 106.27),
                ("2026-04-20", 108.55), ("2026-05-20", 90.67),
            ),
        ],
        id="paid-from-savings",
    ),
    pytest.param(
        "booking", "2025-06-13", [None, None], 2970.0, -33.4,
        [
            *_listed("ENERGIE X", "cat_x_2656", _PAYMENT,
                ("2025-02-03", 57.8), ("2025-05-03", 30.0), ("2025-03-10", 30.0), ("2025-04-10", 30.0),
                ("2025-05-12", 18.0),
            ),
        ],
        id="few-rows-on-moving-days",
    ),
    pytest.param(
        "booking", "2026-12-02", [], 3000.0, -85.26,
        [
            *_listed("HUUR", "cat_xc_2656", _SAVINGS,
                ("2025-01-01", 12.0), ("2025-01-31", 30.0), ("2025-02-28", 30.0), ("2025-04-01", 30.0),
                ("2025-05-01", 30.0), ("2025-05-30", 30.0), ("2025-07-01", 30.0), ("2025-08-01", 30.0),
                ("2025-09-01", 30.0), ("2025-10-01", 30.0), ("2025-10-31", 30.0), ("2025-12-01", 30.0),
                ("2026-01-01", 30.0), ("2026-01-30", 30.0), ("2026-02-27", 30.0), ("2026-04-01", 30.0),
                ("2026-05-01", 30.0), ("2026-06-01", 30.0), ("2026-07-01", 30.0), ("2026-07-31", 30.0),
                ("2026-09-01", 30.0), ("2026-10-01", 30.0), ("2025-01-06", 30.0), ("2025-02-05", 30.0),
                ("2025-03-05", 30.0), ("2025-04-07", 30.0), ("2025-05-05", 30.0), ("2025-06-05", 30.0),
                ("2025-07-07", 30.0), ("2025-08-05", 30.0), ("2025-09-05", 30.0), ("2025-10-06", 30.0),
                ("2025-11-05", 30.0), ("2025-12-05", 30.0), ("2026-01-28", 30.0), ("2026-03-02", 30.0),
                ("2026-03-30", 30.0), ("2026-04-28", 30.0), ("2026-05-28", 30.0), ("2026-06-29", 30.0),
                ("2026-07-28", 30.0), ("2026-08-28", 30.0), ("2026-09-28", 30.0), ("2026-10-28", 18.0),
            ),
        ],
        id="a-bill-paid-from-savings-around-the-month-end",
    ),
]


async def _synced_along(
    db: AsyncSession, rows: list[tuple[date, float, str, str, str | None]], *, each: str | tuple[str, ...], today: date
) -> None:
    """As `_booked`, with the profile sync a bank run does at each month's end, on each booking day or
    on the days named."""
    await _booked(db, [])
    ordered = sorted(rows, key=lambda row: row[0])
    if isinstance(each, tuple):
        stops = [date.fromisoformat(stop) for stop in each]
    elif each == "booking":
        stops = sorted({row[0] for row in ordered if row[0] < today})
    else:
        stops = []
        month = ordered[0][0].replace(day=1)
        while (end := (month + timedelta(days=32)).replace(day=1) - timedelta(days=1)) < today:
            stops.append(end)
            month = end + timedelta(days=1)
    added = 0
    for stop in [*stops, today]:
        while added < len(ordered) and ordered[added][0] <= stop:
            day, amount, account, name, category = ordered[added]
            db.add(
                Transaction(
                    id=f"txn_2656_{added}", account_id=account, booking_date=day, value_date=day, amount=-amount,
                    currency="EUR", counterparty_iban="NL11BOTH0002656000", counterparty_name=name,
                    category_id=category, is_internal_transfer=False,
                )
            )
            added += 1
        await db.commit()
        invalidate_recurring_cache()
        if stop < today:
            with time_machine.travel(f"{stop} 12:00:00", tick=False):
                await sync_subscription_profiles(db, reference=stop)
            await db.commit()
            invalidate_recurring_cache()


@pytest.mark.parametrize(("each", "today", "cards", "safe", "net", "rows"), _SYNCED_ALONG)
async def test_a_sync_along_the_way_makes_no_profile_that_lowers_a_bill(
    client: AsyncClient,
    db_session: AsyncSession,
    each: str,
    today: str,
    cards: list[str | None],
    safe: float,
    net: float,
    rows: list[tuple[date, float, str, str, str | None]],
) -> None:
    """Syncs ran while a bill passed only by the waiver, or was cut from a whole that failed: the profile
    they made priced its later bills at their last amount, so Safe to spend or the month-end rose above
    what they read before the cut (in the two cases paid from savings only the month-end, Safe stays
    3,000). Each figure here is what they read without such a profile, or lower."""
    db_session.add(Category(id="cat_x_2656", name="Envelope X", monthly_budget=300.0))
    db_session.add(Category(id="cat_y_2656", name="Envelope Y", monthly_budget=300.0))
    db_session.add(Category(id="cat_xc_2656", name="Child of X", parent_id="cat_x_2656"))
    db_session.add(Category(id="cat_subscriptions", name="Subscriptions"))
    db_session.add(Category(id=_CARD_PAYMENT, name="Card payment"))
    for number, payee in enumerate(cards):
        _card(db_session, number, payee)
    day = date.fromisoformat(today)
    await _synced_along(db_session, rows, each=each, today=day)

    body = await _safe_to_spend(client, f"{today} 12:00:00")
    with time_machine.travel(f"{today} 12:00:00", tick=False):
        figures = await build_month_forecast(db_session, day)

    assert body["safe_to_spend"] == pytest.approx(safe)
    assert float(figures.exact.projected_net.amount) == pytest.approx(net)


def _month_ends(first: str, count: int) -> tuple[str, ...]:
    """The ends of ``count`` months from the month of ``first``."""
    month = date.fromisoformat(first).replace(day=1)
    ends = []
    for _ in range(count):
        month = (month + timedelta(days=32)).replace(day=1)
        ends.append((month - timedelta(days=1)).isoformat())
    return tuple(ends)


def _in_months(first: str, day: int, amounts: list[float], category: str | None) -> list[tuple[date, float, str, str, str | None]]:
    """The amounts on ``day`` of the months running from the month of ``first``, one each."""
    start = date.fromisoformat(first)
    months = [start.year * 12 + start.month - 1 + i for i in range(len(amounts))]
    return [
        (date(month // 12, month % 12 + 1, day), amount, _PAYMENT, "Same payee", category)
        for month, amount in zip(months, amounts, strict=True)
    ]


def _a_stopped_part_beside_a_bill_only_the_waiver_lets_in(
    stopped_on: int, running_on: int
) -> list[tuple[date, float, str, str, str | None]]:
    """30 in Subscriptions, January to June 2025, stopped. In no category, January 2025 to January 2027:
    262.50 twice, then 875, then 525 last: only the waiver lets that bill in."""
    return [
        *_in_months("2025-01-01", stopped_on, [30.0] * 6, "cat_subscriptions"),
        *_in_months("2025-01-01", running_on, [262.5, 262.5, *[875.0] * 22, 525.0], None),
    ]


_MAIN_MAKES_NO_PROFILE = [
    # Review A, its first route: 30 stopped, the bill on the 25th lets a waived part run.
    pytest.param(
        _month_ends("2026-01-01", 16), "2027-06-01", 2125.0, -875.0,
        [
            *_in_months("2026-01-01", 5, [30.0] * 3, "cat_subscriptions"),
            (date(2026, 2, 25), 350.0, _PAYMENT, "Same payee", None),
            (date(2026, 5, 25), 875.0, _PAYMENT, "Same payee", None),
            *_in_months("2026-08-01", 25, [*[875.0] * 9, 437.5], None),
        ],
        id="review-a-waived-part-2125-to-2562.50",
    ),
    # Review A, its second route: nothing waived, nothing failed, the whole has stopped and a part runs.
    pytest.param(
        ("2026-10-25", "2026-10-31", "2026-11-30"), "2027-01-01", 2900.0, -124.19,
        [
            *_in_months("2026-01-01", 1, [100.0] * 8, "cat_subscriptions"),
            *[(date(2026, month, 20), 100.0, _PAYMENT, "Same payee", "cat_subscriptions") for month in (2, 5, 8)],
            (date(2026, 11, 20), 100.0, _PAYMENT, "Same payee", None),
            (date(2026, 12, 20), 50.0, _PAYMENT, "Same payee", None),
        ],
        id="review-a-stopped-whole-2900-to-2950",
    ),
    # Review B: a stopped subscription part beside a running bill in another category.
    *[
        pytest.param(
            stops, "2027-02-02", 2125.0, -875.0,
            _a_stopped_part_beside_a_bill_only_the_waiver_lets_in(stopped_on, running_on),
            id=f"review-b-{stopped_on}-and-{running_on}-{when}-2125-to-2475",
        )
        for stopped_on, running_on in ((1, 25), (5, 20), (3, 28), (10, 25))
        for when, stops in (("first-sync-late", ("2025-10-31",)), ("month-ends", _month_ends("2025-10-01", 16)))
    ],
]


@pytest.mark.parametrize(("stops", "today", "safe", "net", "rows"), _MAIN_MAKES_NO_PROFILE)
async def test_a_part_that_runs_on_makes_no_profile_where_there_was_none(
    client: AsyncClient,
    db_session: AsyncSession,
    stops: tuple[str, ...],
    today: str,
    safe: float,
    net: float,
    rows: list[tuple[date, float, str, str, str | None]],
) -> None:
    """A group's flags can come from a stopped part while another part keeps it running, and a whole can
    have stopped while a part runs. No bill read that way had a profile before the cut, and one made
    now would price the running bill at its last, lower amount. Safe to spend and the month-end may
    not read higher than the figures before the cut, which are the figures named here."""
    db_session.add(Category(id="cat_subscriptions", name="Subscriptions"))
    day = date.fromisoformat(today)
    await _synced_along(db_session, rows, each=stops, today=day)

    body = await _safe_to_spend(client, f"{today} 12:00:00")
    with time_machine.travel(f"{today} 12:00:00", tick=False):
        figures = await build_month_forecast(db_session, day)
    profiles = (await db_session.execute(select(SubscriptionProfile))).scalars().all()

    assert body["safe_to_spend"] <= safe + 0.005
    assert float(figures.exact.projected_net.amount) <= net + 0.005
    assert profiles == []


@pytest.mark.parametrize(
    ("stop", "rows"),
    [
        pytest.param(
            "2025-03-31",
            [
                *_in_months("2025-01-01", 1, [15.0] * 3, None),
                *_in_months("2025-01-01", 25, [4.5, 7.5, 15.0], "cat_x_2656"),
            ],
            id="the-whole-runs-beside-a-part-only-the-waiver-lets-in",
        ),
        pytest.param(
            "2025-06-30",
            [
                *_in_months("2025-01-01", 15, [15.0] * 6, None),
                *_in_months("2025-02-01", 28, [15.0] * 5, "cat_x_2656"),
            ],
            id="the-whole-runs-beside-its-parts",
        ),
        pytest.param(
            "2025-04-30",
            [
                *_in_months("2025-01-01", 12, [100.0] * 3, None),
                *_in_months("2025-01-01", 27, [135.0, 135.0, 450.0, 225.0], None),
            ],
            id="a-part-that-passed-runs-beside-one-only-the-waiver-lets-in",
        ),
    ],
)
async def test_a_bill_that_ran_before_the_cut_keeps_its_profile(
    db_session: AsyncSession, stop: str, rows: list[tuple[date, float, str, str, str | None]]
) -> None:
    """The other side of the rule: where a bill read without the waiver and the cut runs, the sync makes
    the profile it always made."""
    db_session.add(Category(id="cat_x_2656", name="Envelope X", monthly_budget=300.0))
    await _synced_along(db_session, rows, each=(stop,), today=date.fromisoformat(stop) + timedelta(days=1))

    profiles = (await db_session.execute(select(SubscriptionProfile))).scalars().all()

    assert [profile.status for profile in profiles] == ["active"]
