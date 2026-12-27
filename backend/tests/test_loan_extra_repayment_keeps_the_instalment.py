"""#2904 — an extra repayment off a loan's instalment day keeps that month's instalment, and a rate
reset that moved the day earlier is the new price once the old day has passed.

WHAT WAS WRONG. Paid on the 28th, an extra repayment on 3 June was the loan's last payment and moved
its usual day to the 3rd: the next instalment read 3 July, so the 28 June one was due nowhere and
every reader (Safe to spend, the forecast, the copilot) set aside nothing for June. A rate reset
that moved the day earlier (1,000 on the 28th, then 1,100 on 15 May) came 17 days after the payment
before it, under three quarters of a step, so June still set aside the old 1,000.

WHAT HOLDS NOW. A loan's newest payments off the plan's firm day, more than four days before its
next instalment, are extras while that instalment is less than a quarter of a step overdue; once it
is overdue without a payment, the newest payment took the instalment's place, at its own price when
that is above the typical amount and under twice it.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import assistant, recurring_expenses
from app.services.recurring_expenses import invalidate_recurring_cache

pytestmark = pytest.mark.asyncio

_CURRENT_IBAN = "NL00LNEV0000002904"
_LOAN_IBAN = "NL00LNEV0000002905"


def _monthly(day: int, first: date, count: int) -> list[date]:
    """``count`` dates on ``day`` of the month, from ``first``'s month on."""
    out = []
    for k in range(count):
        total = first.year * 12 + first.month - 1 + k
        out.append(date(total // 12, total % 12 + 1, day))
    return out


async def _ledger(
    db: AsyncSession,
    payments: list[tuple[date, float]],
    by_hand: tuple[date, ...] = (),
    in_sek: tuple[date, ...] = (),
    second_mandate: tuple[date, ...] = (),
) -> None:
    """A current account of 3,000 and a mortgage kept by hand, paid from the current account: by the
    plan's mandate, but on the days in ``by_hand`` as a transfer the reader made, with none. On the days
    in ``in_sek`` the payment books in kronor, which have no figure in the base (no rate is kept); on the
    days in ``second_mandate`` by another mandate."""
    db.add_all([
        Account(id="acc_xr_cur", iban=_CURRENT_IBAN, name="Current", balance=3000.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_xr_loan", iban=_LOAN_IBAN, name="Mortgage", balance=-200000.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="debt", balance_source="user"),
    ])
    await db.flush()
    for i, (day, amount) in enumerate(payments):
        db.add(Transaction(
            id=f"xr_loan_{i}", account_id="acc_xr_cur", booking_date=day, value_date=day, amount=-amount,
            currency="SEK" if day in in_sek else "EUR", counterparty_name="Mortgage bank", counterparty_iban=_LOAN_IBAN,
            sepa_mandate_ref=None if day in by_hand else "MND-XR-OTHER" if day in second_mandate else "MND-XR-LOAN",
            is_internal_transfer=False,
        ))
    await db.commit()


def _at(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 12, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))


async def _readers(client: AsyncClient, db: AsyncSession, today: date) -> tuple[list[tuple[str, float]], float, float]:
    """Safe to spend's bills (date, amount), the forecast's projected balance, the copilot's bills total."""
    invalidate_recurring_cache()
    safe = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    forecast = (await client.get("/api/v1/dashboard/forecast")).json()
    month_end = date(today.year + today.month // 12, today.month % 12 + 1, 1)
    query = AssistantQuery(intent="upcoming_bills", date_from=today.replace(day=1),
                           date_to=date.fromordinal(month_end.toordinal() - 1), period_label="custom")
    answer = await assistant.execute_query(db, query, source="test")
    value = answer.value.amount if isinstance(answer.value, Money) else answer.value
    bills = [(b["expected_date"], b["amount"]) for b in safe["bills"]]
    return bills, float(forecast["projected_balance"]), float(value)


@pytest.mark.parametrize(
    ("extra_day", "today"),
    [(date(2026, 6, 3), date(2026, 6, 5)), (date(2026, 6, 20), date(2026, 6, 25))],
    ids=["extra-early-in-the-month", "extra-a-week-before-the-day"],
)
async def test_an_extra_repayment_keeps_the_months_instalment(
    client: AsyncClient, db_session: AsyncSession, extra_day: date, today: date
) -> None:
    """500 on the 28th for twelve months, then 750 extra: June's 500 on the 28th is still set aside."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(extra_day, 750.0)])
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


async def test_an_extra_before_an_instalment_on_the_first_leaves_it_owed(db_session: AsyncSession) -> None:
    """500 on the 1st, 750 extra on 24 June: on 2 July the 1 July instalment has not booked, and is owed."""
    today = date(2026, 7, 2)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in _monthly(1, date(2025, 7, 1), 12)] + [(date(2026, 6, 24), 750.0)])
        invalidate_recurring_cache()
        groups = await recurring_expenses.detect_recurring_expenses(db_session, reference=today, loan_payments=True)

    (loan,) = [g for g in groups if g.pays_a_loan]
    assert (loan.last_date, loan.next_expected_date) == (date(2026, 6, 1), date(2026, 7, 1))
    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal("500"), "EUR")


async def test_the_instalment_after_an_extra_steps_on_from_its_own_day(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An extra on 3 May and the instalment on 28 May: on 5 June the next is 28 June, as before."""
    today = date(2026, 6, 5)
    days = _monthly(28, date(2025, 6, 1), 12)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in days] + [(date(2026, 5, 3), 750.0)])
        bills, projected, _copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0)]
    assert projected == 2500.0


async def test_a_rate_reset_that_moved_the_day_earlier_is_the_new_instalment(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """1,000 on the 28th to 28 April, then 1,100 on 15 May and nothing on 28 May: in June 1,100 on the 15th."""
    today = date(2026, 6, 10)
    days = _monthly(28, date(2025, 5, 1), 12)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 1000.0) for d in days] + [(date(2026, 5, 15), 1100.0)])
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-15", 1100.0)]
    assert projected == 1900.0
    assert copilot == 1100.0


async def test_before_the_old_day_passes_a_reset_reads_as_an_extra(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """On 20 May the 15 May payment may be an extra: the 28 May instalment stays set aside (the safe side)."""
    today = date(2026, 5, 20)
    days = _monthly(28, date(2025, 5, 1), 12)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 1000.0) for d in days] + [(date(2026, 5, 15), 1100.0)])
        bills, _projected, _copilot = await _readers(client, db_session, today)

    assert bills == [("2026-05-28", 1000.0)]


# #2924 — the cases the #2904 rule still missed.


