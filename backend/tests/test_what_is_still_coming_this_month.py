"""An envelope says what it still has coming, and only where that is a fact.

WHY IT WAS MISSING RATHER THAN WRONG. Balance has detected recurring charges for months and the
budget board never asked. A scheduled transaction belongs in the plan: the envelope should show what
is coming and what will be left after it, an under-funded one should say so, and filling should fund
it and order by its date. Here an
envelope holding EUR 90 with a EUR 210 direct debit four days out looked like an envelope that was
fine.

WHAT THESE PIN IS THE THREE BOUNDARIES, because the amount itself is the detector's and is tested
where it is computed:

  * only the CURRENT month -- her section 9 takes `gepland` off a past month ("een geplande betaling
    in een maand die geweest is, is geen betaling") and off a future one;
  * only what is STILL TO COME -- a charge that booked is in `spent` already and its booking moved
    the next expected date on, so it is never counted twice; one whose date has come with nothing
    booked has not happened yet, and stays planned until it books (#1608);
  * only where there IS one -- a category with nothing coming is absent from the map rather than
    present with a zero, so a row draws nothing instead of "EUR 0 planned".
"""

from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import from_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.budget_planned import (
    PlannedCharges,
    expected_end_of_month_in_base,
    planned_for_month,
)
from app.services.recurring_expenses import invalidate_recurring_cache

pytestmark = pytest.mark.asyncio

_CID = "cat_planned"
_TODAY = date(2026, 6, 5)


