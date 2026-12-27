"""#3065, the follow-ups of #3064 (bills called one; two plans side by side at prices of their own).

WHAT WAS WRONG. After the reader called a card payee's bills one bill, the card's one payment covered it,
and the payee's row left Safe to spend with the answer on it: the reader could no longer change it.
WHAT IS PINNED. A guard of the price-level reading no test held (only a higher price joins a plan), and
two choices the review left open, decided in `docs/rules/dashboard-and-features.md`: a plan's new price
is judged against its lowest price, and at month end the alert reads the bill as the month its window
ends in.

#3071, plans side by side that set aside less than their payments: a newest payment in no plan, and a new
price paid three times with another between, left a plan, or the whole payee, with nothing set aside; and
after "separate" a card-covered payee's row left Safe to spend. Its review: a debit far from a plan's price
joined it on its step, and a payment that may be a plan's was read as a one-off.

#3082: a new price off the plan's step, paid three times at prices across two levels, was read by no reading.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.services import alerts as alerts_service
from app.services import recurring_expenses
from app.services.recurring_expenses import (
    RecurringExpenseGroup,
    _price_levels,
    _TxRow,
    bills_set_aside,
)
from tests.test_bills_called_one_follow_ups import (
    _CARD_PAYEE,
    _card_payments,
    _every,
    _near_parts,
    _priced,
)
from tests.test_bills_told_apart_are_confirmed_by_the_reader import _TWO, _answer, _due, _group
from tests.test_engine import _account, _txn
from tests.test_loan_extra_repayment_keeps_the_instalment import _at

pytestmark = pytest.mark.asyncio


def _by_price_level(members: list[_TxRow]) -> list[list[_TxRow]] | None:
    """`_price_levels`' plans, or None."""
    found = _price_levels(members)
    return None if found is None else found[0]


def _rows(history: list[tuple[date, str]]) -> list[_TxRow]:
    return [
        _TxRow(
            id=f"r{i}",
            amount=-Fraction(Decimal(price)),
            currency="EUR",
            booking_date=booked,
            counterparty_iban="NL11LEVL3065101",
            counterparty_name="Odido",
            description=None,
            category_id=None,
            is_recurring_override=None,
            sepa_mandate_ref=None,
        )
        for i, (booked, price) in enumerate(sorted(history))
    ]


async def _payee(
    db: AsyncSession, tag: str, history: list[tuple[date, str]], today: date
) -> RecurringExpenseGroup:
    return await _group(db, await _book(db, tag, history), today)


async def _set_aside(
    db: AsyncSession, tag: str, history: list[tuple[date, str]], today: date
) -> list[tuple[date, Decimal]]:
    """What is set aside for the payee in the 40 days from ``today``, nothing where it has no bill."""
    iban = await _book(db, tag, history)
    recurring_expenses.invalidate_recurring_cache()
    found = await recurring_expenses.detect_recurring_expenses(
        db, reference=today, active_only=True
    )
    return [
        item
        for group in found
        if group.key_value == iban
        for item in _due(group, today, today + timedelta(days=40))
    ]


async def _book(db: AsyncSession, tag: str, history: list[tuple[date, str]]) -> str:
    iban = f"NL11LEVL3065{tag}"
    db.add(_account(f"acc_3065_{tag}", f"NL00TEST3065{tag}"))
    await db.flush()
    for i, (booked, price) in enumerate(history):
        db.add(
            _txn(
                f"lv_3065_{tag}_{i}",
                f"acc_3065_{tag}",
                amount=-float(price),
                booking_date=booked,
                counterparty_iban=iban,
                counterparty_name="Odido",
            )
        )
    await db.flush()
    return iban


_W = date(2025, 5, 4)
_PLAN = _every(_W, 28, 16, "67.48")
_SECOND = _every(date(2025, 5, 18), 28, 16, "15.00")


# 1. A plan's new price is judged against the plan's lowest price, not its newest (decided, #3065).
#    50.00 for ten steps, 75.00 for two, then 61.00 on the next step, beside 15.00 every four weeks: the
#    61.00 is the plan's price now and is set aside. Judged against the newest price (75.00) it joins no
#    plan, the newest payment is then in no plan, and the payee's 61.00 and 15.00 were not set aside at all.
_FALL_BACK = (
    _every(_W, 28, 10, "50.00")
    + _every(_W + timedelta(days=28 * 10), 28, 2, "75.00")
    + [(_W + timedelta(days=28 * 12), "61.00")]
    + _every(date(2025, 5, 18), 28, 12, "15.00")
)


@pytest.mark.parametrize("after", [1, 10])
async def test_a_price_between_the_plans_lowest_and_newest_is_its_price_now(
    db_session: AsyncSession, after: int
) -> None:
    plans = _by_price_level(_rows(_FALL_BACK))
    assert plans is not None
    assert sorted({abs(tx.amount) for tx in plans[-1]}) == [50, 61, 75]
    today = max(day for day, _ in _FALL_BACK) + timedelta(days=after)
    group = await _payee(db_session, "01", _FALL_BACK, today)
    due = _due(group, today, today + timedelta(days=28))
    assert (_W + timedelta(days=28 * 13), Decimal("61.00")) in due
    assert Decimal("15.00") in {price for _day, price in due}