@pytest.mark.parametrize(
    ("extras", "today"),
    [
        ([date(2026, 6, 25)], date(2026, 6, 26)),
        ([date(2026, 6, 24)], date(2026, 6, 27)),
        ([date(2026, 6, 3), date(2026, 6, 25)], date(2026, 6, 26)),
    ],
    ids=["three-days-before", "four-days-before", "one-early-and-one-near-the-day"],
)
async def test_an_extra_up_to_four_days_before_the_day_keeps_the_instalment(
    client: AsyncClient, db_session: AsyncSession, extras: list[date], today: date
) -> None:
    """500 on the 28th, 750 extra four days or less before 28 June: June's 500 is still set aside."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(d, 750.0) for d in extras])
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


async def test_an_extra_on_a_loan_with_no_firm_day_keeps_the_instalment(db_session: AsyncSession) -> None:
    """Instalments on the 26th to the 2nd, last on 30 May; 750 extra on 6 June: 500 is owed on 30 June."""
    days = [date(2025, 6, 27), date(2025, 7, 30), date(2025, 9, 1), date(2025, 9, 28), date(2025, 10, 31),
            date(2025, 11, 26), date(2026, 1, 2), date(2026, 1, 29), date(2026, 3, 1), date(2026, 3, 27),
            date(2026, 4, 29), date(2026, 5, 30)]
    today = date(2026, 6, 10)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in days] + [(date(2026, 6, 6), 750.0)])
        invalidate_recurring_cache()
        groups = await recurring_expenses.detect_recurring_expenses(db_session, reference=today, loan_payments=True)

    (loan,) = [g for g in groups if g.pays_a_loan]
    assert (loan.last_date, loan.next_expected_date) == (date(2026, 5, 30), date(2026, 6, 30))
    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal("500"), "EUR")


@pytest.mark.parametrize(
    ("paid", "today", "next_bill"),
    [
        (date(2026, 6, 22), date(2026, 6, 25), ("2026-07-22", 500.0)),
        (date(2026, 6, 22), date(2026, 7, 2), ("2026-07-22", 500.0)),
        (date(2026, 6, 15), date(2026, 6, 20), ("2026-07-15", 500.0)),
        (date(2026, 6, 15), date(2026, 7, 1), ("2026-07-15", 500.0)),
    ],
    ids=["six-days-early", "six-days-early-next-month", "day-moved-to-the-15th", "day-moved-next-month"],
)
async def test_an_early_instalment_at_its_price_is_not_set_aside_again(
    db_session: AsyncSession, paid: date, today: date, next_bill: tuple[str, float]
) -> None:
    """500 on the 28th, then 500 on 22 or 15 June and nothing on 28 June: that was June's instalment."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(paid, 500.0)])
        invalidate_recurring_cache()
        groups = await recurring_expenses.detect_recurring_expenses(db_session, reference=today, loan_payments=True)

    (loan,) = [g for g in groups if g.pays_a_loan]
    assert (loan.last_date, loan.next_expected_date.isoformat()) == (paid, next_bill[0])
    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal("500"), "EUR")


@pytest.mark.parametrize(
    ("extra_day", "today"),
    [(date(2026, 6, 20), date(2026, 6, 22)), (date(2026, 6, 14), date(2026, 6, 16))],
    ids=["a-week-before", "two-weeks-before"],
)
async def test_an_extra_at_the_instalments_price_paid_by_hand_keeps_the_instalment(
    client: AsyncClient, db_session: AsyncSession, extra_day: date, today: date
) -> None:
    """500 on the 28th by its mandate, then 500 extra by hand: June's 500 on the 28th is still set aside."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(
            db_session,
            [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(extra_day, 500.0)],
            by_hand=(extra_day,),
        )
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


# #2924 — the boundary days: four and five days before the due day, a day moved by one, the first
# half of the step, and a loan with no firm day. Each case sets the instalment aside exactly once.


async def _loan(
    db: AsyncSession, today: date, payments: list[tuple[date, float]], by_hand: tuple[date, ...] = ()
) -> recurring_expenses.RecurringExpenseGroup:
    """The loan the detector reads on ``today`` from ``payments`` (see `_ledger`)."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db, payments, by_hand=by_hand)
        invalidate_recurring_cache()
        groups = await recurring_expenses.detect_recurring_expenses(db, reference=today, loan_payments=True)
    (loan,) = [g for g in groups if g.pays_a_loan]
    return loan


@pytest.mark.parametrize(
    ("extra_day", "today"),
    [(date(2026, 6, 23), date(2026, 6, 24)), (date(2026, 6, 27), date(2026, 6, 27))],
    ids=["five-days-before", "the-day-before"],
)
async def test_an_extra_off_the_price_five_days_or_one_day_before_keeps_the_instalment(
    client: AsyncClient, db_session: AsyncSession, extra_day: date, today: date
) -> None:
    """500 on the 28th, 750 extra five days or one day before 28 June: June's 500 is still set aside."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(extra_day, 750.0)])
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


async def test_at_its_price_by_hand_five_days_before_is_an_extra(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """500 on the 28th by its mandate, 500 by hand on 23 June: an extra, so June's 500 stays set aside."""
    today = date(2026, 6, 24)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(
            db_session,
            [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(date(2026, 6, 23), 500.0)],
            by_hand=(date(2026, 6, 23),),
        )
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


async def test_at_its_price_by_hand_four_days_before_is_the_instalment(db_session: AsyncSession) -> None:
    """500 on the 28th by its mandate, 500 by hand on 24 June: June's instalment, not set aside again."""
    loan = await _loan(
        db_session,
        date(2026, 6, 25),
        [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(date(2026, 6, 24), 500.0)],
        by_hand=(date(2026, 6, 24),),
    )

    assert (loan.last_date, loan.next_expected_date) == (date(2026, 6, 24), date(2026, 7, 24))
    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal("500"), "EUR")


@pytest.mark.parametrize(
    ("paid", "today", "next_day"),
    [
        (date(2026, 7, 27), date(2026, 7, 27), date(2026, 8, 27)),
        (date(2026, 7, 27), date(2026, 8, 3), date(2026, 8, 27)),
        (date(2026, 7, 29), date(2026, 7, 29), date(2026, 8, 28)),
    ],
    ids=["one-day-early", "one-day-early-a-week-on", "one-day-late-keeps-the-plans-day"],
)
async def test_an_instalment_moved_by_one_day_is_set_aside_once(
    client: AsyncClient, db_session: AsyncSession, paid: date, today: date, next_day: date
) -> None:
    """500 on the 28th, then July's 500 on Monday 27 or Wednesday 29 July: nothing left for 28 July. A day
    late keeps the plan's day (the earlier of the two), a day early moves it."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in _monthly(28, date(2025, 7, 1), 12)] + [(paid, 500.0)])
        bills, _projected, _copilot = await _readers(client, db_session, today)
        invalidate_recurring_cache()
        groups = await recurring_expenses.detect_recurring_expenses(db_session, reference=today, loan_payments=True)

    (loan,) = [g for g in groups if g.pays_a_loan]
    assert (loan.last_date, loan.next_expected_date) == (paid, next_day)
    assert ("2026-07-28", 500.0) not in bills


async def test_at_its_price_by_its_mandate_in_the_first_half_of_the_step_is_an_extra(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """500 on the 28th, 500 by the same mandate on 5 June (eight days on): an extra, June's 500 stays."""
    today = date(2026, 6, 6)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(date(2026, 6, 5), 500.0)])
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


_NO_FIRM_DAY = [date(2025, 6, 27), date(2025, 7, 30), date(2025, 9, 1), date(2025, 9, 28), date(2025, 10, 31),
                date(2025, 11, 26), date(2026, 1, 2), date(2026, 1, 29), date(2026, 3, 1), date(2026, 3, 27),
                date(2026, 4, 29), date(2026, 5, 30)]


