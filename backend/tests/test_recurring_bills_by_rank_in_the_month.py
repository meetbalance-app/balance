"""Bills one counterparty books the same number of each month are each set aside (#2664).

Two bills on one day, three that step about ten days and so read weekly, and one bill that moved
its day to near a second's each read as one bill or none: Safe to spend stood too high by what was
dropped. Each ledger holds 3,000 on the payment account; a booking a weekend moves pays on Monday.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import to_minor
from app.models.account import Account
from app.services.recurring_expenses import (
    RecurringExpenseGroup,
    bills_due,
    monthly_as_read_whole,
    projected_bill,
)
from tests.recurring_stub import figures
from tests.test_fixed_costs_set_aside_what_is_due import _ledger, _safe_to_spend


def _monthly(day: int, amount: float, months: list[tuple[int, int]]) -> list[tuple[date, float]]:
    """``amount`` on ``day`` of each month, a Saturday or Sunday paid on the Monday after."""
    paid = []
    for year, month in months:
        booked = date(year, month, day)
        while booked.weekday() >= 5:
            booked += timedelta(days=1)
        paid.append((booked, amount))
    return paid


def _months(first: tuple[int, int], last: tuple[int, int]) -> list[tuple[int, int]]:
    year, month = first
    out = []
    while (year, month) <= last:
        out.append((year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


async def _read(
    client: AsyncClient, db: AsyncSession, payments: list[tuple[date, float]], today: str
) -> tuple[float, list[float]]:
    await _ledger(db, sorted(payments), iban="NL11RANK0002664000", name="Same counterparty")
    body = await _safe_to_spend(client, f"{today} 12:00:00")
    return body["safe_to_spend"], sorted(b["amount"] for b in body["bills"])


_YEAR = _months((2026, 1), (2026, 10))


def _on(*days: str) -> list[date]:
    return [date.fromisoformat(f"20{day}") for day in days]


@pytest.mark.parametrize(
    ("bills", "today", "amounts"),
    [
        # Steps of 9 to 12 days read weekly, and a weekly whole was never cut: 40, 10 and 100 dropped.
        ([(7, 40.0), (16, 10.0), (28, 100.0)], "2026-11-03", [10.0, 40.0, 100.0]),
        # One day, two amounts that fail the amount check together: both dropped.
        ([(13, 40.0), (13, 100.0)], "2026-11-02", [40.0, 100.0]),
        # One day, two amounts that pass it together: one bill set aside for two.
        ([(13, 100.0), (13, 110.0)], "2026-11-02", [100.0, 110.0]),
    ],
    ids=["three-read-weekly", "one-day-apart-amounts", "one-day-like-amounts"],
)
async def test_each_bill_of_a_month_is_set_aside(
    client: AsyncClient,
    db_session: AsyncSession,
    bills: list[tuple[int, float]],
    today: str,
    amounts: list[float],
) -> None:
    payments = [paid for day, amount in bills for paid in _monthly(day, amount, _YEAR)]

    safe, got = await _read(client, db_session, payments, today)

    assert got == amounts
    assert safe == pytest.approx(3000.0 - sum(amounts))


async def test_a_bill_that_moved_its_day_near_another_is_set_aside_with_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """300 on the 8th moved to the 21st in August, four days from 25 on the 25th: read whole, none of
    the two was set aside."""
    payments = (
        _monthly(8, 300.0, _months((2026, 1), (2026, 7)))
        + _monthly(21, 300.0, _months((2026, 8), (2026, 10)))
        + _monthly(25, 25.0, _YEAR)
    )

    safe, got = await _read(client, db_session, payments, "2026-11-06")

    assert got == [25.0, 300.0]
    assert safe == pytest.approx(2675.0)


async def test_a_bill_that_moved_its_day_beside_a_cut_of_the_days_is_set_aside(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """100 on the 9th moved to the 18th in June, three days from 10 on the 21st. The days as booked cut
    the 9th from the 18th to the 21st, so 100 stood in a part with 10 and neither was set aside."""
    payments = (
        _monthly(9, 100.0, _months((2025, 9), (2026, 5)))
        + _monthly(18, 100.0, _months((2026, 6), (2026, 9)))
        + _monthly(21, 10.0, _months((2025, 9), (2026, 9)))
    )

    safe, got = await _read(client, db_session, payments, "2026-10-08")

    assert got == [10.0, 100.0]
    assert safe == pytest.approx(2890.0)


# ── a card the payee settles is taken as paid among the parts the days read too ────────────────

_ISSUER = "NL11RANK0002664000"


async def _with_a_card(
    client: AsyncClient, db: AsyncSession, payments: list[tuple[date, float]], today: str
) -> tuple[float, list[tuple[str, float]]]:
    """One card in Balance whose settlement IBAN is the payee's: one payment a cycle is that card's."""
    await _ledger(db, sorted(payments), iban=_ISSUER, name="Card issuer")
    db.add(Account(
        id="acc_card_2664", iban="card-2664", name="Card", balance=0.0, currency="EUR", is_active=True,
        is_manual=False, is_own_account=True, manual_account_kind="card", settlement_iban=_ISSUER,
    ))
    await db.commit()
    body = await _safe_to_spend(client, f"{today} 12:00:00")
    return body["safe_to_spend"], [(b["expected_date"], b["amount"]) for b in body["bills"]]


async def test_a_card_paid_beside_a_bill_that_stopped_leaves_the_bill_set_aside(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """450 on the 24th stopped in May beside 150 on the 27th. By rank the 450 reads stopped and the
    one bill left was taken as the card's, so nothing was set aside; the days' two parts keep 150."""
    payments = [(day, 450.0) for day in _on("25-11-24", "25-12-24", "26-01-26", "26-02-24", "26-03-24",
                                            "26-04-24", "26-05-25")]
    payments += [(day, 150.0) for day in _on("25-10-27", "25-11-27", "25-12-29", "26-01-27", "26-02-27",
                                             "26-03-27", "26-04-27", "26-05-27", "26-06-29")]

    safe, bills = await _with_a_card(client, db_session, payments, "2026-07-25")

    assert bills == [("2026-07-27", 150.0)]
    assert safe == pytest.approx(2850.0)


async def test_a_card_paid_among_three_streams_of_one_issuer_leaves_the_others_set_aside(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Three streams of varying amounts on one issuer IBAN; by rank only one passed the amount check
    and was taken as the card's. The days' parts keep 218.70 on the 23rd."""
    visits = (
        "25-07-18:61.26 25-07-18:114.44 25-07-18:128.49 25-08-18:58.39 25-08-18:150.66 25-08-18:233.41 "
        "25-09-18:49.38 25-09-18:140.94 25-09-18:155.07 25-10-10:110.84 25-10-17:105.2 25-10-17:149.25 "
        "25-11-10:59.75 25-11-18:112.17 25-11-18:127.36 25-12-10:72.79 25-12-18:124.32 25-12-18:130.55 "
        "26-01-09:108.12 26-01-16:127.7 26-01-23:233.62 26-02-10:106.74 26-02-18:156.03 26-02-23:85.46 "
        "26-03-10:89.51 26-03-18:121.13 26-03-23:218.7 26-04-10:69.69 26-04-17:122.02"
    )
    payments = [(_on(visit.split(":")[0])[0], float(visit.split(":")[1])) for visit in visits.split()]

    safe, bills = await _with_a_card(client, db_session, payments, "2026-04-18")

    assert bills == [("2026-04-23", 218.7)]
    assert safe == pytest.approx(2781.3)


