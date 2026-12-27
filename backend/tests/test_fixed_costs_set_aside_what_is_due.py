"""Safe to spend sets aside what the recurring bills still take this month, no more and no less (#2006).

Five ledgers, each with EUR 3,000 on the payment account and one kind of bill, measured on Sunday
8 November 2026:

    the bill                                                  was     is
    50 every Monday, four Mondays still to come               2,950   2,800
    one annual premium of 600 under a SEPA mandate            2,400   3,000
    120 on the 20th and 300 on the 28th to one IBAN           3,000   2,580
    rent on the 1st, paid early on Friday 30 October          2,000   3,000
    200 a month that leaves the savings account               2,800   3,000

A weekly bill counted once, whatever the month still held. One payment under a mandate was taken
for a monthly bill. Two bills to one IBAN made one group of no cadence, and neither was found. The
rent paid early for 1 November was predicted for 30 November, a month on from its booking day. And
a bill that leaves the savings account came off a buffer that holds no savings.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.category import Category
from app.models.recurring_tab_override import RecurringTabOverride
from app.models.transaction import Transaction
from app.services import alerts, assistant, assistant_agent
from app.services.budget_planned import planned_for_month
from app.services.recurring_expenses import (
    RecurringExpenseGroup,
    _next_on_the_calendar,
    _paid_for,
    _usual_day,
    bills_due,
    detect_recurring_expenses,
    invalidate_recurring_cache,
)
from tests.recurring_stub import figures

_PAYMENT = "acc_pay_2006"
_SAVINGS = "acc_sav_2006"
#: Sunday 8 November 2026: Mondays 9, 16, 23 and 30 are still to come.
_TODAY = "2026-11-08 12:00:00"


async def _ledger(
    db: AsyncSession,
    payments: list[tuple[date, float]],
    *,
    iban: str,
    name: str,
    account: str = _PAYMENT,
    mandate: str | None = None,
    category: str | None = None,
) -> None:
    db.add(
        Account(
            id=_PAYMENT, iban="NL91PAYM0002006000", name="Payment account", balance=3000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(
        Account(
            id=_SAVINGS, iban="NL91SAVE0002006000", name="Savings account", balance=5000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="savings",
        )
    )
    if category:
        db.add(Category(id=category, name="Weekly box", monthly_budget=300.0))
    await db.flush()
    for i, (day, amount) in enumerate(payments, start=1):
        db.add(
            Transaction(
                id=f"txn_2006_{i}", account_id=account, booking_date=day, value_date=day,
                amount=-amount, currency="EUR", counterparty_iban=iban, counterparty_name=name,
                description="SEPA Incasso algemeen doorlopend" if mandate else None,
                sepa_mandate_ref=mandate, category_id=category, is_internal_transfer=False,
            )
        )
    await db.commit()
    invalidate_recurring_cache()


async def _safe_to_spend(client: AsyncClient, today: str = _TODAY) -> dict:
    with time_machine.travel(today, tick=False):
        body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert body["buffer"] == pytest.approx(3000.0)
    return body


async def test_a_weekly_bill_is_set_aside_for_each_monday_still_to_come(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(
        db_session,
        [(date(2026, 10, 12), 50.0), (date(2026, 10, 19), 50.0), (date(2026, 10, 26), 50.0),
         (date(2026, 11, 2), 50.0)],
        iban="NL11WEEK0002006000", name="Weekbox",
    )

    body = await _safe_to_spend(client)

    assert [b["expected_date"] for b in body["bills"]] == [
        "2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30"
    ]
    assert body["upcoming_bills"] == pytest.approx(200.0)
    assert body["safe_to_spend"] == pytest.approx(2800.0)


async def test_one_payment_under_a_mandate_is_not_a_monthly_bill(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(
        db_session, [(date(2026, 10, 15), 600.0)],
        iban="NL11YEAR0002006000", name="Jaarpolis Verzekeringen", mandate="MND-2006",
    )

    body = await _safe_to_spend(client)

    assert body["bills"] == []
    assert body["safe_to_spend"] == pytest.approx(3000.0)


async def test_two_monthly_bills_to_one_iban_are_both_set_aside(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    payments = [
        (date(2026, month, day), amount)
        for month in (7, 8, 9, 10)
        for day, amount in ((20, 120.0), (28, 300.0))
    ]
    await _ledger(db_session, payments, iban="NL11TWIN0002006000", name="Gemeentebelastingen")

    body = await _safe_to_spend(client)

    assert [(b["expected_date"], b["amount"]) for b in body["bills"]] == [
        ("2026-11-20", pytest.approx(120.0)), ("2026-11-28", pytest.approx(300.0))
    ]
    assert body["safe_to_spend"] == pytest.approx(2580.0)


async def test_a_rent_paid_early_for_the_first_is_not_due_again_this_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """1 August is a Saturday and was booked late, on Monday 3 August; 1 November is a Sunday and
    was booked early, on Friday 30 October. The rent's day is the 1st, so the next is 1 December."""
    await _ledger(
        db_session,
        [(date(2026, 7, 1), 1000.0), (date(2026, 8, 3), 1000.0), (date(2026, 9, 1), 1000.0),
         (date(2026, 10, 1), 1000.0), (date(2026, 10, 30), 1000.0)],
        iban="NL11RENT0002006000", name="Woonstichting West",
    )

    body = await _safe_to_spend(client)

    assert body["bills"] == []
    assert body["safe_to_spend"] == pytest.approx(3000.0)