@pytest.mark.parametrize(
    ("extra_day", "today"),
    [(date(2026, 6, 25), date(2026, 6, 26)), (date(2026, 6, 26), date(2026, 6, 27))],
    ids=["five-days-before", "four-days-before"],
)
async def test_an_extra_near_the_day_on_a_loan_with_no_firm_day_keeps_the_instalment(
    db_session: AsyncSession, extra_day: date, today: date
) -> None:
    """No firm day, last 500 on 30 May; 750 extra five or four days before 30 June: 500 is owed then."""
    loan = await _loan(db_session, today, [(d, 500.0) for d in _NO_FIRM_DAY] + [(extra_day, 750.0)])

    assert (loan.last_date, loan.next_expected_date) == (date(2026, 5, 30), date(2026, 6, 30))
    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal("500"), "EUR")


@pytest.mark.parametrize(
    "paid",
    [date(2026, 6, 22), date(2026, 6, 25), date(2026, 6, 26)],
    ids=["eight-days-early", "five-days-early", "four-days-early"],
)
async def test_an_early_instalment_on_a_loan_with_no_firm_day_is_not_set_aside_again(
    db_session: AsyncSession, paid: date
) -> None:
    """No firm day, last 500 on 30 May; 500 by its mandate before 30 June: June's, set aside once."""
    loan = await _loan(db_session, date(2026, 6, 27), [(d, 500.0) for d in _NO_FIRM_DAY] + [(paid, 500.0)])

    assert (loan.last_date, loan.next_expected_date) == (paid, paid.replace(month=7))
    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal("500"), "EUR")


@pytest.mark.parametrize(
    ("extras", "today"),
    [
        ([(date(2026, 6, 3), 500.0), (date(2026, 6, 10), 500.0)], date(2026, 6, 12)),
        ([(date(2026, 6, 3), 500.0), (date(2026, 6, 10), 750.0)], date(2026, 6, 12)),
        ([(date(2026, 6, 10), 500.0), (date(2026, 6, 20), 500.0)], date(2026, 6, 22)),
        ([(date(2026, 6, 3), 750.0), (date(2026, 6, 3), 750.0)], date(2026, 6, 4)),
        ([(date(2026, 6, 10), 750.0), (date(2026, 6, 10), 300.0)], date(2026, 6, 11)),
    ],
    ids=["at-the-price-then-at-it", "at-the-price-then-off-it", "at-the-price-late-in-the-step",
         "two-on-one-day", "two-on-one-day-apart-in-price"],
)
async def test_two_extras_in_one_step_keep_the_instalment(
    client: AsyncClient, db_session: AsyncSession, extras: list[tuple[date, float]], today: date
) -> None:
    """500 on the 28th by its mandate, then two extras by hand before 28 June: neither is a plan payment
    to count from, so June's 500 on the 28th is still set aside."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(
            db_session,
            [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + extras,
            by_hand=tuple(day for day, _ in extras),
        )
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


@pytest.mark.parametrize("all_by_hand", [False, True], ids=["by-hand", "no-mandate-on-the-loan"])
async def test_an_extra_on_the_friday_before_a_sunday_due_day_keeps_the_instalment(
    client: AsyncClient, db_session: AsyncSession, all_by_hand: bool
) -> None:
    """500 on the 28th, 750 extra by hand on Friday 26 June, the working day before Sunday 28 June:
    June's 500 is still set aside, also on a loan paid by hand every month."""
    today = date(2026, 6, 26)
    days = _monthly(28, date(2025, 6, 1), 12)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(
            db_session,
            [(d, 500.0) for d in days] + [(date(2026, 6, 26), 750.0)],
            by_hand=(date(2026, 6, 26), *(days if all_by_hand else ())),
        )
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


async def test_a_rate_reset_by_the_mandate_on_the_plans_day_is_the_new_instalment(db_session: AsyncSession) -> None:
    """500 on the 28th, then 550 by the same mandate on 28 May: May's instalment at its new price."""
    loan = await _loan(db_session, date(2026, 6, 2), [(d, 500.0) for d in _monthly(28, date(2025, 5, 1), 12)]
                       + [(date(2026, 5, 28), 550.0)])

    assert (loan.last_date, loan.next_expected_date) == (date(2026, 5, 28), date(2026, 6, 28))
    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal("550"), "EUR")


@pytest.mark.parametrize(
    ("paid", "last"),
    [(date(2026, 6, 12), date(2026, 5, 28)), (date(2026, 6, 13), date(2026, 6, 13))],
    ids=["first-half-of-the-step", "second-half-of-the-step"],
)
async def test_at_its_price_by_its_mandate_the_half_step_decides(
    db_session: AsyncSession, paid: date, last: date
) -> None:
    """500 on the 28th, 500 by the same mandate on 12 June (an extra) or 13 June (June's instalment)."""
    loan = await _loan(db_session, date(2026, 6, 14), [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)]
                       + [(paid, 500.0)])

    assert loan.last_date == last


@pytest.mark.parametrize("second", [500.0, 750.0], ids=["second-at-the-price", "second-off-the-price"])
async def test_two_extras_on_a_loan_with_no_firm_day_keep_the_instalment(
    db_session: AsyncSession, second: float
) -> None:
    """No firm day, last 500 on 30 May; 500 by hand on 3 June, a second extra on 10 June: 500 is owed on
    30 June, counted from 30 May, not from the first extra."""
    extras = [(date(2026, 6, 3), 500.0), (date(2026, 6, 10), second)]
    loan = await _loan(
        db_session, date(2026, 6, 12), [(d, 500.0) for d in _NO_FIRM_DAY] + extras, by_hand=(date(2026, 6, 3), date(2026, 6, 10))
    )

    assert (loan.last_date, loan.next_expected_date) == (date(2026, 5, 30), date(2026, 6, 30))
    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal("500"), "EUR")


@pytest.mark.parametrize(
    ("amount", "price"), [(500.0, "500"), (550.0, "550")], ids=["the-instalment", "a-rate-reset"]
)
async def test_by_the_mandate_on_the_friday_before_a_sunday_due_day_is_the_instalment(
    db_session: AsyncSession, amount: float, price: str
) -> None:
    """500 on the 28th, an extra of 500 by hand on 3 June, then June's instalment by the mandate on
    Friday 26 June, at its price or a new one: July's is due on the 28th, at that price."""
    loan = await _loan(
        db_session,
        date(2026, 6, 27),
        [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(date(2026, 6, 3), 500.0), (date(2026, 6, 26), amount)],
        by_hand=(date(2026, 6, 3),),
    )

    assert (loan.last_date, loan.next_expected_date) == (date(2026, 6, 26), date(2026, 7, 28))
    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal(price), "EUR")


@pytest.mark.parametrize(
    "extras",
    [
        [(date(2026, 6, 26), 750.0), (date(2026, 6, 26), 750.0)],
        [(date(2026, 6, 26), 750.0), (date(2026, 6, 26), 300.0)],
        [(date(2026, 6, 26), 750.0), (date(2026, 6, 27), 100.0)],
    ],
    ids=["two-on-the-friday", "two-on-the-friday-apart-in-price", "the-friday-and-the-saturday"],
)
async def test_two_extras_on_the_weekend_moved_day_keep_the_instalment(
    client: AsyncClient, db_session: AsyncSession, extras: list[tuple[date, float]]
) -> None:
    """500 on the 28th, two extras by hand on Friday 26 June (or the Saturday after): June's 500 is
    still set aside on Sunday 28 June."""
    today = date(2026, 6, 27)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(
            db_session,
            [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + extras,
            by_hand=tuple(day for day, _ in extras),
        )
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0)]
    assert copilot == 500.0