# ── the days' reading beside the bills by rank answers as it did ────────────────────────────────


def _bill(amount: float, account: str) -> RecurringExpenseGroup:
    """One monthly bill last paid 15 October 2026, due again on 15 November."""
    return RecurringExpenseGroup(
        key_kind="iban", key_value="NL11RANK0002664000", label="Same counterparty",
        counterparty_iban="NL11RANK0002664000", category_id=None, category_name=None,
        cadence="monthly", occurrences=10, first_date=date(2026, 1, 15), last_date=date(2026, 10, 15),
        next_expected_date=date(2026, 11, 15), is_active=True, amount_trend=None, confidence=1.0,
        is_subscription=False, is_fixed_cost=False, figures=figures(amount), account_id=account,
        usual_day=15,
    )


def _set_aside(due: list[tuple[RecurringExpenseGroup, date]], counts: set[str]) -> int:
    return sum(to_minor(projected_bill(bill, has_profile=False)) for bill, _day in due if bill.account_id in counts)


def test_the_reading_beside_answers_over_the_bills_its_reader_counts() -> None:
    """The days' reading chose 120 off the savings over 80 off the payment account; its reader counts
    only the payment account, where 80 is the larger, and the bills by rank set aside 30."""
    kept = replace(_bill(120.0, "savings"), parts=(_bill(120.0, "savings"),), as_one=_bill(80.0, "pay"))
    group = replace(_bill(30.0, "pay"), parts=(_bill(30.0, "pay"),), as_one=kept)

    due = bills_due(
        group, today=date(2026, 11, 2), until=date(2026, 11, 30), counts=lambda bill: bill.account_id == "pay"
    )

    assert _set_aside(due, {"pay"}) == 8000


def test_the_whole_as_read_is_the_reading_beside_s() -> None:
    """The forecast's baseline and the profiles take what the days' reading takes, not that reading as
    one bill: here its two parts."""
    first, second = _bill(120.0, "pay"), _bill(80.0, "pay")
    kept = replace(_bill(200.0, "pay"), parts=(first, second))
    group = replace(_bill(30.0, "pay"), parts=(_bill(30.0, "pay"),), as_one=kept)

    assert monthly_as_read_whole(group) == (first, second)