async def test_a_bill_that_leaves_the_savings_account_is_not_taken_off_the_buffer(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(
        db_session,
        [(date(2026, month, 15), 200.0) for month in (7, 8, 9, 10)],
        iban="NL11SAVB0002006000", name="Opstalverzekering", account=_SAVINGS,
    )

    body = await _safe_to_spend(client)

    assert body["bills"] == []
    assert body["safe_to_spend"] == pytest.approx(3000.0)


# ── the review's ledgers: a real calendar, a moved day, a card, a part that stopped ─────────────


async def test_a_rent_paid_early_on_a_real_calendar_is_not_due_again_this_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Rent due on the 1st through 2025. New Year's Day moved January to Thursday the 2nd; 1 February
    and 1 March were Saturdays, paid on Friday 31 January and Friday 28 February, and 1 June a
    Sunday, paid on Friday 30 May. Two exact 1sts of six: counted by the day booked, no day held
    most, the 30th it last went out on stood, and the rent was due again on 30 June (2,000)."""
    await _ledger(
        db_session,
        [(date(2025, 1, 2), 1000.0), (date(2025, 1, 31), 1000.0), (date(2025, 2, 28), 1000.0),
         (date(2025, 4, 1), 1000.0), (date(2025, 5, 1), 1000.0), (date(2025, 5, 30), 1000.0)],
        iban="NL11RENT0002006009", name="Woonstichting Oost",
    )

    body = await _safe_to_spend(client, "2025-06-08 12:00:00")

    assert body["bills"] == []
    assert body["safe_to_spend"] == pytest.approx(3000.0)


def test_a_bill_of_the_30th_a_weekend_moved_to_monday_1_june_is_due_on_30_june() -> None:
    """28 February 2026 and 30 May 2026 are Saturdays: paid on Friday the 27th and Monday 1 June."""
    dates = [date(2025, 12, 30), date(2026, 1, 30), date(2026, 2, 27), date(2026, 3, 30),
             date(2026, 4, 30), date(2026, 6, 1)]

    assert _usual_day(dates) == 30
    assert _next_on_the_calendar(dates[-1], "monthly", 30.0, 30) == date(2026, 6, 30)


def test_a_payment_a_weekend_or_a_holiday_moved_lands_on_the_working_day_beside_it() -> None:
    """Sunday 1 November 2026 is paid on Friday 30 October or Monday 2 November, never on the
    Saturday or the Thursday; Wednesday 1 January 2025, New Year's Day, on Thursday the 2nd."""
    assert [_paid_for(day, 1) for day in (date(2026, 10, 30), date(2026, 11, 2))] == [True, True]
    assert [_paid_for(day, 1) for day in (date(2026, 10, 31), date(2026, 10, 29))] == [False, False]
    assert _paid_for(date(2025, 1, 2), 1)


def test_without_one_day_most_bookings_were_paid_for_the_last_ones_stands() -> None:
    """Two of four on the 4th is not most. 30 January and 28 February fit the 28th and the 30th
    alike; 5 February, 7 March and Monday 7 April 2025 (after a weekend 5th) the 5th and the 7th."""
    assert _usual_day([date(2026, 1, 7), date(2026, 2, 9), date(2026, 3, 4), date(2026, 4, 6)]) == 6
    assert _usual_day([date(2023, 1, 30), date(2023, 2, 28)]) == 28
    assert _usual_day([date(2025, 2, 5), date(2025, 3, 7), date(2025, 4, 7)]) == 7


@pytest.mark.parametrize(
    ("moved", "today", "due"),
    [
        ([date(2026, 6, 28)], "2026-07-10 12:00:00", "2026-07-28"),
        ([date(2026, 6, 28), date(2026, 7, 28)], "2026-08-10 12:00:00", "2026-08-28"),
    ],
)
async def test_a_rent_moved_to_the_28th_is_due_there(
    client: AsyncClient, db_session: AsyncSession, moved: list[date], today: str, due: str
) -> None:
    """On the 1st from January to June, then on the 28th: no weekend moves a payment of the 1st to
    the 28th, so a move, not a payment made early. Anchored on the 1st it was due on 1 August, and
    on 1 September after a second 28th, and neither month set it aside (3,000)."""
    payments = [(date(2026, month, 1), 1000.0) for month in range(1, 7)]
    payments += [(day, 1000.0) for day in moved]
    await _ledger(db_session, payments, iban="NL11MOV20002006000", name="Woonstichting Noord")

    body = await _safe_to_spend(client, today)

    assert [(b["expected_date"], b["amount"]) for b in body["bills"]] == [
        (due, pytest.approx(1000.0))
    ]
    assert body["safe_to_spend"] == pytest.approx(2000.0)


async def test_a_bill_charged_to_a_credit_card_is_set_aside_until_it_books(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A card is outside the buffer, but what it is charged is paid from the buffer: until it books
    the bill is set aside, and once booked it is in the card balance due, so it counts once."""
    db_session.add(
        Account(
            id="acc_card_2006", iban="NL91CARD0002006000", name="Credit card", balance=0.0,
            currency="EUR", is_active=True, is_manual=True, is_own_account=True,
            manual_account_kind="card",
        )
    )
    await db_session.flush()
    await _ledger(
        db_session,
        [(date(2026, month, 20), 15.0) for month in (7, 8, 9, 10)],
        iban="NL11CARD0002006000", name="Streamingdienst", account="acc_card_2006",
    )

    body = await _safe_to_spend(client)

    assert [(b["expected_date"], b["amount"]) for b in body["bills"]] == [
        ("2026-11-20", pytest.approx(15.0))
    ]
    assert body["safe_to_spend"] == pytest.approx(2985.0)


async def test_a_part_that_stopped_is_no_cost_and_no_next_day_of_the_group(
    db_session: AsyncSession,
) -> None:
    """120 on the 20th until July, 300 on the 28th through October: the group cost 420 a month and
    was next due on 20 August, a day long past, so no alert came for the 300 on 28 November."""
    payments = [(date(2026, month, 20), 120.0) for month in range(1, 8)]
    payments += [(date(2026, month, 28), 300.0) for month in range(1, 11)]
    await _ledger(db_session, payments, iban="NL11STOP0002006000", name="Gemeentebelastingen")

    groups = await detect_recurring_expenses(db_session, reference=date(2026, 11, 8))
    found = await alerts.upcoming_bill_alerts(db_session, date(2026, 11, 25))

    assert [(g.is_active, g.next_expected_date, [p.usual_day for p in g.parts]) for g in groups] == [
        (True, date(2026, 11, 28), [28])
    ]
    assert groups[0].figures is not None
    assert groups[0].figures.monthly_equivalent == Money(Decimal(300), "EUR")
    assert groups[0].occurrences == 17
    assert [(a.deadline, a.amount) for a in found] == [(date(2026, 11, 28), Money(Decimal(300), "EUR"))]


# ── each day due, on every surface that sets a bill aside ───────────────────────────────────────

_MONDAYS = [(date(2026, 10, 12), 50.0), (date(2026, 10, 19), 50.0), (date(2026, 10, 26), 50.0),
            (date(2026, 11, 2), 50.0)]


async def test_the_forecast_the_envelope_and_the_copilot_count_each_monday_too(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(
        db_session, _MONDAYS, iban="NL11WEEK0002006000", name="Weekbox", category="cat_box_2006"
    )
    today = date(2026, 11, 8)

    with time_machine.travel(_TODAY, tick=False):
        forecast = (await client.get("/api/v1/dashboard/forecast")).json()
    assert [u["expected_date"] for u in forecast["upcoming_recurring"]] == [
        "2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30"
    ]

    planned = await planned_for_month(
        db_session, month_key="2026-11", category_ids=["cat_box_2006"], today=today
    )
    assert planned["cat_box_2006"].count == 4
    assert planned["cat_box_2006"].total_in_base == Money(Decimal(200), "EUR")

    bills = await assistant._projected_bills(db_session, today=today, until=date(2026, 11, 30))
    assert [amount for _bill, amount in bills] == [Money(Decimal(50), "EUR")] * 4


async def test_one_payment_under_a_mandate_is_no_monthly_fixed_cost_in_the_forecast(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Rent of 1,000 on the 1st and 1,000 of shopping a month, July to October, and the premium of
    600 once, on 15 October: a baseline of 2,150. The month's fixed costs are the rent, so 1,150 of
    it is spent at will, 843.33 over the 22 days left. As a monthly bill the premium was 600 still
    to pay and 1,600 of fixed costs, and the month was to cost 1,003.33 more."""
    payments = [(date(2026, month, 1), 1000.0) for month in (7, 8, 9, 10, 11)]
    await _ledger(db_session, payments, iban="NL11RENT0002006001", name="Woonstichting Zuid")
    for month in (7, 8, 9, 10):
        day = date(2026, month, 12)
        db_session.add(
            Transaction(
                id=f"txn_2006_shop_{month}", account_id=_PAYMENT, booking_date=day, value_date=day,
                amount=-1000.0, currency="EUR", counterparty_name=f"Winkel {month}",
                is_internal_transfer=False,
            )
        )
    premium = date(2026, 10, 15)
    db_session.add(
        Transaction(
            id="txn_2006_premium", account_id=_PAYMENT, booking_date=premium, value_date=premium,
            amount=-600.0, currency="EUR", counterparty_iban="NL11YEAR0002006000",
            counterparty_name="Jaarpolis Verzekeringen", sepa_mandate_ref="MND-2006",
            description="SEPA Incasso algemeen doorlopend", is_internal_transfer=False,
        )
    )
    await db_session.commit()
    invalidate_recurring_cache()

    with time_machine.travel(_TODAY, tick=False):
        forecast = (await client.get("/api/v1/dashboard/forecast")).json()

    assert forecast["baseline_expenses"] == pytest.approx(2150.0)
    assert forecast["upcoming_recurring"] == []
    assert forecast["expected_expenses_remaining"] == pytest.approx(843.33)


async def test_a_bill_of_the_31st_booked_on_monday_the_2nd_is_due_on_the_30th(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """31 October is a Saturday: its payment booked on Monday 2 November, and a month on from that
    day the bill left November for 2 December."""
    await _ledger(
        db_session,
        [(date(2026, 7, 31), 250.0), (date(2026, 8, 31), 250.0), (date(2026, 9, 30), 250.0),
         (date(2026, 11, 2), 250.0)],
        iban="NL11LAST0002006000", name="Leasemaatschappij",
    )

    body = await _safe_to_spend(client)

    assert [b["expected_date"] for b in body["bills"]] == ["2026-11-30"]
    assert body["safe_to_spend"] == pytest.approx(2750.0)


async def test_two_bills_to_one_iban_are_one_group_of_two_parts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The counterparty keeps one row, its key, at what both cost a month."""
    payments = [
        (date(2026, month, day), amount)
        for month in (7, 8, 9, 10)
        for day, amount in ((20, 120.0), (28, 300.0))
    ]
    await _ledger(db_session, payments, iban="NL11TWIN0002006000", name="Gemeentebelastingen")

    groups = await detect_recurring_expenses(db_session, reference=date(2026, 11, 8))

    assert len(groups) == 1
    group = groups[0]
    assert group.key_value == "NL11TWIN0002006000"
    assert group.cadence == "monthly"
    assert group.occurrences == 8
    assert group.figures is not None
    assert group.figures.monthly_equivalent == Money(Decimal(420), "EUR")
    assert group.next_expected_date == date(2026, 11, 20)
    assert [(p.usual_day, p.figures.average if p.figures else None) for p in group.parts] == [
        (20, Money(Decimal(120), "EUR")), (28, Money(Decimal(300), "EUR"))
    ]
    with time_machine.travel(_TODAY, tick=False):
        listed = (await client.get("/api/v1/dashboard/recurring")).json()
    assert [(row["key_value"], row["monthly_equivalent"]) for row in listed] == [
        ("NL11TWIN0002006000", pytest.approx(420.0))
    ]


async def test_one_payment_under_a_mandate_is_still_found_and_predicts_nothing(
    db_session: AsyncSession,
) -> None:
    """Found, so the transaction keeps its flags, but no cost a month yet: not active."""
    await _ledger(
        db_session, [(date(2026, 10, 15), 600.0)],
        iban="NL11YEAR0002006000", name="Jaarpolis Verzekeringen", mandate="MND-2006",
    )

    groups = await detect_recurring_expenses(db_session, reference=date(2026, 11, 8))

    assert [(g.mandate_ref, g.next_expected_date, g.is_active) for g in groups] == [
        ("MND-2006", None, False)
    ]


async def test_one_payment_under_a_mandate_is_no_fixed_cost_on_the_card_or_in_the_copilot(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The card lists and totals active items only, as the copilot's totals read active groups:
    the premium stood on the fixed costs at 600 a month (review of #2006)."""
    await _ledger(
        db_session, [(date(2026, 10, 15), 600.0)],
        iban="NL11YEAR0002006000", name="Jaarpolis Verzekeringen", mandate="MND-2006",
    )

    with time_machine.travel(_TODAY, tick=False):
        listed = (await client.get("/api/v1/dashboard/recurring")).json()
    agent = await assistant_agent._recurring_list(db_session, date(2026, 11, 8))

    assert [(row["label"], row["is_active"]) for row in listed] == [
        ("Jaarpolis Verzekeringen", False)
    ]
    assert (agent["items"], agent["count"]) == ([], 0)


async def test_one_payment_the_reader_filed_as_a_fixed_cost_stays_on_the_card(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE CONTROL: the reader's own choice wins. Filed from the transaction, it is listed."""
    await _ledger(
        db_session, [(date(2026, 10, 15), 600.0)],
        iban="NL11YEAR0002006000", name="Jaarpolis Verzekeringen", mandate="MND-2006",
    )
    db_session.add(
        RecurringTabOverride(
            key_kind="iban", key_value="NL11YEAR0002006000", tab="fixed", force_detect=True
        )
    )
    await db_session.commit()
    invalidate_recurring_cache()

    with time_machine.travel(_TODAY, tick=False):
        listed = (await client.get("/api/v1/dashboard/recurring")).json()

    assert [(row["is_active"], row["next_expected_date"]) for row in listed] == [(True, None)]


async def test_a_bill_that_moved_its_day_is_one_bill_due_on_its_new_day(
    db_session: AsyncSession,
) -> None:
    """THE CONTROL: on the 5th from January to June and on the 20th since July is one bill a month
    that moved, not two bills to one IBAN, and it is next due on the 20th."""
    payments = [(date(2026, month, 5), 80.0) for month in range(1, 7)]
    payments += [(date(2026, month, 20), 80.0) for month in (7, 8)]
    await _ledger(db_session, payments, iban="NL11MOVE0002006000", name="Zorgverzekeraar")

    groups = await detect_recurring_expenses(db_session, reference=date(2026, 9, 1))

    assert [(g.parts, g.next_expected_date) for g in groups] == [((), date(2026, 9, 20))]
    assert groups[0].figures is not None
    assert groups[0].figures.monthly_equivalent == Money(Decimal(80), "EUR")


async def test_a_weekly_bill_over_nine_weeks_stays_one_weekly_bill(db_session: AsyncSession) -> None:
    """THE OTHER CONTROL: nine Saturdays from 29 August hold four days of the month 28 days apart
    each, and a steady weekly bill is not cut into four bills of every four weeks."""
    saturdays = [(date(2026, 8, 29) + timedelta(days=7 * n), 20.0) for n in range(9)]
    await _ledger(db_session, saturdays, iban="NL11SATW0002006000", name="Weekclub")

    groups = await detect_recurring_expenses(db_session, reference=date(2026, 10, 31))

    assert [(g.cadence, g.parts, g.occurrences) for g in groups] == [("weekly", (), 9)]


async def test_a_one_off_under_the_mandate_is_no_second_bill(db_session: AsyncSession) -> None:
    """A part that has no cadence of its own leaves the group whole: under the mandate, one debit
    of 200 on 15 September beside the 50 on the 1st is not a bill of 200 a month as well. Its
    median interval, 23.5 days, fits no band, so the 50 is priced by it (#2164): 50 x 365 / 12 /
    23.5."""
    payments = [(date(2026, month, 1), 50.0) for month in (7, 8, 9, 10)] + [(date(2026, 9, 15), 200.0)]
    await _ledger(
        db_session, payments, iban="NL11ONCE0002006000", name="Energieleverancier", mandate="MND-2006"
    )

    groups = await detect_recurring_expenses(db_session, reference=date(2026, 10, 20))

    assert [(g.parts, g.figures.monthly_equivalent if g.figures else None) for g in groups] == [
        ((), Money(Decimal("64.72"), "EUR"))
    ]


def test_a_charge_every_30_days_keeps_its_last_days_step() -> None:
    """Bookings 30 days apart drift through the month, so the next is a month on from the last
    booking, as before (#1639). Six of them from 26 August 2025 read as a bill of the 25th that two
    weekends and Christmas moved, and put the next on 25 February, past the 22nd it comes on."""
    dates = [date(2025, 10, 3), date(2025, 11, 2), date(2025, 12, 2), date(2026, 1, 1)]
    drifting = [date(2025, 8, 26) + timedelta(days=30 * n) for n in range(6)]

    assert _usual_day(dates) == 1
    assert _next_on_the_calendar(dates[-1], "monthly", 30.0, _usual_day(dates)) == date(2026, 2, 1)
    assert _usual_day(drifting) == 23


async def test_a_one_off_beside_a_subscription_leaves_its_day_alone(db_session: AsyncSession) -> None:
    """25 every 30 days and a phone of 300 once, to one provider: the day is the subscription's,
    whose bookings are all 30 days apart, so the next is a month on from the last (the parity
    ledger's provider on 22 February 2026)."""
    today = date(2026, 2, 22)
    payments = [(today - timedelta(days=30 * n), 25.0) for n in range(12, 0, -1)]
    await _ledger(
        db_session, [*payments, (today - timedelta(days=95), 300.0)],
        iban="NL11KPNX0002006000", name="KPN B.V.",
    )

    groups = await detect_recurring_expenses(db_session, reference=today)

    assert [(g.cadence, g.next_expected_date) for g in groups] == [("monthly", date(2026, 2, 23))]


# ── the steps ────────────────────────────────────────────────────────────────────────────────


def _bill(*, cadence: str, last: date, next_expected: date, usual_day: int | None = None
          ) -> RecurringExpenseGroup:
    return RecurringExpenseGroup(
        key_kind="iban", key_value="NL11STEP0002006000", label="Step", counterparty_iban=None,
        category_id=None, category_name=None, cadence=cadence, figures=figures(50.0),
        occurrences=4, first_date=date(2026, 6, 1), last_date=last,
        next_expected_date=next_expected, is_active=True, amount_trend=None, confidence=0.9,
        is_subscription=False, is_fixed_cost=True, usual_day=usual_day,
    )


def test_a_weekly_bill_a_day_late_is_due_that_day_and_each_week_after() -> None:
    weekly = _bill(cadence="weekly", last=date(2026, 10, 26), next_expected=date(2026, 11, 2))

    days = [day for _bill, day in bills_due(weekly, today=date(2026, 11, 3), until=date(2026, 11, 30))]

    assert days == [date(2026, 11, 2), date(2026, 11, 9), date(2026, 11, 16), date(2026, 11, 23),
                    date(2026, 11, 30)]


def test_a_monthly_bill_steps_on_its_usual_day_past_a_short_month() -> None:
    """Due on the 31st, clamped to 30 September: the next is 31 October, not the 30th."""
    monthly = _bill(
        cadence="monthly", last=date(2026, 8, 31), next_expected=date(2026, 9, 30), usual_day=31
    )

    days = [day for _bill, day in bills_due(monthly, today=date(2026, 10, 2), until=date(2026, 10, 31))]

    assert days == [date(2026, 9, 30), date(2026, 10, 31)]


def test_a_bill_a_whole_step_late_is_taken_to_have_stopped() -> None:
    weekly = _bill(cadence="weekly", last=date(2026, 10, 26), next_expected=date(2026, 11, 2))

    assert bills_due(weekly, today=date(2026, 11, 9), until=date(2026, 11, 30)) == []