@pytest.mark.parametrize(
    ("extra", "paid"),
    [((date(2026, 6, 26), 750.0), date(2026, 6, 29)), ((date(2026, 6, 3), 500.0), date(2026, 6, 28))],
    ids=["off-the-price-on-the-friday", "at-the-price-early-in-the-month"],
)
async def test_an_extra_then_the_instalment_by_the_mandate_steps_on_from_the_instalment(
    db_session: AsyncSession, extra: tuple[date, float], paid: date
) -> None:
    """500 on the 28th, an extra by hand, then June's 500 by the mandate (on Monday 29 June when the
    28th is a Sunday): July's 500 is due on the 28th, not on the extra's day or at its price."""
    loan = await _loan(
        db_session,
        date(2026, 6, 30),
        [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [extra, (paid, 500.0)],
        by_hand=(extra[0],),
    )

    assert (loan.last_date, loan.next_expected_date) == (paid, date(2026, 7, 28))
    assert not loan.instalment_rose
    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal("500"), "EUR")


async def test_two_extras_after_the_day_moved_keep_the_instalment(db_session: AsyncSession) -> None:
    """500 on the 28th, then on the 15th from April; 500 by hand on 3 June and 750 on 10 June: June's
    500 is owed on the 15th."""
    days = [*_monthly(28, date(2025, 4, 1), 12), date(2026, 4, 15), date(2026, 5, 15)]
    extras = [(date(2026, 6, 3), 500.0), (date(2026, 6, 10), 750.0)]
    loan = await _loan(
        db_session, date(2026, 6, 12), [(d, 500.0) for d in days] + extras, by_hand=(date(2026, 6, 3), date(2026, 6, 10))
    )

    assert (loan.last_date, loan.next_expected_date) == (date(2026, 5, 15), date(2026, 6, 15))


@pytest.mark.parametrize(
    ("extras", "today"),
    [
        ([(date(2026, 6, 20), 750.0, True), (date(2026, 6, 28), 500.0, False), (date(2026, 7, 10), 750.0, True)],
         date(2026, 7, 12)),
        ([(date(2026, 6, 20), 750.0, True), (date(2026, 6, 28), 500.0, False), (date(2026, 7, 10), 750.0, True)],
         date(2026, 7, 27)),
        ([(date(2026, 6, 26), 750.0, True), (date(2026, 6, 29), 500.0, False), (date(2026, 7, 3), 200.0, True)],
         date(2026, 7, 20)),
    ],
    ids=["an-extra-before-and-after-the-instalment", "the-same-late-in-the-month", "the-friday-extra-then-monday"],
)
async def test_the_next_instalment_after_extras_on_both_sides_is_set_aside(
    client: AsyncClient, db_session: AsyncSession, extras: list[tuple[date, float, bool]], today: date
) -> None:
    """500 on the 28th; June's 500 by the mandate between extras by hand: July's 500 on the 28th is set
    aside, read from June's instalment, not from the extras around it."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(
            db_session,
            [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(d, a) for d, a, _ in extras],
            by_hand=tuple(d for d, _, hand in extras if hand),
        )
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-07-28", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


@pytest.mark.parametrize(
    ("extra", "today"),
    [((date(2026, 6, 3), 750.0), date(2026, 6, 5)), ((date(2026, 6, 20), 750.0), date(2026, 6, 20))],
    ids=["extra-early-in-june", "extra-late-in-june"],
)
async def test_an_early_instalment_by_hand_then_a_late_extra_sets_the_next_aside(
    client: AsyncClient, db_session: AsyncSession, extra: tuple[date, float], today: date
) -> None:
    """500 on the 28th, all by hand; May's 500 on 22 May, six days early, then 750 by hand in June after
    28 May: that is the extra, not May's late instalment, so June's 500 is set aside on the 22nd."""
    days = _monthly(28, date(2025, 6, 1), 11)
    payments = [(d, 500.0) for d in days] + [(date(2026, 5, 22), 500.0), extra]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-22", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


async def test_after_an_early_instalment_by_hand_the_plans_day_comes_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """All by hand, 500 on the 28th; 500 on 10 June 2027 (June's, early), 750 on Tuesday 29 June (the
    extra), July's 500 on the 28th: August's 500 is set aside on the 28th."""
    today = date(2027, 8, 5)
    payments = [(d, 500.0) for d in _monthly(28, date(2026, 6, 1), 12)] + [
        (date(2027, 6, 10), 500.0), (date(2027, 6, 29), 750.0), (date(2027, 7, 28), 500.0)
    ]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2027-08-28", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


@pytest.mark.parametrize("today", [date(2026, 8, 4), date(2026, 8, 20)], ids=["the-day-after", "later-in-august"])
async def test_an_instalment_on_the_monday_after_a_weekend_day_leaves_nothing_owed(
    client: AsyncClient, db_session: AsyncSession, today: date
) -> None:
    """All by hand, 500 on the 1st; July's on Monday 29 June, August's on Monday 3 August (the 1st is a
    Saturday): nothing more is owed in August; the plan's day is not read from one early payment."""
    payments = [(d, 500.0) for d in _monthly(1, date(2025, 6, 1), 12)] + [
        (date(2026, 6, 1), 500.0), (date(2026, 6, 29), 500.0), (date(2026, 8, 3), 500.0)
    ]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == []
    assert copilot == 0.0