# 2a. Only a higher price joins a plan: 40.00 on the 67.48 plan's step is no payment of it, so that step
#     stays owed at 67.48. Taken for the plan's payment, the step was paid and its price fell below 67.48.
_LOWER_ON_STEP = _PLAN[:-1] + [(_PLAN[-1][0], "40.00")] + _SECOND


@pytest.mark.parametrize("after", [1, 12])
async def test_a_lower_price_on_a_plans_step_does_not_join_it(
    db_session: AsyncSession, after: int
) -> None:
    plans = _by_price_level(_rows(_LOWER_ON_STEP))
    assert plans is not None
    assert all(abs(tx.amount) != 40 for plan in plans for tx in plan)
    today = max(day for day, _ in _LOWER_ON_STEP) + timedelta(days=after)
    group = await _payee(db_session, "02", _LOWER_ON_STEP, today)
    due = _due(group, today, today + timedelta(days=40))
    assert (_PLAN[-1][0], Decimal("67.48")) in due
    assert {price for _day, price in due} == {Decimal("67.48"), Decimal("15.00")}


# 2b. The newest payment in no plan (#3071, inverted from #3065): a one-off four days after the last 15.00
#     leaves both plans read and set aside. With no price-level reading the payee had no bill at all, and
#     nothing was set aside until a plan's next payment.
@pytest.mark.parametrize("one_off", ["40.00", "4.00"])
async def test_the_plans_are_read_when_the_newest_payment_is_in_no_plan(
    db_session: AsyncSession, one_off: str
) -> None:
    history = _PLAN + _SECOND + [(_SECOND[-1][0] + timedelta(days=4), one_off)]
    plans = _by_price_level(_rows(history))
    assert plans is not None
    assert sorted(sorted({abs(tx.amount) for tx in plan}) for plan in plans) == [
        [15],
        [Fraction("67.48")],
    ]
    today = max(day for day, _ in history) + timedelta(days=1)
    group = await _payee(db_session, "03", history, today)
    due = _due(group, today, today + timedelta(days=40))
    assert sorted(due) == [
        (_PLAN[-1][0] + timedelta(days=28), Decimal("67.48")),
        (_SECOND[-1][0] + timedelta(days=28), Decimal("15.00")),
        (_PLAN[-1][0] + timedelta(days=56), Decimal("67.48")),
    ]


# 2b, continued. Where the newest payment may be a plan's, the days' reading stands, as before #3071: on a
#     plan's step (40.00 where the 67.48 is due: its payment at a lower price, which the plan's reading would
#     leave owed), above the price of the plan nearest its own (82.00 off the step: the 67.48 plan's new price,
#     paid once), or beside a level of three with no cadence whose debits do not all join a plan.
_ODD = [(date(2025, 9, 1), "40.00"), (date(2025, 9, 11), "40.00"), (date(2025, 11, 20), "40.00")]


@pytest.mark.parametrize(
    "newest",
    [
        [(_PLAN[-1][0] + timedelta(days=28), "40.00")],
        [(_SECOND[-1][0] + timedelta(days=4), "82.00")],
        _ODD + [(_SECOND[-1][0] + timedelta(days=4), "4.00")],
    ],
    ids=["on-a-plans-step", "above-its-nearest-plan", "beside-a-level-with-no-cadence"],
)
async def test_where_the_newest_payment_may_be_a_plans_the_days_reading_stands(
    newest: list[tuple[date, str]],
) -> None:
    assert _by_price_level(_rows(_PLAN + _SECOND + newest)) is None


# 2c. A new price paid three times with another price between (#3071): 50.00 for ten steps, then 75.00, 75.00,
#     61.00 and 75.00 on the plan's step, beside 15.00. The 75.00 made a level of three with a 56-day gap and no
#     calendar cadence, and with it there was no price-level reading and no bill. It is the 50.00 plan's price.
_RISE_PAID_THRICE = _FALL_BACK + [
    (_W + timedelta(days=28 * 13), "75.00"),
    (date(2025, 5, 18) + timedelta(days=28 * 12), "15.00"),
]


@pytest.mark.parametrize("after", [1, 20])
async def test_a_new_price_with_another_between_is_the_plans(
    db_session: AsyncSession, after: int
) -> None:
    plans = _by_price_level(_rows(_RISE_PAID_THRICE))
    assert plans is not None
    assert sorted({abs(tx.amount) for tx in plans[-1]}) == [50, 61, 75]
    today = _W + timedelta(days=28 * 13 + after)
    group = await _payee(db_session, f"07{after}", _RISE_PAID_THRICE, today)
    due = _due(group, today, today + timedelta(days=28))
    assert (_W + timedelta(days=28 * 14), Decimal("75.00")) in due
    assert Decimal("15.00") in {price for _day, price in due}


