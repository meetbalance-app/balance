"""A year total may not count a month that has not happened.

THE DEFECT. Both trend endpoints looped ``range(1, 13)`` over the requested year with no upper
bound, so a transaction booked in November was summed into the year total in September. Measured on
the review instance, 7 September 2026: one seeded booking dated 18 November made a category's 2026
total 1,235,682.86 where the elapsed year held 1,114.97 — and it produced the card's entire
"+53,944%" headline.

WHY IT IS SHARP RATHER THAN THEORETICAL. The card that renders these figures already knows: it
computes ``firstFutureMonth`` from today's clock and hatches the months after it. So one card said,
in one glance, that September onward had not happened and that November's spending was in the total.
The drawing and the figure disagreed about the same year.

The row that exposed it was a fixture, but the shape is not: a bank sends future value dates, a
standing order arrives dated forward, and a transaction can be typed with any date at all.

WHAT THIS FILE PINS, in both directions — the second half is the one that keeps the fix honest:
a PAST year is fully elapsed and must still count all twelve months, so a bound of "today" may not
leak into a year that has already finished.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, time, timedelta

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import local_tz
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

ELAPSED = 40.0
FUTURE = 1_234_567.89

#: The day the defect was measured, pinned: a day that has passed this year and one that has not
#: exist on it, where on the real clock they did not on 31 December or before 15 January (#2112).
_TODAY = date(2026, 9, 7)
_ELAPSED_DAY = date(_TODAY.year, 1, 15)
_FUTURE_DAY = _TODAY + timedelta(days=45)


@pytest.fixture(autouse=True)
def _pinned_day() -> Iterator[None]:
    with time_machine.travel(datetime.combine(_TODAY, time(12, 0), tzinfo=local_tz()), tick=True):
        yield


async def _seed(db: AsyncSession, *, future: date | None) -> None:
    account = Account(
        id="acc_fut",
        iban="NL90ABNA0123456799",
        name="Current",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    category = Category(id="cat_fut_holiday", name="Holiday", is_excluded_from_cashflow=False)
    db.add_all([account, category])
    await db.flush()

    rows = [
        Transaction(
            id="txn_fut_elapsed",
            account_id=account.id,
            booking_date=_ELAPSED_DAY,
            value_date=_ELAPSED_DAY,
            amount=-ELAPSED,
            currency="EUR",
            counterparty_name="Travel agent",
            description="Deposit",
            category_id=category.id,
            is_internal_transfer=False,
            is_manual_override=False,
        )
    ]
    if future is not None:
        rows.append(
            Transaction(
                id="txn_fut_future",
                account_id=account.id,
                booking_date=future,
                value_date=future,
                amount=-FUTURE,
                currency="EUR",
                counterparty_name="Travel agent",
                description="Booked ahead",
                category_id=category.id,
                is_internal_transfer=False,
                is_manual_override=False,
            )
        )
    db.add_all(rows)
    await db.flush()


@pytest.mark.asyncio
async def test_the_year_total_leaves_out_a_month_that_has_not_happened(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A booking dated later this year reaches neither the month cell nor the year total."""
    future = _FUTURE_DAY

    await _seed(db_session, future=future)

    response = await client.get(
        "/api/v1/dashboard/multi-category-trend", params={"year": _TODAY.year}
    )
    assert response.status_code == 200, response.text
    rows = {row["category_id"]: row for row in response.json()}
    holiday = rows.get("cat_fut_holiday")
    assert holiday is not None, "the elapsed expense vanished — this test then measures nothing"

    months = holiday["months"]
    assert len(months) == 12, "the card draws twelve cells and reads this array positionally"

    # THE CELL. `months` is January-first, so the future month sits at its own index.
    assert months[future.month - 1] == pytest.approx(0.0), (
        f"month {future.month} has not happened and must hold nothing, not {months[future.month - 1]}"
    )
    # THE TOTAL, which is what the reader actually reads — and what the growth percentage is built
    # from. Without the bound this is FUTURE + ELAPSED and the card prints a five-figure percentage.
    assert sum(months) == pytest.approx(ELAPSED), (
        f"the year total counted the future booking: {sum(months)} instead of {ELAPSED}"
    )

    # The single-category endpoint has the same loop and the same duty.
    single = await client.get(
        "/api/v1/dashboard/category-trend",
        params={"year": _TODAY.year, "category_id": "cat_fut_holiday"},
    )
    if single.status_code == 200:
        by_month = {row["month"]: row["total"] for row in single.json()}
        assert by_month.get(future.month, 0.0) == pytest.approx(0.0), (
            "/category-trend still counts a month that has not happened"
        )


@pytest.mark.asyncio
async def test_a_past_year_still_counts_all_twelve_months(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The bound is about the CURRENT year only.

    Without this, "stop at today" reads as "stop at today's month in every year", and December of a
    year that finished long ago would silently drop out of its own total. That failure is invisible
    on the current year and total on every past one, which is exactly the kind this repo keeps
    finding late.
    """
    account = Account(
        id="acc_past",
        iban="NL90ABNA0123456798",
        name="Current",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    category = Category(id="cat_past_holiday", name="Holiday", is_excluded_from_cashflow=False)
    db_session.add_all([account, category])
    await db_session.flush()

    last_year = _TODAY.year - 1
    december = date(last_year, 12, 20)
    db_session.add(
        Transaction(
            id="txn_past_december",
            account_id=account.id,
            booking_date=december,
            value_date=december,
            amount=-ELAPSED,
            currency="EUR",
            counterparty_name="Travel agent",
            description="Christmas trip",
            category_id=category.id,
            is_internal_transfer=False,
            is_manual_override=False,
        )
    )
    await db_session.flush()

    response = await client.get(
        "/api/v1/dashboard/multi-category-trend", params={"year": last_year}
    )
    assert response.status_code == 200, response.text
    rows = {row["category_id"]: row for row in response.json()}
    holiday = rows.get("cat_past_holiday")
    assert holiday is not None, (
        "December of a finished year dropped out of its own total — the bound leaked into the past"
    )
    assert holiday["months"][11] == pytest.approx(ELAPSED)


@pytest.mark.asyncio
async def test_the_annual_report_stops_at_today_too(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The sibling that costs the most, because it is the document a reader exports.

    `_build_annual_report` bounded its queries with `date(year, 12, 31)` whatever today was, so a
    booking dated ahead landed in the year's totals. Measured on the review instance, 7 September
    2026: expenses read € 1.263.265 against € 26.007 up to today, and the year's NET flipped from a
    € 9.465 SURPLUS to a € 1.227.792 deficit — while the month table showed September blank and
    November holding € 1.237.174. A reader looking at that document would conclude their year had
    collapsed.

    Both the report and the totals it prints take the same bound, and this asserts the totals
    specifically: a different end date in either would make the document disagree with its own
    month rows.
    """
    future = _FUTURE_DAY

    await _seed(db_session, future=future)

    body = (await client.get(f"/api/v1/dashboard/annual?year={_TODAY.year}")).json()

    # The month the booking sits in holds nothing, because it has not happened.
    month = next(m for m in body["months"] if m["month"] == future.month)
    assert (month["expenses"] or 0.0) == pytest.approx(0.0), (
        f"month {future.month} has not happened: {month['expenses']}"
    )

    # And the year's own total, which is the figure the document leads with.
    assert body["total_expenses"] == pytest.approx(ELAPSED), (
        f"the year's expenses counted the future booking: {body['total_expenses']} vs {ELAPSED}"
    )