async def test_an_extra_and_one_late_instalment_make_no_loan_of_their_own(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """500 on the 28th, 750 by hand on 3 June, June's 500 by the mandate on 2 July: no bill on another
    day than the plan's 28th (a reading of two payments set aside 625 on 3 July)."""
    today = date(2026, 7, 3)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(
            db_session,
            [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(date(2026, 6, 3), 750.0), (date(2026, 7, 2), 500.0)],
            by_hand=(date(2026, 6, 3),),
        )
        bills, _projected, _copilot = await _readers(client, db_session, today)

    assert bills and all(day.endswith("-28") and amount == 500.0 for day, amount in bills)


@pytest.mark.parametrize(
    ("today", "bills_then"),
    [(date(2026, 3, 2), [("2026-03-01", 500.0)]), (date(2026, 3, 9), [("2026-03-16", 500.0)])],
    ids=["the-day-after-the-1st", "a-quarter-step-on"],
)
async def test_a_payment_half_a_month_late_skips_no_month(
    client: AsyncClient, db_session: AsyncSession, today: date, bills_then: list[tuple[str, float]]
) -> None:
    """500 on the 1st by its mandate, February's paid on 16 February, 15 days late: March's 500 is set
    aside, not skipped to April: on the plan's 1st while that is less than a quarter of a step overdue
    (#2953: it may be late again), then on the 16th, as the day that moved."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in _monthly(1, date(2025, 2, 1), 12)] + [(date(2026, 2, 16), 500.0)])
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == bills_then
    assert copilot == 500.0


@pytest.mark.parametrize(
    ("today", "due"),
    [(date(2026, 10, 2), date(2026, 10, 1)), (date(2026, 10, 24), date(2026, 10, 20))],
    ids=["the-day-after-the-1st", "a-quarter-step-on"],
)
async def test_a_quarterly_payment_paid_late_skips_no_quarter(db_session: AsyncSession, today: date, due: date) -> None:
    """1,500 a quarter on the 1st by its mandate, July's paid on 20 July: October's is due, on the plan's 1st
    while that is less than a quarter of a step overdue (#2953), then on the 20th."""
    days = [date(2024 + (m - 1) // 12, (m - 1) % 12 + 1, 1) for m in range(1, 31, 3)]
    loan = await _loan(db_session, today, [(d, 1500.0) for d in days] + [(date(2026, 7, 20), 1500.0)])

    assert (loan.last_date, loan.next_expected_date) == (date(2026, 7, 20), due)


@pytest.mark.parametrize(
    ("today", "bills_then"),
    [
        (date(2026, 3, 10), [("2026-03-15", 500.0)]),
        (date(2026, 4, 16), [("2026-04-01", 500.0)]),
        (date(2026, 4, 25), [("2026-04-01", 500.0)]),
    ],
    ids=["before-the-next-day", "two-missed-after-the-late-one", "later-still"],
)
async def test_missed_instalments_after_a_late_one_stay_set_aside(
    client: AsyncClient, db_session: AsyncSession, today: date, bills_then: list[tuple[str, float]]
) -> None:
    """500 on the 15th by its mandate, February's paid late on 1 March, then nothing: March's 500 is set
    aside on the plan's 15th while that day is to come; once it has passed unpaid, the instalment stays
    set aside as the day that moved reads it (1 April), never nothing."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in _monthly(15, date(2025, 2, 1), 12)] + [(date(2026, 3, 1), 500.0)])
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == bills_then
    assert copilot == 500.0


async def test_a_lapsed_step_after_two_extras_is_set_aside(client: AsyncClient, db_session: AsyncSession) -> None:
    """500 on the 15th by its mandate, last on 15 January; 500 by hand on 26 January, 750 on 3 February,
    and February's 15th lapses unpaid: on 23 February the 500 at the price took its place, so 26
    February is set aside, not nothing until 3 March after the newer extra."""
    today = date(2026, 2, 23)
    payments = [(d, 500.0) for d in _monthly(15, date(2025, 2, 1), 12)] + [
        (date(2026, 1, 26), 500.0), (date(2026, 2, 3), 750.0)
    ]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=(date(2026, 1, 26), date(2026, 2, 3)))
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-02-26", 500.0)]
    assert copilot == 500.0


async def test_a_lapsed_step_after_a_weekend_move_keeps_the_month_end(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """All by hand on the 30th; April's paid on 9 May, May's (Saturday 30 May) on Monday 1 June, then
    nothing: on 17 June the 30th is still the day, so 500 is set aside for 30 June, not for 1 July."""
    today = date(2026, 6, 17)
    days = [date(2025 + (3 + k) // 12, (3 + k) % 12 + 1, 1) for k in range(12)]  # April 2025 to March 2026
    last_days = [(d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1) for d in days]
    month_ends = [d.replace(day=min(30, d.day)) for d in last_days]  # 28 February 2026
    payments = [(d, 500.0) for d in month_ends] + [
        (date(2026, 5, 9), 500.0), (date(2026, 6, 1), 500.0)
    ]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-30", 500.0)]
    assert copilot == 500.0


async def test_extras_in_the_history_leave_the_plans_day(client: AsyncClient, db_session: AsyncSession) -> None:
    """By the mandate on the 30th; 750 by hand on 15 March and 15 April, April's collected on 9 May,
    May's (Saturday 30 May) on Monday 1 June: the 30th is still the day, so 30 June is set aside."""
    today = date(2026, 6, 5)
    days = [date(2025 + (3 + k) // 12, (3 + k) % 12 + 1, 1) for k in range(12)]  # April 2025 to March 2026
    last_days = [(d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1) for d in days]
    extras = [(date(2026, 3, 15), 750.0), (date(2026, 4, 15), 750.0)]
    payments = [(d.replace(day=min(30, d.day)), 500.0) for d in last_days] + extras + [
        (date(2026, 5, 9), 500.0), (date(2026, 6, 1), 500.0)
    ]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in extras))
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-30", 500.0)]
    assert copilot == 500.0


async def test_a_loan_unpaid_since_a_weekend_month_end_stays_set_aside(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """By the mandate on the 31st, a weekend's due paid on the Monday after; 750 by hand on 18 February,
    February's (Saturday 28 February) on Monday 2 March, then nothing: on 1 May the missed instalments
    are still set aside, as main sets them aside, not read as a stopped loan a day sooner."""
    today = date(2026, 5, 1)
    days = [date(2025 + (1 + k) // 12, (1 + k) % 12 + 1, 1) for k in range(12)]  # February 2025 to January 2026
    month_ends = [(d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1) for d in days]
    paid = [d + timedelta(days={5: 2, 6: 1}.get(d.weekday(), 0)) for d in month_ends]
    payments = [(d, 500.0) for d in paid] + [(date(2026, 2, 18), 750.0), (date(2026, 3, 2), 500.0)]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=(date(2026, 2, 18),))
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-04-01", 500.0), ("2026-05-01", 500.0)]
    assert copilot == 1000.0


@pytest.mark.parametrize(
    "extras",
    [
        ((date(2025, 10, 10), 800.0), (date(2026, 2, 10), 800.0)),
        ((date(2025, 10, 10), 1000.0), (date(2026, 2, 10), 1000.0)),
        ((date(2025, 8, 10), 800.0), (date(2026, 6, 3), 800.0)),
        ((date(2026, 2, 10), 800.0),),
    ],
    ids=["two-of-800", "two-of-1000", "800-earlier-and-800-now", "one-extra"],
)
async def test_large_extras_do_not_hide_the_loan(
    client: AsyncClient, db_session: AsyncSession, extras: tuple[tuple[date, float], ...]
) -> None:
    """#2952: 500 on the 28th for a year and two extras above one and a half instalments: the spread
    gate measured the extras too and the loan was detected nowhere. On 5 June June's 500 is set aside."""
    today = date(2026, 6, 5)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + list(extras))
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0)]
    assert projected == 2500.0
    assert copilot == 500.0


async def test_a_payment_without_a_base_figure_is_withheld_while_due(db_session: AsyncSession) -> None:
    """#2954: 500 on the 28th, March's booked in kronor with no figure in the base, then 750 by hand on
    Friday 26 June before Sunday 28 June. With no price, the 750 passed as June's instalment and June
    was set aside nowhere; the price is read from the payments that have a figure, so it is an extra
    and June stays due (withheld, as a loan with a payment it cannot price)."""
    payments = [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(date(2026, 6, 26), 750.0)]
    today = date(2026, 6, 27)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=(date(2026, 6, 26),), in_sek=(date(2026, 3, 28),))
        invalidate_recurring_cache()
        groups = await recurring_expenses.detect_recurring_expenses(db_session, reference=today, loan_payments=True)

    (loan,) = [g for g in groups if g.pays_a_loan]
    assert (loan.last_date, loan.next_expected_date) == (date(2026, 5, 28), date(2026, 6, 28))
    assert recurring_expenses.projected_bill(loan, has_profile=False) is None
    assert [day for _bill, day in recurring_expenses.bills_due(loan, today=today, until=date(2026, 6, 30))] == [
        date(2026, 6, 28)
    ]


@pytest.mark.parametrize("today", [date(2026, 7, 11), date(2026, 7, 20)], ids=["the-day-after", "a-week-before"])
async def test_an_early_payment_then_a_late_one_leaves_the_next_instalment_set_aside(
    client: AsyncClient, db_session: AsyncSession, today: date
) -> None:
    """#2962: by hand on the 28th, then 500 on 3 June and 500 on 10 July. Either 3 June paid June early and
    10 July is an extra, or 3 June was an extra and 10 July June's late: July's 28th is owed in the second
    reading, so it is set aside (the next read 10 August, and nothing was set aside in July)."""
    payments = [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [
        (date(2026, 6, 3), 500.0), (date(2026, 7, 10), 500.0)
    ]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-07-28", 500.0)]
    assert copilot == 500.0


@pytest.mark.parametrize(
    ("late", "today", "bills_then"),
    [
        ((date(2026, 7, 6), date(2026, 8, 4)), date(2026, 8, 5), [("2026-08-28", 500.0)]),
        ((date(2026, 7, 14),), date(2026, 7, 15), [("2026-07-28", 500.0)]),
        ((date(2026, 7, 15),), date(2026, 7, 25), [("2026-07-28", 500.0)]),
    ],
    ids=["two-late-in-a-row", "half-a-month-late", "half-a-month-late-and-a-day"],
)
async def test_a_late_instalment_keeps_the_plans_day(
    client: AsyncClient,
    db_session: AsyncSession,
    late: tuple[date, ...],
    today: date,
    bills_then: list[tuple[str, float]],
) -> None:
    """#2962: by hand on the 28th to 28 May, then June's paid late (and July's late too). The data cannot
    tell a late payment from a day that moved; the safe side sets the next 28th aside, where the day
    that moved (the 4th, the 14th) set aside nothing for it."""
    payments = [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(d, 500.0) for d in late]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == bills_then
    assert copilot == 500.0


async def test_the_third_late_payment_in_a_row_is_read_as_before(db_session: AsyncSession) -> None:
    """#2962: on the 28th, then 6 July, 4 August and 2 September: two late in a row are read on the due
    day they paid; the third is not (two of the last six bookings left the 28th), and as the newest
    payment less than half a step late on a firm day it keeps the 28th: the next is 28 September, no
    later than the 2 October read before."""
    payments = [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [
        (date(2026, 7, 6), 500.0), (date(2026, 8, 4), 500.0), (date(2026, 9, 2), 500.0)
    ]
    loan = await _loan(db_session, date(2026, 9, 3), payments)

    assert (loan.last_date, loan.next_expected_date) == (date(2026, 9, 2), date(2026, 9, 28))


async def test_a_quarterly_payment_paid_half_a_quarter_late_keeps_the_next_quarter(db_session: AsyncSession) -> None:
    """#2962: quarterly on the 15th by its mandate, July's paid on 28 August, 44 days late: October's 15th
    is set aside (it read 28 November)."""
    days = [date(2024 + (m - 1) // 12, (m - 1) % 12 + 1, 15) for m in range(4, 29, 3)]  # April 2024 to April 2026
    payments = [(d, 1500.0) for d in days] + [(date(2026, 8, 28), 1500.0)]
    loan = await _loan(db_session, date(2026, 8, 29), payments)

    assert (loan.last_date, loan.next_expected_date) == (date(2026, 8, 28), date(2026, 10, 15))


@pytest.mark.parametrize(
    ("day", "payments", "today", "reading"),
    [
        (15, [(date(2026, 3, 2), 500.0)], date(2026, 3, 3), (date(2026, 3, 2), date(2026, 3, 15))),
        (1, [(date(2026, 4, 16), 500.0), (date(2026, 5, 1), 500.0)], date(2026, 5, 2), (date(2026, 4, 16), date(2026, 5, 16))),
    ],
    ids=["half-a-month-late-on-the-15th", "late-then-on-time-stays-as-before"],
)
async def test_a_late_payment_is_set_aside_no_later_than_before(
    db_session: AsyncSession, day: int, payments: list[tuple[date, float]], today: date, reading: tuple[date, date]
) -> None:
    """#2962: on the 15th by its mandate, February's paid on 2 March: 15 March is owed (2 April was read).
    On the 1st, April's paid on 16 April and May's on 1 May: read on its due day the next would be
    1 June, later than the 16 May read before, so 16 May stays (the safe side; the data cannot tell a
    day that moved to the 16th and an extra on the 1st)."""
    first = date(2025, 4, 1) if day == 1 else date(2025, 2, 1)
    loan = await _loan(db_session, today, [(d, 500.0) for d in _monthly(day, first, 12)] + payments)

    assert (loan.last_date, loan.next_expected_date) == reading


async def test_an_unpriced_payment_keeps_a_withheld_instalment_due(db_session: AsyncSession) -> None:
    """Review of #2954: 1,000 on the 28th by the mandate (a weekend's on the Monday), July 2026 booked in
    kronor, September's paid on 30 September, October's 1,200 on its day and November's on 2 December.
    Held to the others' price, November's read as the plan's day moving to 2 January; read as before,
    the 28th: on 3 December 28 December stays due, withheld, as before."""
    days = [d + timedelta(days={5: 2, 6: 1}.get(d.weekday(), 0)) for d in _monthly(28, date(2025, 10, 1), 11)]
    payments = [(d, 1000.0) for d in days] + [
        (date(2026, 9, 30), 1000.0), (date(2026, 10, 28), 1200.0), (date(2026, 12, 2), 1200.0)
    ]
    today = date(2026, 12, 3)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, in_sek=(date(2026, 7, 28),))
        invalidate_recurring_cache()
        groups = await recurring_expenses.detect_recurring_expenses(db_session, reference=today, loan_payments=True)

    (loan,) = [g for g in groups if g.pays_a_loan]
    assert loan.next_expected_date == date(2026, 12, 28)
    assert recurring_expenses.projected_bill(loan, has_profile=False) is None


@pytest.mark.parametrize(
    ("payments", "today", "price"),
    [
        (
            [(date(2026, 1, 28), 100.0), (date(2026, 2, 28), 500.0), (date(2026, 3, 28), 500.0),
             (date(2026, 4, 10), 800.0), (date(2026, 4, 28), 500.0)],
            date(2026, 5, 2),
            "500",
        ),
        (
            [(date(2026, 1, 15), 900.0), (date(2026, 3, 1), 25.0), (date(2026, 4, 15), 900.0),
             (date(2026, 5, 20), 2000.0), (date(2026, 7, 15), 900.0)],
            date(2026, 8, 1),
            "900",
        ),
    ],
    ids=["five-payments-a-low-and-a-high", "quarterly-with-a-fee-and-an-extra"],
)
async def test_leaving_the_extras_out_never_raises_a_loans_spread(
    db_session: AsyncSession, payments: list[tuple[date, float]], today: date, price: str
) -> None:
    """Review of #2952: with five payments, leaving the high one out stopped the trim, so the low one
    counted and the spread rose past the check; the loan was detected nowhere. The spread is never
    above the one measured over every payment."""
    loan = await _loan(db_session, today, payments, by_hand=(date(2026, 4, 10), date(2026, 5, 20)))

    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal(price), "EUR")


async def test_a_new_price_after_an_early_instalment_is_set_aside(db_session: AsyncSession) -> None:
    """Review of #2962: 500 by hand on the 28th, then 500 on 3 June and 520 on 10 July. Read on its due
    day, 3 June stays the last payment and 28 July is set aside; at 520, the price the reading before
    read from 10 July, not the old 500."""
    payments = [(d, 500.0) for d in _monthly(28, date(2026, 1, 1), 5)] + [
        (date(2026, 6, 3), 500.0), (date(2026, 7, 10), 520.0)
    ]
    loan = await _loan(db_session, date(2026, 7, 11), payments, by_hand=tuple(d for d, _ in payments))

    assert loan.next_expected_date == date(2026, 7, 28)
    assert recurring_expenses.projected_bill(loan, has_profile=False) == Money(Decimal("520"), "EUR")


@pytest.mark.parametrize(
    ("history", "late", "by_hand", "today", "bills_then"),
    [
        (_monthly(28, date(2025, 6, 1), 12), [(date(2026, 6, 3), 500.0), (date(2026, 7, 2), 500.0)], True,
         date(2026, 7, 3), [("2026-07-28", 500.0)]),
        (_monthly(28, date(2025, 6, 1), 12), [(date(2026, 6, 3), 500.0), (date(2026, 7, 6), 500.0)], True,
         date(2026, 7, 7), [("2026-07-28", 500.0)]),
        (_monthly(28, date(2025, 6, 1), 12), [(date(2026, 6, 3), 750.0), (date(2026, 7, 2), 500.0)], False,
         date(2026, 7, 3), [("2026-07-28", 500.0)]),
        ([date(2026, m + 1, 1) - timedelta(days=1) for m in range(2, 12)] + [date(2026, 12, 31), date(2027, 1, 31)],
         [(date(2027, 2, 3), 500.0), (date(2027, 3, 5), 500.0)], True, date(2027, 3, 6), [("2027-03-31", 500.0)]),
    ],
    ids=["by-hand-then-2-july", "by-hand-then-6-july", "an-extra-then-junes-by-the-mandate", "on-the-months-last-day"],
)
async def test_a_late_instalment_beside_a_day_of_its_own_leaves_its_due_day_paid(
    client: AsyncClient,
    db_session: AsyncSession,
    history: list[date],
    late: list[tuple[date, float]],
    by_hand: bool,
    today: date,
    bills_then: list[tuple[str, float]],
) -> None:
    """#2962: a payment early in the month and a late instalment after it read as a bill of their own day,
    and the part on the plan's day still set its own due day aside (28 June and 28 July, 1,000): June was
    paid, early or late. Only the next instalment is set aside."""
    payments = [(d, 500.0) for d in history] + late
    hand = tuple(d for d, _ in payments) if by_hand else (late[0][0],)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=hand)
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == bills_then
    assert copilot == 500.0


@pytest.mark.parametrize(
    ("today", "bills_then"),
    [(date(2026, 9, 2), None), (date(2026, 10, 14), [("2026-10-15", 1500.0)])],
    ids=["after-the-window-lost-july-2025", "the-day-before-octobers"],
)
async def test_a_quarterly_loan_paid_early_and_late_by_hand_stays_detected(
    client: AsyncClient, db_session: AsyncSession, today: date, bills_then: list[tuple[str, float]] | None
) -> None:
    """#2962: quarterly on the 15th by hand, then 1,500 on 1 June and 20 July. Once the window held no
    quarter before them, the two halved its steps, and the loan was detected nowhere: on 14 October
    nothing was set aside for the 15th. In September the day the early payment came is set aside (the
    earlier of the readings)."""
    days = [date(2024 + (m - 1) // 12, (m - 1) % 12 + 1, 15) for m in range(4, 29, 3)]  # April 2024 to April 2026
    payments = [(d, 1500.0) for d in days] + [(date(2026, 6, 1), 1500.0), (date(2026, 7, 20), 1500.0)]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == bills_then if bills_then else [amount for _day, amount in bills] == [1500.0]
    assert copilot == 1500.0


@pytest.mark.parametrize("by_hand", [False, True], ids=["by-the-mandate", "by-hand"])
async def test_a_missed_instalment_beside_a_second_bill_of_its_own_day_stays_set_aside(
    client: AsyncClient, db_session: AsyncSession, by_hand: bool
) -> None:
    """Review of #2962: 500 on the 28th to 28 May and a second bill of 500 on the 3rd since September;
    28 June is missed. The 3rd's payments are that bill's, not the plan's late instalment: on 4 July
    28 June and 28 July are set aside."""
    payments = [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [
        (d, 500.0) for d in _monthly(3, date(2025, 9, 1), 11)
    ]
    today = date(2026, 7, 4)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments) if by_hand else ())
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-06-28", 500.0), ("2026-07-28", 500.0)]
    assert copilot == 1000.0


@pytest.mark.parametrize(
    ("payments", "today", "bills_then"),
    [
        ([(d, 500.0) for d in _monthly(28, date(2025, 1, 1), 12)]
         + [(d, 500.0) for d in (date(2025, 12, 3), date(2026, 1, 3), date(2026, 2, 3))],
         date(2026, 2, 6), [("2026-01-28", 500.0), ("2026-02-28", 500.0)]),
        ([(d, 500.0) for d in _monthly(15, date(2025, 5, 1), 12)]
         + [(d, 800.0) for d in (date(2026, 4, 25), date(2026, 5, 25))],
         date(2026, 5, 27), [("2026-05-15", 500.0)]),
    ],
    ids=["a-second-loan-since-before-the-miss", "a-second-loan-since-after-the-last"],
)
async def test_a_second_loans_payment_pays_no_missed_instalment(
    client: AsyncClient, db_session: AsyncSession, payments: list[tuple[date, float]], today: date,
    bills_then: list[tuple[str, float]],
) -> None:
    """Review of #2962: a loan by hand misses an instalment beside a second loan by its own mandate at the
    same lender. The second loan's payments are its own, so the missed instalment stays set aside."""
    first = [d for d, _ in payments if d.day in (15, 28)]
    second = tuple(d for d, _ in payments if d not in first)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(first), second_mandate=second)
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == bills_then
    assert copilot == sum(amount for _day, amount in bills_then)


@pytest.mark.parametrize(
    ("day", "second", "plan_by_hand", "today", "bills_then"),
    [
        (15, (date(2026, 4, 25), date(2026, 5, 25)), True, date(2026, 5, 27), [("2026-05-15", 500.0)]),
        (28, (date(2026, 1, 3), date(2026, 2, 3)), False, date(2026, 2, 6),
         [("2026-01-28", 500.0), ("2026-02-28", 500.0)]),
    ],
    ids=["both-by-hand", "the-plan-by-its-mandate"],
)
async def test_a_second_loan_by_hand_at_its_own_price_pays_no_missed_instalment(
    client: AsyncClient,
    db_session: AsyncSession,
    day: int,
    second: tuple[date, ...],
    plan_by_hand: bool,
    today: date,
    bills_then: list[tuple[str, float]],
) -> None:
    """Review of #2962: 500 on the plan's day, one missed, and a second loan of 800 by hand begun after
    the plan's last payment. A payment off the plan's price is no late instalment of it."""
    plan = _monthly(day, date(2025, 5, 1) if day == 15 else date(2025, 1, 1), 12)
    payments = [(d, 500.0) for d in plan] + [(d, 800.0) for d in second]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=second + (tuple(plan) if plan_by_hand else ()))
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert [(d, a) for d, a in bills if a == 500.0] == bills_then
    assert copilot >= sum(amount for _day, amount in bills_then)


async def test_a_smaller_second_series_pays_no_missed_instalment(client: AsyncClient, db_session: AsyncSession) -> None:
    """Review of #2962: 500 by hand on the 28th to 28 December, then 300 by hand on the 3rd of January,
    February and March, and 28 January missed: on 4 February 28 January and 28 February stay set aside."""
    payments = [(d, 500.0) for d in _monthly(28, date(2025, 1, 1), 12)] + [
        (d, 300.0) for d in _monthly(3, date(2026, 1, 1), 2)
    ]
    today = date(2026, 2, 4)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert [(d, a) for d, a in bills if a == 500.0] == [("2026-01-28", 500.0), ("2026-02-28", 500.0)]
    assert copilot >= 1000.0


@pytest.mark.parametrize(
    ("payments", "all_by_hand", "today", "bills_then"),
    [
        ([(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(date(2026, 6, 21), 500.0)], True,
         date(2026, 6, 22), [("2026-06-28", 500.0)]),
        ([(d, 1000.0) for d in _monthly(28, date(2025, 5, 1), 12)] + [(date(2026, 5, 25), 1100.0)], False,
         date(2026, 5, 26), [("2026-05-28", 1000.0)]),
        ([(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(date(2026, 6, 26), 550.0)], True,
         date(2026, 6, 27), [("2026-06-28", 500.0)]),
    ],
    ids=["at-its-price-by-hand-a-week-early", "a-reset-by-the-mandate-three-days-early", "a-reset-by-hand-on-the-friday"],
)
async def test_a_payment_the_data_cannot_tell_from_an_extra_keeps_the_instalment_due(
    client: AsyncClient,
    db_session: AsyncSession,
    payments: list[tuple[date, float]],
    all_by_hand: bool,
    today: date,
    bills_then: list[tuple[str, float]],
) -> None:
    """#2953: the instalment paid a week early by hand, a rate reset the mandate collected three days
    early, and one paid by hand on the Friday before a Sunday due day all look like an extra. The safe
    side keeps the instalment due: it may be set aside twice for up to a quarter of a step, never not at all."""
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments) if all_by_hand else ())
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == bills_then
    assert copilot == sum(amount for _day, amount in bills_then)


@pytest.mark.parametrize(
    ("then", "by_hand", "price"),
    [
        ((date(2026, 7, 3), 200.0), (date(2026, 6, 26), date(2026, 7, 3)), 550.0),
        ((date(2026, 7, 3), 500.0), (date(2026, 6, 26), date(2026, 7, 3)), 500.0),
        ((date(2026, 6, 29), 450.0), (date(2026, 6, 26),), 500.0),
    ],
    ids=["below-its-price-by-hand", "at-its-price-by-hand", "below-its-price-by-the-mandate"],
)
async def test_a_reset_read_as_an_extra_beside_an_instalment_below_its_price_sets_the_higher_aside(
    client: AsyncClient,
    db_session: AsyncSession,
    then: tuple[date, float],
    by_hand: tuple[date, ...],
    price: float,
) -> None:
    """#2953: 500 by the mandate on the 28th, then 550 by hand on Friday 26 June before Sunday 28 June and
    200 by hand on 3 July. The 550 reads as an extra and the 200 as June's late instalment, but the 550
    may have been the instalment after a rate reset: 28 July is set aside at 550, not at 500. An
    instalment at its price, or one the mandate collected (the price the lender asked), keeps the 500."""
    payments = [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(date(2026, 6, 26), 550.0), then]
    today = date(2026, 7, 4)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=by_hand)
        bills, projected, copilot = await _readers(client, db_session, today)

    assert bills == [("2026-07-28", price)]
    assert projected == 3000.0 - price
    assert copilot == price


@pytest.mark.parametrize(
    ("late", "by_hand", "today", "bills_then"),
    [
        ((date(2026, 7, 5),), False, date(2026, 7, 29), [("2026-07-28", 500.0)]),
        ((date(2026, 7, 5),), False, date(2026, 8, 1), [("2026-07-28", 500.0), ("2026-08-28", 500.0)]),
        ((date(2026, 7, 5),), False, date(2026, 8, 6), [("2026-08-05", 500.0)]),
        ((date(2026, 7, 5),), False, date(2026, 8, 4), [("2026-07-28", 500.0), ("2026-08-28", 500.0)]),
        ((date(2026, 7, 5),), False, date(2026, 8, 5), [("2026-08-05", 500.0)]),
        ((date(2026, 7, 13),), False, date(2026, 7, 30), [("2026-07-28", 500.0)]),
        ((date(2026, 7, 15),), False, date(2026, 7, 16), [("2026-07-28", 500.0)]),
        ((date(2026, 7, 15),), False, date(2026, 7, 29), [("2026-07-28", 500.0)]),
        ((date(2026, 7, 15),), False, date(2026, 8, 5), [("2026-08-15", 500.0)]),
        ((date(2026, 7, 6), date(2026, 8, 4)), True, date(2026, 8, 30), [("2026-08-28", 500.0)]),
    ],
    ids=[
        "the-day-after", "the-first-of-the-next-month", "a-quarter-step-on", "seven-days-on-still-the-old-day",
        "eight-days-on-the-late-day", "on-the-13th", "more-than-half-a-step-late", "more-than-half-a-step-late-the-day-after",
        "more-than-half-a-step-late-a-quarter-step-on", "two-late-by-hand",
    ],
)
async def test_the_old_day_stays_set_aside_a_quarter_of_a_step_after_a_late_instalment(
    client: AsyncClient,
    db_session: AsyncSession,
    late: tuple[date, ...],
    by_hand: bool,
    today: date,
    bills_then: list[tuple[str, float]],
) -> None:
    """#2953: 500 on the 28th to 28 May, then June's paid late (on the 5th or the 13th). The data cannot
    tell a day that moved for good from a second late instalment: once the 28th after it passes unpaid,
    it stays set aside (late or missed) while it is less than a quarter of a step overdue, where it was
    set aside nowhere until the late payment's own day came into the month. Then that day reads it."""
    payments = [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)] + [(d, 500.0) for d in late]
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments) if by_hand else ())
        bills, _projected, copilot = await _readers(client, db_session, today)

    assert bills == bills_then
    assert copilot == sum(amount for _day, amount in bills_then)