async def _seed_a_monthly_charge(db: AsyncSession, *, amount: float = 210.0) -> None:
    """Four monthly debits on the 10th, so the detector's next expected date is 10 June."""
    db.add(
        Account(
            id="acc_planned", iban="NL91SPNRPLAN0001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=_CID, name="Energy", monthly_budget=100.0))
    await db.flush()
    for month in (2, 3, 4, 5):
        day = date(2026, month, 10)
        db.add(
            Transaction(
                id=f"txn_planned_{month}", account_id="acc_planned",
                booking_date=day, value_date=day, amount=-amount, currency="EUR",
                category_id=_CID, counterparty_name="Energiebedrijf Noord",
                is_internal_transfer=False,
            )
        )
    await db.commit()
    invalidate_recurring_cache()


async def test_an_envelope_says_what_is_still_coming(db_session: AsyncSession) -> None:
    await _seed_a_monthly_charge(db_session)

    planned = await planned_for_month(
        db_session, month_key="2026-06", category_ids=[_CID], today=_TODAY
    )

    assert _CID in planned, "a monthly charge due on the 10th is still to come on the 5th"
    assert float(planned[_CID].total_in_base.amount) == pytest.approx(210.0)
    assert planned[_CID].count == 1

    # THE DATE IS THE DETECTOR'S: a monthly charge is predicted on its calendar day (#1639), so
    # four debits on the 10th predict 10 June. It used to be one rounded median on (10 May + 30 =
    # 9 June); what matters here is which side of `today` the date falls on.
    assert planned[_CID].next_date == date(2026, 6, 10)


async def test_a_charge_whose_day_has_come_stays_planned_until_it_books(
    db_session: AsyncSession,
) -> None:
    """THE DAY PASSING IS NOT THE PAYMENT (#1608). Nothing has booked since 10 May, so on the 20th
    the charge expected on the 10th is still owed: a booking would have moved the date a month on.
    This dropped it on its expected day, and the envelope looked funded while the debit was still
    to come.

    THE SAME EURO TWICE IS STILL THE ONE THING TO AVOID. Once June's debit books it is in `spent`,
    where the board folds it, and it moves the detector's next date into July: nothing is left
    planned for June."""
    await _seed_a_monthly_charge(db_session)

    planned = await planned_for_month(
        db_session, month_key="2026-06", category_ids=[_CID], today=date(2026, 6, 20)
    )

    assert _CID in planned, "a charge that has not booked is still coming"
    assert float(planned[_CID].total_in_base.amount) == pytest.approx(210.0)
    assert planned[_CID].count == 1
    assert planned[_CID].next_date == date(2026, 6, 10)

    booked = date(2026, 6, 10)
    db_session.add(
        Transaction(
            id="txn_planned_6", account_id="acc_planned",
            booking_date=booked, value_date=booked, amount=-210.0, currency="EUR",
            category_id=_CID, counterparty_name="Energiebedrijf Noord",
            is_internal_transfer=False,
        )
    )
    await db_session.commit()
    invalidate_recurring_cache()

    after = await planned_for_month(
        db_session, month_key="2026-06", category_ids=[_CID], today=date(2026, 6, 20)
    )

    assert after == {}, "a charge that booked is not planned a second time"


async def test_a_past_month_has_no_planned_line(db_session: AsyncSession) -> None:
    """Her section 9, and it is a sentence rather than a rule to derive: a planned payment in a
    month that has been is not a payment."""
    await _seed_a_monthly_charge(db_session)

    assert (
        await planned_for_month(db_session, month_key="2026-05", category_ids=[_CID], today=_TODAY)
        == {}
    )


async def test_a_future_month_has_no_planned_line(db_session: AsyncSession) -> None:
    """Her section 9 takes it off the future month too -- the row there is `weg`, not `0`."""
    await _seed_a_monthly_charge(db_session)

    assert (
        await planned_for_month(db_session, month_key="2026-07", category_ids=[_CID], today=_TODAY)
        == {}
    )


@time_machine.travel("2026-06-05 12:00:00", tick=False)
async def test_the_board_carries_it_over_the_wire(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE WHOLE POINT IS THAT THE READER SEES IT, so this asks the endpoint rather than the
    service. Seeded around today's date, because the board has no way to be told what day it is
    and the detector drops a charge whose last payment is older than twice its cadence. The clock
    is pinned since #1611, so the seed lands the same way whatever day the suite runs on.

    `planned_amount` is deliberately NOT inside `available_amount`: the money has not left the
    account. An envelope holding 100 with 210 coming answers 100 and 210, and the row says both.
    """
    today = today_local()
    db_session.add(
        Account(
            id="acc_wire", iban="NL91SPNRWIRE0001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add(Category(id="cat_wire", name="Insurance", monthly_budget=100.0))
    await db_session.flush()
    # Four monthly debits, the last one a month ago, on a day of the month that is still ahead of
    # today -- so the next one falls inside this month and after today.
    day_of_month = min(today.day + 12, 27)
    for back in (4, 3, 2, 1):
        month = today.month - back
        year = today.year + (month - 1) // 12
        booked = date(year, (month - 1) % 12 + 1, day_of_month)
        db_session.add(
            Transaction(
                id=f"txn_wire_{back}", account_id="acc_wire",
                booking_date=booked, value_date=booked, amount=-64.0, currency="EUR",
                category_id="cat_wire", counterparty_name="Verzekeraar Zuid",
                is_internal_transfer=False,
            )
        )
    await db_session.commit()
    invalidate_recurring_cache()

    month_key = f"{today.year:04d}-{today.month:02d}"
    payload = (
        await client.get("/api/v1/budgets/envelopes", params={"month_key": month_key})
    ).json()
    row = next(item for item in payload["items"] if item["category_id"] == "cat_wire")

    assert row["planned_amount"] == pytest.approx(64.0), "the board carries what is still coming"
    assert row["planned_count"] == 1
    assert row["planned_next_date"] is not None
    assert row["available_amount"] == pytest.approx(100.0), (
        "and it is not subtracted from what the envelope holds -- the money has not left yet"
    )
    # THE SUM, SAID ONCE WHERE THE TERMS ARE (#1044): the detail's third figure is the two above
    # subtracted, and it comes from the server so the screen draws a figure it can vouch for.
    assert row["expected_end_of_month"] == pytest.approx(36.0)
    other = next(item for item in payload["items"] if item["category_id"] != "cat_wire")
    assert other["expected_end_of_month"] is None, (
        "an envelope with nothing planned has no projection -- None, never the available figure"
    )


async def test_a_category_with_nothing_coming_is_absent_rather_than_zero(
    db_session: AsyncSession,
) -> None:
    """A zero would render as "EUR 0 planned" on her subline, which is a fact nobody established."""
    await _seed_a_monthly_charge(db_session)

    planned = await planned_for_month(
        db_session, month_key="2026-06", category_ids=[_CID, "cat_groceries"], today=_TODAY
    )

    assert "cat_groceries" not in planned, "the seed's other categories have no recurring charge"


async def test_the_projection_is_the_available_minus_the_planned_and_nothing_without_a_charge() -> None:
    """Her line: "verwacht over eind september EUR 90 -- beschikbaar EUR 300 - EUR 210 gepland".
    None with nothing planned, and negative rather than clamped when the charges outrun the
    envelope: an envelope that will be EUR 30 short is told so."""
    planned = PlannedCharges(total_in_base=from_minor(21000, "EUR"), count=1, next_date=date(2026, 9, 10))
    held, short = from_minor(30000, "EUR"), from_minor(18000, "EUR")
    assert expected_end_of_month_in_base(held, planned) == from_minor(9000, "EUR")
    assert expected_end_of_month_in_base(short, planned) == from_minor(-3000, "EUR")
    assert expected_end_of_month_in_base(held, None) is None
    nothing = PlannedCharges(total_in_base=from_minor(0, "EUR"), count=0, next_date=date(2026, 9, 1))
    assert expected_end_of_month_in_base(held, nothing) is None