# 3. A card payee's bills called one: the row and its answer stay on Safe to spend, at nothing.
async def test_a_card_payee_called_one_keeps_its_row_and_its_answer(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    today = date(2026, 5, 1)
    with time_machine.travel(_at(today), tick=False):
        await _card_payments(db_session)
        group = await _group(db_session, _CARD_PAYEE, today)
        assert group.duplicate == "suspected" and bills_set_aside(group) == 2
        recurring_expenses.invalidate_recurring_cache()
        before = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        assert [row["duplicate"]["state"] for row in before["bills"]] == ["suspected"]

        await _answer(client, group, "same")
        recurring_expenses.invalidate_recurring_cache()
        after = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        # One row, at nothing: its card's balance is what is set aside for it, as before this row stayed.
        assert [(row["amount"], row["duplicate"]["state"]) for row in after["bills"]] == [
            (0.0, "same")
        ]
        assert after["upcoming_bills"] == 0.0 and after["card_balances_due"] == 50.0
        assert after["safe_to_spend"] == pytest.approx(
            before["safe_to_spend"] + before["upcoming_bills"]
        )

        # The reader changes the answer on that row, as the dashboard does: asked again, each bill set aside.
        kept = after["bills"][0]["duplicate"]
        await _answer(client, group, None, streams=kept["streams"])
        recurring_expenses.invalidate_recurring_cache()
        again = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert again["bills"] == before["bills"]
    assert (
        again["upcoming_bills"] == before["upcoming_bills"]
        and again["safe_to_spend"] == before["safe_to_spend"]
    )


# 3, continued. The kept row is marked as covered by its card, so no reader takes it for a bill: the trace
#    subtracts no bill for it, as on main, where the row was gone.
async def test_the_card_covered_row_is_marked_and_counts_as_no_bill(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    today = date(2026, 5, 1)
    with time_machine.travel(_at(today), tick=False):
        await _card_payments(db_session)
        group = await _group(db_session, _CARD_PAYEE, today)
        recurring_expenses.invalidate_recurring_cache()
        before = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        await _answer(client, group, "same")
        recurring_expenses.invalidate_recurring_cache()
        after = (await client.get("/api/v1/dashboard/safe-to-spend")).json()

    def bills_step(body: dict) -> dict:
        return next(s for s in body["safe_to_spend_trace"]["steps"] if s["op"] == "upcoming_bills")

    assert [row["covered_by_card"] for row in before["bills"]] == [False]
    assert bills_step(before)["count"] == 1
    assert [(row["amount"], row["covered_by_card"]) for row in after["bills"]] == [(0.0, True)]
    assert bills_step(after)["count"] == 0
    assert bills_step(after)["label"].startswith("Subtract 0 known recurring bill(s)")


# 3, after "separate" (#3071). With two cards that name the payee, the card payments cover both bills, so no
#    bill is set aside beside the cards. The row left with the answer on it, and the reader could not change it.
#    It stays, at nothing and marked as its card's, as after "same"; no figure moves.
async def test_a_card_payee_called_two_keeps_its_row_and_its_answer(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    today = date(2026, 5, 1)
    with time_machine.travel(_at(today), tick=False):
        await _card_payments(db_session)
        db_session.add(
            Account(
                id="acc_3071_card",
                iban="NL00BMAS0030711003",
                name="ICS Mastercard",
                balance=-30.0,
                currency="EUR",
                is_active=True,
                is_manual=True,
                is_own_account=True,
                manual_account_kind="card",
                settlement_payee="ICS Card Services",
            )
        )
        await db_session.flush()
        group = await _group(db_session, _CARD_PAYEE, today)
        assert group.duplicate == "suspected" and bills_set_aside(group) == 2
        recurring_expenses.invalidate_recurring_cache()
        before = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        assert before["bills"] == [] and before["card_balances_due"] == 80.0

        await _answer(client, group, "separate")
        recurring_expenses.invalidate_recurring_cache()
        after = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert [
        (row["amount"], row["covered_by_card"], row["duplicate"]["state"]) for row in after["bills"]
    ] == [(0.0, True, "separate")]
    for figure in ("upcoming_bills", "card_balances_due", "safe_to_spend"):
        assert after[figure] == before[figure]
    assert (
        next(s for s in after["safe_to_spend_trace"]["steps"] if s["op"] == "upcoming_bills")[
            "count"
        ]
        == 0
    )


# 4. At month end the alert reads the bill as the month its window ends in (decided, #3065): of the two
#    readings, the one that sets more aside until then, which Safe to spend sets aside from the 1st.
async def test_at_month_end_the_alert_reads_the_month_its_window_ends_in(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    reference = date(2026, 5, 29)
    near = await _near_parts(db_session, reference)
    cheap, dear = near.parts
    # The cheap bill on the 30th of May, the dear one on 1 June, the alert's window from 29 May to 1 June.
    cheap = replace(
        _priced(cheap, "monthly", "7.99"),
        next_expected_date=date(2026, 5, 30),
        last_date=date(2026, 4, 30),
        usual_day=30,
    )
    dear = replace(
        _priced(dear, "monthly", "20.00"),
        next_expected_date=date(2026, 6, 1),
        last_date=date(2026, 5, 1),
        usual_day=1,
    )
    group = replace(near, parts=(cheap, dear), as_one=None, duplicate="same")
    # Safe to spend on 29 May sets the cheap bill aside for May; until 30 June the dear one sets more.
    assert _due(group, reference, date(2026, 5, 31)) == [(date(2026, 5, 30), Decimal("7.99"))]
    assert _due(group, reference, date(2026, 6, 30)) == [(date(2026, 6, 1), Decimal("20.00"))]

    async def _detected(*_a: object, **_k: object) -> list[RecurringExpenseGroup]:
        return [group]

    monkeypatch.setattr(recurring_expenses, "detect_recurring_expenses", _detected)
    named = [
        (a.amount.amount if a.amount else None, a.deadline)
        for a in await alerts_service.upcoming_bill_alerts(db_session, reference)
        if _TWO in a.id
    ]
    assert named == [(Decimal("20.00"), date(2026, 6, 1))]


# 5. A debit on a plan's step joins it only where that plan's price is at least as near its own as any other's,
#    where the plans are read since #3071 only (review of #3071): 150.00 four days before the 15.00 plan's step, beside the 50.00
#    plan that rose to 75.00 with a 61.00 between, was read as the 15.00's new price, and 150.00 was set aside
#    on every step of a plan that pays 15.00 (also paid again on its next step). Where the plans were read before
#    #3071, it joins as before.
_ON_THE_CHEAP_STEP = [(date(2026, 5, 13), "150.00")]


@pytest.mark.parametrize(
    "after_it",
    [[], [(date(2026, 5, 31), "61.00")], [(date(2026, 6, 10), "150.00")]],
    ids=["newest", "then-the-plans-own-price", "then-again-on-its-next-step"],
)
async def test_a_debit_on_a_plans_step_far_from_its_price_is_no_rise_of_it(
    db_session: AsyncSession, after_it: list[tuple[date, str]]
) -> None:
    history = _RISE_PAID_THRICE + _ON_THE_CHEAP_STEP + after_it
    plans = _by_price_level(_rows(history))
    assert all(abs(tx.amount) != 150 for plan in plans or [] for tx in plan)
    today = max(day for day, _ in history) + timedelta(days=1)
    due = await _set_aside(db_session, f"09{len(after_it)}", history, today)
    assert Decimal("150.00") not in {price for _day, price in due}


async def test_where_the_plans_were_read_before_a_debit_on_a_step_joins_as_before() -> None:
    # 150.00 on the 15.00's step twice, the 67.48 plan's last payment a step before: nearer the 67.48's price,
    # and the 67.48 may still pay it, yet the plans were read before #3071, so it joins the 15.00 plan as before.
    history = (
        _PLAN
        + _SECOND
        + [
            (_SECOND[-1][0] + timedelta(days=24), "150.00"),
            (_SECOND[-1][0] + timedelta(days=52), "150.00"),
        ]
    )
    plans = _by_price_level(_rows(history))
    assert plans is not None
    assert [sorted({abs(tx.amount) for tx in plan}) for plan in plans] == [
        [15, 150],
        [Fraction("67.48")],
    ]


# 5b. Where the plans are read only since #3071, a payment that may be a one-off leaves the days' reading as
#     it was: 55.00 four days after the last 15.00 (from two thirds of the 67.48 up, it may be the plan's fall,
#     and the 67.48 was set aside on a step the plan no longer takes); a plan's last payment off its step in its
#     own price level (69.22, or 67.48 itself, eleven days after a 67.48), or a price paid only then (a rise, 107.90 on the
#     67.48's step; a fall, 14.00 for the 15.00), each then a purchase; a lower payment on a plan's step before the other plan's last payment
#     (40.00 where the 67.48 is due); and beside a level of three with no cadence, a rise paid once (95.00).
_D, _S = _PLAN[-1][0], _SECOND[-1][0]
# Two payments a step apart in no plan, under two thirds of the nearest plan's price and off every step, may be
# that plan's new price (review of #3071: read as one-offs, the old price was set aside on a step nobody owes).
_SIXTY = _every(_W, 28, 16, "60.00")
_TWENTIETH = [(date(2025 + (5 + k) // 12, (5 + k) % 12 + 1, 20), "20.00") for k in range(14)]
_THIRTY_FIVE = [(date(2026, 7, 8), "35.00"), (date(2026, 8, 5), "35.00")]


@pytest.mark.parametrize(
    "history",
    [
        _PLAN + _SECOND + [(_S + timedelta(days=4), "55.00")],
        _PLAN + [(_D + timedelta(days=11), "69.22")] + _SECOND + [(_S + timedelta(days=4), "1.16")],
        _PLAN + [(_D + timedelta(days=11), "67.48")] + _SECOND + [(_S + timedelta(days=4), "1.16")],
        _PLAN + _SECOND + [(_D + timedelta(days=26), "107.90"), (_D + timedelta(days=27), "40.28")],
        _PLAN + _SECOND[:-1] + [(_S, "14.00"), (_S + timedelta(days=4), "4.00")],
        _PLAN
        + [(_D + timedelta(days=28), "40.00")]
        + _SECOND
        + [(_S + timedelta(days=28), "15.00"), (_S + timedelta(days=32), "4.00")],
        _RISE_PAID_THRICE + [(_W + timedelta(days=28 * 14), "95.00")],
        _SIXTY + _TWENTIETH + _THIRTY_FIVE,
    ],
    ids=[
        "from-two-thirds-of-its-nearest-plan",
        "a-plans-last-payment-off-its-step",
        "a-plans-last-payment-off-its-step-at-its-price",
        "a-rise-paid-once-then-a-purchase",
        "a-fall-paid-once-then-a-purchase",
        "lower-on-a-step-before-the-other-plans-last",
        "beside-a-level-with-no-cadence-a-rise-paid-once",
        "under-two-thirds-paid-twice-a-step-apart",
    ],
)
async def test_a_payment_that_may_be_a_one_off_leaves_the_days_reading(
    history: list[tuple[date, str]],
) -> None:
    assert _by_price_level(_rows(history)) is None


# 5c. And where they are one-offs the plans are read: one such payment alone; two a step apart at two levels;
#     two at one level off a step apart; one at a price near a plan that has stopped (31.00) but under two thirds
#     of the plans that may still pay it; and a debit on a plan's step exactly as near another plan's price
#     (20.00 between 10.00 and 40.00, twice) joins the plan whose step it is on, as before #3071.
_TEN = _every(_W, 28, 12, "10.00")
_FORTY = _every(_W + timedelta(days=7), 28, 12, "40.00")


@pytest.mark.parametrize(
    ("history", "joined", "free"),
    [
        (_SIXTY + _TWENTIETH + _THIRTY_FIVE[1:], set(), {Fraction(35)}),
        (
            _SIXTY + _TWENTIETH + [(date(2026, 7, 8), "35.00"), (date(2026, 8, 5), "10.00")],
            set(),
            {Fraction(35), Fraction(10)},
        ),
        (
            _SIXTY + _TWENTIETH + [(date(2026, 8, 5), "35.00"), (date(2026, 8, 13), "35.00")],
            set(),
            {Fraction(35)},
        ),
        (
            _SIXTY
            + _TWENTIETH
            + _every(date(2025, 6, 1), 28, 6, "31.00")
            + [(date(2026, 8, 5), "38.00")],
            set(),
            {Fraction(38)},
        ),
        (
            _TEN
            + _FORTY
            + [
                (date(2026, 4, 5), "20.00"),
                (date(2026, 5, 3), "20.00"),
                (date(2026, 5, 20), "1.00"),
            ],
            {Fraction(20)},
            {Fraction(1)},
        ),
    ],
    ids=[
        "one-alone",
        "two-levels",
        "not-a-step-apart",
        "near-a-stopped-plan",
        "a-tie-on-a-plans-step",
    ],
)
async def test_payments_that_are_one_offs_leave_the_plans_read(
    history: list[tuple[date, str]], joined: set[Fraction], free: set[Fraction]
) -> None:
    plans = _by_price_level(_rows(history))
    assert plans is not None
    paid = {abs(tx.amount) for plan in plans for tx in plan}
    assert joined <= paid and not free & paid


# #3082, the follow-up of #3071: a new price off the plan's step, paid three times a step apart at prices that
# span two price levels, so no level of its own reads it. 30.00 every four weeks to 20 July, beside 12.50 that
# goes on, then 50.00, 42.00 and 58.00 on 30 July, 27 August and 24 September: nothing was set aside for the
# plan. Three such payments are the plan's new price; two keep the reading before #3071. Where the other plan's
# payment is newer than the run's, the plan is read both ways, and the higher reading is set aside.
_V1 = (
    _every(date(2025, 7, 21), 28, 14, "30.00")
    + _every(date(2025, 7, 28), 28, 18, "12.50")
    + [(date(2026, 7, 30), "50.00"), (date(2026, 8, 27), "42.00"), (date(2026, 9, 24), "58.00")]
)


@pytest.mark.parametrize(
    ("paid", "today", "due", "both_ways"),
    [
        (
            3,
            date(2026, 10, 2),
            [(date(2026, 10, 19), "12.50"), (date(2026, 10, 22), "58.00")],
            False,
        ),
        (2, date(2026, 10, 2), [(date(2026, 10, 19), "12.50")], False),
        (
            3,
            date(2026, 10, 21),
            [
                (date(2026, 10, 22), "58.00"),
                (date(2026, 11, 16), "12.50"),
                (date(2026, 11, 19), "58.00"),
            ],
            True,
        ),
    ],
    ids=["three-paid", "two-paid", "read-both-ways"],
)
async def test_a_new_price_off_the_step_across_two_levels_is_set_aside(
    db_session: AsyncSession,
    paid: int,
    today: date,
    due: list[tuple[date, str]],
    both_ways: bool,
) -> None:
    history = [row for row in _V1[: len(_V1) - 3 + paid] if row[0] <= today]
    group = await _payee(db_session, f"30820{paid}{today.day}", history, today)
    assert _due(group, today, today + timedelta(days=40)) == [
        (day, Decimal(price)) for day, price in due
    ]
    assert any(part.off_step for part in group.parts) is both_ways


# #3082. A run off the step is the plan's new price, at its newest payment: priced at the plan's average, a fall's
#     run set aside the old price on each of the run's steps. 67.48 every four weeks fell to 45.00, 38.00 and 52.00
#     off its step, beside 15.00: 67.48 was set aside on 30 September where 52.00 is due. And a monthly plan's
#     fall on its own days (67.48 on the 1st, then 45.00, 38.00, 52.00), beside 15.00 every four weeks.
_FALL_RUN = (
    _PLAN
    + _every(date(2025, 5, 18), 28, 18, "15.00")
    + [(date(2026, 7, 8), "45.00"), (date(2026, 8, 5), "38.00"), (date(2026, 9, 2), "52.00")]
)
# The newest payment the run's, with the 15.00 on days of its own: the plans are read only since #3071.
_FALL_RUN_NEWEST = (
    _PLAN
    + _every(date(2025, 5, 25), 28, 17, "15.00")
    + [(date(2026, 7, 8), "45.00"), (date(2026, 8, 5), "38.00"), (date(2026, 9, 2), "52.00")]
)
_MONTHLY_FALL = (
    [(date(2025 + (2 + k) // 12, (2 + k) % 12 + 1, 1), "67.48") for k in range(16)]
    + _every(date(2025, 2, 19), 28, 22, "15.00")
    + [(date(2026, 7, 1), "45.00"), (date(2026, 8, 3), "38.00"), (date(2026, 9, 1), "52.00")]
)


@pytest.mark.parametrize(
    ("history", "today", "due", "both_ways"),
    [
        (
            _FALL_RUN_NEWEST,
            date(2026, 9, 5),
            [
                (date(2026, 9, 13), "15.00"),
                (date(2026, 9, 30), "52.00"),
                (date(2026, 10, 11), "15.00"),
            ],
            False,
        ),
        (
            _FALL_RUN,
            date(2026, 9, 10),
            [(date(2026, 9, 30), "52.00"), (date(2026, 10, 4), "15.00")],
            True,
        ),
        (
            _MONTHLY_FALL,
            date(2026, 10, 1),
            [
                (date(2026, 10, 1), "52.00"),
                (date(2026, 10, 28), "15.00"),
                (date(2026, 11, 1), "52.00"),
            ],
            True,
        ),
        (
            _FALL_RUN_NEWEST + [(date(2026, 9, 4), "4.00")],
            date(2026, 9, 5),
            [
                (date(2026, 9, 13), "15.00"),
                (date(2026, 9, 30), "52.00"),
                (date(2026, 10, 11), "15.00"),
            ],
            False,
        ),
    ],
    ids=["four-weekly-newest", "four-weekly", "monthly", "a-one-off-after-it"],
)
async def test_a_fall_off_the_step_is_set_aside_at_its_newest_price(
    db_session: AsyncSession,
    history: list[tuple[date, str]],
    today: date,
    due: list[tuple[date, str]],
    both_ways: bool,
) -> None:
    group = await _payee(
        db_session,
        f"3082{today.month}{today.day}",
        [row for row in history if row[0] <= today],
        today,
    )
    assert any(part.off_step for part in group.parts) is both_ways
    assert _due(group, today, today + timedelta(days=40)) == [
        (day, Decimal(price)) for day, price in due
    ]


# #3082, the run's rules, on runs at prices across two levels. A run as near another plan's price is no plan's
#     (20.00 between plans at 10.00 and 40.00); a third payment far from the run's price is no part of it; a
#     debit is in one run only (19.50, in the 10.00 plan's run and the 40.00 plan's); a run on days of its own
#     is no plan's: off a monthly plan's day of the month (the 5th after the 26th), or 28 days apart beside a
#     monthly plan that may still pay it; and a run that starts after the plan's next step is past is no new
#     price of it. Read as the plan's, each set aside a step nobody owes.
_RUN_ON = [_TEN[-1][0] + timedelta(days=10 + 28 * k) for k in range(3)]
_MONTHLY_ON_THE_26TH = [
    (date(2025 + (m > 12), (m - 1) % 12 + 1, 26), "115.80") for m in range(1, 23)
] + [(date(2025 + (m > 12), (m - 1) % 12 + 1, 18), "12.50") for m in range(1, 25)]


@pytest.mark.parametrize(
    "history",
    [
        _TEN + _FORTY + [(_RUN_ON[0], "20.00"), (_RUN_ON[1], "17.00"), (_RUN_ON[2], "23.50")],
        _TEN + _FORTY + [(_RUN_ON[0], "16.50"), (_RUN_ON[1], "14.00"), (_RUN_ON[2], "30.00")],
        _MONTHLY_ON_THE_26TH
        + [
            (date(2026, 11, 5), "196.73"),
            (date(2026, 12, 5), "170.00"),
            (date(2027, 1, 5), "215.00"),
        ],
        _every(date(2025, 3, 24), 28, 14, "54.49")
        + [(date(2025 + (m > 12), (m - 1) % 12 + 1, 16), "20.12") for m in range(4, 18)]
        + _every(date(2026, 4, 2), 28, 1, "34.00")
        + _every(date(2026, 4, 30), 28, 1, "29.00")
        + _every(date(2026, 5, 28), 28, 1, "38.00"),
        _every(date(2025, 7, 21), 28, 14, "30.00")
        + _every(date(2025, 7, 28), 28, 17, "12.50")
        + [
            (date(2026, 9, 3), "50.00"),
            (date(2026, 10, 1), "42.00"),
            (date(2026, 10, 29), "58.00"),
        ],
    ],
    ids=[
        "as-near-two-plans",
        "a-third-far-from-its-price",
        "off-a-monthly-plans-day",
        "four-weekly-beside-a-monthly-plan",
        "after-the-next-step",
    ],
)
async def test_a_run_that_is_no_plans_new_price_leaves_the_days_reading(
    history: list[tuple[date, str]],
) -> None:
    assert _by_price_level(_rows(history)) is None


async def test_a_debit_is_in_one_run_only() -> None:
    history = (
        _TEN
        + _FORTY
        + [(_RUN_ON[0], "16.50"), (_RUN_ON[0], "21.50"), (_RUN_ON[1], "19.50")]
        + [(_RUN_ON[2], "14.00"), (_RUN_ON[2], "24.00")]
    )
    plans = _by_price_level(_rows(history))
    assert plans is not None
    paid = [tx.id for plan in plans for tx in plan]
    assert len(paid) == len(set(paid))
    assert {abs(tx.amount) for tx in plans[0]} >= {
        Fraction("16.50"),
        Fraction("19.50"),
        Fraction(14),
    }


# #3082, review: a fall that rose inside its run and fell again (69.49 every four weeks, then 35.24, 41.67 and
#     29.84 off its step, beside 159.98) is no new price of the plan: read as one, its newest payment was a cut
#     beside a rise, and 41.67 was set aside twice where the payments call for 29.84. As before #3071.
async def test_a_fall_that_rose_inside_its_run_is_no_new_price(db_session: AsyncSession) -> None:
    history = (
        _every(date(2026, 2, 20) - timedelta(days=28 * 12), 28, 13, "69.49")
        + [(date(2026, 3, 1), "35.24"), (date(2026, 3, 29), "41.67"), (date(2026, 4, 26), "29.84")]
        + _every(date(2026, 5, 6) - timedelta(days=28 * 14), 28, 15, "159.98")
    )
    today = date(2026, 5, 7)
    assert await _set_aside(db_session, "308211", history, today) == [
        (date(2026, 6, 3), Decimal("159.98"))
    ]


# #3082, with a card. A plan read both ways about its new price off its step is one part to the card that pays
#     its payee: the card's one payment covers the part that sets the least aside (the 15.00), and a part with
#     nothing left to pay this month is no bill for it to cover, so the 15.00 is not set aside beside the card.
_CARD_PAYEE_3082 = "NL00BMAS0030822101"


async def _card_payee(db: AsyncSession, history: list[tuple[date, str]]) -> None:
    db.add(_account("acc_3082_chk", "NL00BMAS0030822001"))
    db.add(
        Account(
            id="acc_3082_visa",
            iban="NL00BMAS0030822002",
            name="ICS Visa",
            balance=-50.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            is_own_account=True,
            manual_account_kind="card",
            settlement_payee="ICS Card Services",
        )
    )
    await db.flush()
    for i, (booked, price) in enumerate(history):
        db.add(
            _txn(
                f"cc_3082_{i}",
                "acc_3082_chk",
                amount=-float(price),
                booking_date=booked,
                counterparty_iban=_CARD_PAYEE_3082,
                counterparty_name="ICS Card Services",
            )
        )
    await db.flush()


@pytest.mark.parametrize(
    ("history", "today", "bills"),
    [
        (_FALL_RUN, date(2026, 10, 5), [("2026-09-30", 52.0), ("2026-10-28", 52.0)]),
        (_MONTHLY_FALL, date(2026, 9, 10), []),
    ],
    ids=["the-least", "nothing-due"],
)
async def test_a_card_covers_the_payees_other_bill_beside_a_new_price_off_the_step(
    client: AsyncClient,
    db_session: AsyncSession,
    history: list[tuple[date, str]],
    today: date,
    bills: list[tuple[str, float]],
) -> None:
    with time_machine.travel(_at(today), tick=False):
        await _card_payee(db_session, [row for row in history if row[0] <= today])
        group = await _group(db_session, _CARD_PAYEE_3082, today)
        assert any(part.off_step for part in group.parts)
        recurring_expenses.invalidate_recurring_cache()
        body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert [(row["expected_date"], row["amount"]) for row in body["bills"]] == bills
    assert body["upcoming_bills"] == sum(amount for _day, amount in bills)
    assert body["card_balances_due"] == 50.0


# #3082, with a card, where the old price still runs beside the run (review of #3082): 67.48 every four weeks to
#     13 July, then 44.00, 38.00 and 52.00 off its step, and the 15.00 newer. Both readings of the plan still expect
#     a payment, so the part kept wraps the higher one; counted by the part alone it had nothing due, the card's
#     one payment covered the payee, and nothing was set aside where 134.96 was before. Beside a 150.00 plan the
#     card pays the plan read both ways, either reading's bills.
def _still_running(other: str) -> list[tuple[date, str]]:
    return (
        _every(date(2026, 7, 13) - timedelta(days=28 * 15), 28, 16, "67.48")
        + [(date(2026, 7, 14), "44.00"), (date(2026, 8, 7), "38.00"), (date(2026, 8, 30), "52.00")]
        + _every(date(2026, 8, 31) - timedelta(days=28 * 15), 28, 16, other)
    )


@pytest.mark.parametrize(
    ("other", "bills"),
    [
        ("15.00", [("2026-08-10", 67.48), ("2026-09-07", 67.48)]),
        ("150.00", [("2026-09-28", 150.0)]),
    ],
    ids=["the-other-sets-less-aside", "the-plan-read-both-ways-sets-less-aside"],
)
async def test_a_card_covers_a_plan_read_both_ways_while_its_old_price_still_runs(
    client: AsyncClient, db_session: AsyncSession, other: str, bills: list[tuple[str, float]]
) -> None:
    today = date(2026, 9, 4)
    with time_machine.travel(_at(today), tick=False):
        await _card_payee(db_session, [row for row in _still_running(other) if row[0] <= today])
        group = await _group(db_session, _CARD_PAYEE_3082, today)
        assert any(part.off_step and part.as_one is not None for part in group.parts)
        recurring_expenses.invalidate_recurring_cache()
        body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    # As before the run was read: the card's one payment covers the part that sets the least aside, either reading.
    assert [(row["expected_date"], row["amount"]) for row in body["bills"]] == bills
    assert body["card_balances_due"] == 50.0


# #3082, continued. Where no plan is read both ways, the card's one payment is one plan's, as before: on 20 June the
#     15.00 has nothing due this month and takes it, and the 67.48 due on the 28th stays set aside.
async def test_a_card_covers_one_plan_as_before_where_none_is_read_both_ways(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    today = date(2026, 6, 20)
    with time_machine.travel(_at(today), tick=False):
        await _card_payee(db_session, [row for row in _PLAN + _SECOND if row[0] <= today])
        group = await _group(db_session, _CARD_PAYEE_3082, today)
        assert len(group.parts) == 2 and not any(part.off_step for part in group.parts)
        recurring_expenses.invalidate_recurring_cache()
        body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert [(row["expected_date"], row["amount"]) for row in body["bills"]] == [
        ("2026-06-28", 67.48)
    ]


# #3082. After "same", where the reading set aside has no day in the alert's window and a part is a plan read
#     both ways about its new price, each bill still alerts on its own next day: the 15.00 of 4 October.
async def test_after_same_the_payees_other_bill_still_alerts_beside_a_new_price_off_the_step(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    iban = "NL00BMAS0030823101"
    asked, reference = date(2026, 9, 6), date(2026, 10, 1)
    with time_machine.travel(_at(asked), tick=False):
        db_session.add(_account("acc_3082_alert", "NL00BMAS0030823001"))
        await db_session.flush()
        for i, (booked, price) in enumerate(row for row in _FALL_RUN if row[0] <= asked):
            db_session.add(
                _txn(
                    f"al_3082_{i}",
                    "acc_3082_alert",
                    amount=-float(price),
                    booking_date=booked,
                    counterparty_iban=iban,
                    counterparty_name="Odido",
                )
            )
        await db_session.flush()
        group = await _group(db_session, iban, asked)
        assert group.duplicate == "suspected" and any(part.off_step for part in group.parts)
        await _answer(client, group, "same")
    with time_machine.travel(_at(reference), tick=False):
        group = await _group(db_session, iban, reference)
        assert group.duplicate == "same"
        recurring_expenses.invalidate_recurring_cache()
        named = [
            (a.amount.amount if a.amount else None, a.deadline)
            for a in await alerts_service.upcoming_bill_alerts(db_session, reference)
            if iban in a.id
        ]
    assert named == [(Decimal("15.00"), date(2026, 10, 4))]
