"""#3060, the follow-ups of #2991 (the reader confirms bills to one payee as one).

WHAT WAS WRONG. After "same bill" Safe to spend set the one bill aside, but three readers still counted
the parts: a card whose payee the bills were set aside the dearest part beside the card's balance, the
alert named each part, and the check that the answer still holds let a payment a step of the shortest
cadence pass. And two plans every four weeks to one IBAN were found on some days only: from the day
their days had walked over the whole month, neither bill was set aside at all.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.services import alerts as alerts_service
from app.services import recurring_expenses
from app.services.recurring_expenses import (
    RecurringExpenseGroup,
    _merged_plan_step,
    bills_set_aside,
    bills_told_apart,
    duplicate_streams,
    with_duplicate_choice,
)
from tests.test_bills_told_apart_are_confirmed_by_the_reader import (
    _TODAY,
    _TWO,
    _TWO_BILLS,
    _WALKING,
    _WALKS,
    _answer,
    _due,
    _group,
    _series,
)
from tests.test_engine import _account, _txn
from tests.test_loan_extra_repayment_keeps_the_instalment import _at

pytestmark = pytest.mark.asyncio


def _month_end(day: date) -> date:
    return date(day.year + day.month // 12, day.month % 12 + 1, 1) - timedelta(days=1)


# 1. A card's payee whose bills the reader called one: one bill, which the card's one payment covers.
_CARD_PAYEE = "NL11ICSC3060101"


async def _card_payments(db: AsyncSession) -> None:
    db.add(_account("acc_3060_chk", "NL00TEST3060CHK"))
    db.add(Account(id="acc_3060_card", iban="NL00TEST3060CARD", name="ICS Visa", balance=-50.0, currency="EUR",
                   is_active=True, is_manual=True, is_own_account=True, manual_account_kind="card",
                   settlement_payee="ICS Card Services"))
    await db.flush()
    for i, (booked, amount) in enumerate(_WALKING):
        db.add(_txn(f"card_3060_{i}", "acc_3060_chk", amount=-float(amount), booking_date=booked,
                    counterparty_iban=_CARD_PAYEE, counterparty_name="ICS Card Services"))
    await db.flush()


async def test_a_card_payee_called_one_bill_is_covered_by_its_one_card(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    today = date(2026, 5, 1)
    with time_machine.travel(_at(today), tick=False):
        await _card_payments(db_session)
        group = await _group(db_session, _CARD_PAYEE, today)
        assert group.duplicate == "suspected" and bills_set_aside(group) == 2
        recurring_expenses.invalidate_recurring_cache()
        before = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        # Two bills and one card: the card pays one, the other stays set aside beside the card's 50.
        assert len(before["bills"]) == 1
        assert before["card_balances_due"] == 50.0

        await _answer(client, group, "same")
        merged = await _group(db_session, _CARD_PAYEE, today)
        assert merged.duplicate == "same" and bills_set_aside(merged) == 1
        after = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    # One bill, the card's payment: its balance is what is set aside for it, not the bill beside it too.
    # Its row stays, at nothing, for the answer on it (#3065).
    assert [row["amount"] for row in after["bills"]] == [0.0]
    assert after["card_balances_due"] == 50.0


# 2. The alert names one bill after "same", the one Safe to spend sets aside.
async def _near_parts(db: AsyncSession, reference: date) -> RecurringExpenseGroup:
    """`_TWO`'s two bills, each due within the alert's window of ``reference``."""
    await _series(db, "al", _TWO, _TWO_BILLS)
    group = await _group(db, _TWO, reference)
    cheap, dear = sorted(group.parts, key=lambda part: part.figures.last.amount if part.figures else 0)
    parts = tuple(
        replace(part, next_expected_date=reference + timedelta(days=n), last_date=reference + timedelta(days=n - 30),
                usual_day=(reference + timedelta(days=n)).day)
        for n, part in ((1, cheap), (2, dear))
    )
    return replace(group, parts=parts, is_active=True)


@pytest.mark.parametrize("state", ["suspected", "same"])
async def test_the_alert_names_one_bill_after_same(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    reference = date(2026, 5, 10)
    group = replace(await _near_parts(db_session, reference), duplicate=state)

    async def _detected(*_a: object, **_k: object) -> list[RecurringExpenseGroup]:
        return [group]

    monkeypatch.setattr(recurring_expenses, "detect_recurring_expenses", _detected)
    named = [(a.amount.amount if a.amount else None, a.deadline)
             for a in await alerts_service.upcoming_bill_alerts(db_session, reference) if _TWO in a.id]
    if state == "suspected":
        assert sorted(named) == [(Decimal("7.99"), date(2026, 5, 11)), (Decimal("12.99"), date(2026, 5, 12))]
    else:
        # The dearer bill, on its day: what Safe to spend sets aside for the one bill.
        due = _due(group, reference, _month_end(reference))
        assert named == [(Decimal("12.99"), date(2026, 5, 12))] == [(price, day) for day, price in due[:1]]


# 3. The check that an answer still holds counts the payments by the merged plan's cadence.
def _priced(bill: RecurringExpenseGroup, cadence: str, price: str | None) -> RecurringExpenseGroup:
    if price is None or bill.figures is None:
        return replace(bill, cadence=cadence, figures=None)
    money = Money(Decimal(price), "EUR")
    return replace(bill, cadence=cadence, figures=bill.figures._replace(last=money, average=money))


async def test_the_merged_plan_steps_as_its_dearest_bill(db_session: AsyncSession) -> None:
    await _series(db_session, "st", _TWO, _TWO_BILLS)
    base = bills_told_apart(await _group(db_session, _TWO))[0]

    def step(*bills: tuple[str, str | None]) -> int | None:
        return _merged_plan_step([_priced(base, cadence, price) for cadence, price in bills])

    assert step(("weekly", "5.00"), ("monthly", "15.00")) == 28
    assert step(("weekly", "25.00"), ("monthly", "15.00")) == 7
    # Of two as dear, and with a price withheld, the longest: never a step shorter than the shortest.
    assert step(("weekly", "15.00"), ("monthly", "15.00")) == 28
    assert step(("weekly", None), ("quarterly", "15.00")) == 84
    assert step(("fortnightly", "15.00"), ("monthly", "15.00")) is None


async def test_a_weekly_bill_beside_the_plan_called_one_asks_again(db_session: AsyncSession) -> None:
    """The plan called one is the dearer monthly bill; four payments in its one step since the answer are
    more than it makes, so the answer no longer holds and each bill is set aside. Counted by the cheaper
    weekly bill's step, as before, they passed."""
    await _series(db_session, "wk", _TWO, _TWO_BILLS)
    group = await _group(db_session, _TWO)
    cheap, dear = sorted(bills_told_apart(group), key=lambda bill: bill.figures.last.amount if bill.figures else 0)
    weekly = replace(cheap, cadence="weekly")
    amount = group.payments[-1][1]
    paid = tuple((_TODAY + timedelta(days=7 * n), amount) for n in range(1, 5))
    called = replace(group, parts=(weekly, dear), payments=group.payments + paid, last_date=_TODAY + timedelta(days=28))
    answers = {(group.key_kind, group.key_value): (duplicate_streams(called), "same", _TODAY)}
    assert with_duplicate_choice(called, answers).duplicate == "suspected"
    # One payment in the plan's step: the answer holds.
    alone = replace(called, payments=group.payments + paid[3:])
    assert with_duplicate_choice(alone, answers).duplicate == "same"


# 4. Two plans every four weeks to one IBAN: both found on every day, never less set aside than is due.
_PLAN = [(date(2026, 5, 4) + timedelta(days=28 * n), "67.48") for n in range(16)]
_SECOND = [(date(2026, 5, 18) + timedelta(days=28 * n), "15.00") for n in range(16)]


@pytest.mark.parametrize("walking", [False, True], ids=["two-plans", "after-the-rise"])
@pytest.mark.parametrize(
    "today", [date(2026, 9, 9), date(2026, 10, 15), date(2026, 11, 20), date(2027, 1, 3), date(2027, 2, 20)]
)
async def test_two_plans_every_four_weeks_to_one_iban_are_both_set_aside(
    db_session: AsyncSession, walking: bool, today: date
) -> None:
    if walking:
        await _series(db_session, "fw", _WALKS, _WALKING)
    await _series(db_session, "fp", _WALKS, [row for row in _PLAN + _SECOND if row[0] < today])
    group = await _group(db_session, _WALKS, today)
    live = [bill for bill in bills_told_apart(group) if bill.is_active]
    assert sorted(bill.figures.last.amount for bill in live if bill.figures) == [Decimal("15.00"), Decimal("67.48")]
    assert group.duplicate == "suspected"
    end = _month_end(today) if _month_end(today) - today >= timedelta(days=28) else _month_end(today + timedelta(days=28))
    due = sum((amount for _day, amount in _due(group, today, end)), Decimal(0))
    truth = sum((Decimal(amount) for day, amount in _PLAN + _SECOND if today <= day <= end), Decimal(0))
    assert due >= truth > 0


# Review of #3060: a bill the amount check lets through whole at a wider spread (energy at 0.8) is cut
# into price levels too; the whole stays beside them, so nothing is set aside below what it was.
_ENERGY = "NL11ENER3060101"
_ENERGY_PRICES = ["100"] * 4 + ["45", "50", "47"] + ["100"] * 3 + ["45", "50", "47"]


async def test_a_bill_read_whole_at_a_wider_spread_keeps_what_it_set_aside(db_session: AsyncSession) -> None:
    from sqlalchemy import select

    from app.models.category import Category

    if "cat_energy" not in set((await db_session.execute(select(Category.id))).scalars().all()):
        db_session.add(Category(id="cat_energy", name="Energy"))
    db_session.add(_account("acc_3060_en", "NL00TEST3060EN"))
    await db_session.flush()
    for m, price in enumerate(_ENERGY_PRICES):
        booked = date(2025 + (8 + m) // 12, (8 + m) % 12 + 1, 15)
        tx = _txn(f"en_3060_{m}", "acc_3060_en", amount=-float(price), booking_date=booked,
                  counterparty_iban=_ENERGY, counterparty_name="Eneco")
        tx.category_id = "cat_energy"
        db_session.add(tx)
    await db_session.flush()
    today = date(2026, 10, 2)
    group = await _group(db_session, _ENERGY, today)
    assert _due(group, today, _month_end(today)) == [(date(2026, 10, 15), Decimal("100.00"))]


# Review of #3060: a plan's new price, paid twice so far, is the plan's, not a one-off beside it.
def _every(first: date, days: int, times: int, price: str) -> list[tuple[date, str]]:
    return [(first + timedelta(days=days * n), price) for n in range(times)]


_W = date(2025, 5, 4)
_RISES = {
    "rise-beside-instalments": (
        "Odido",
        _every(_W, 28, 14, "50.00") + _every(_W + timedelta(days=28 * 14), 28, 2, "65.00")
        + [(date(2025, 9, 12), "25.00"), (date(2025, 10, 13), "25.00"), (date(2025, 11, 12), "25.00")],
        ["65.00"],
    ),
    "dearer-of-a-pair-rises": (
        "Netflix",
        _every(_W, 28, 14, "67.48") + _every(_W + timedelta(days=28 * 14), 28, 2, "82.00")
        + _every(date(2025, 5, 18), 28, 16, "15.00"),
        ["15.00", "82.00"],
    ),
}


@pytest.mark.parametrize("after", [3, 20])
@pytest.mark.parametrize("case", sorted(_RISES))
async def test_a_plans_new_price_is_set_aside(db_session: AsyncSession, case: str, after: int) -> None:
    name, rows, prices = _RISES[case]
    iban = "NL11RISE3060101"
    db_session.add(_account("acc_3060_rs", "NL00TEST3060RS"))
    await db_session.flush()
    for i, (booked, amount) in enumerate(rows):
        db_session.add(_txn(f"rs_3060_{i}", "acc_3060_rs", amount=-float(amount), booking_date=booked,
                            counterparty_iban=iban, counterparty_name=name))
    await db_session.flush()
    today = max(day for day, _ in rows) + timedelta(days=after)
    group = await _group(db_session, iban, today)
    due = _due(group, today, today + timedelta(days=28))
    for price in prices:
        assert Decimal(price) in {amount for _day, amount in due}, (price, due)


# Review of #3060: a whole the days kept to its day is waived through the amount check (#2656); the
# price levels beside it may not take it away.
_HOUSING = "NL11HOUS3060101"
_HOUSING_ROWS = [
    ("2024-04-18", "60.15"), ("2024-05-06", "14.17"), ("2024-06-18", "59.97"), ("2024-07-18", "55.85"),
    ("2024-08-06", "14.04"), ("2024-09-18", "60.45"), ("2024-10-18", "55.63"), ("2024-11-18", "62.11"),
    ("2024-12-06", "14.54"), ("2025-01-18", "58.37"), ("2025-02-18", "63.13"), ("2025-03-18", "63.30"),
    ("2025-04-06", "14.80"), ("2025-05-06", "14.98"), ("2025-06-06", "14.29"),
]


async def test_a_whole_the_days_keep_to_its_day_stays_set_aside(db_session: AsyncSession) -> None:
    from sqlalchemy import select

    from app.models.category import Category

    if "cat_housing" not in set((await db_session.execute(select(Category.id))).scalars().all()):
        db_session.add(Category(id="cat_housing", name="Housing"))
    db_session.add(_account("acc_3060_hs", "NL00TEST3060HS"))
    await db_session.flush()
    for i, (booked, price) in enumerate(_HOUSING_ROWS):
        tx = _txn(f"hs_3060_{i}", "acc_3060_hs", amount=-float(price), booking_date=date.fromisoformat(booked),
                  counterparty_iban=_HOUSING, counterparty_name="Woonstad")
        tx.category_id = "cat_housing"
        db_session.add(tx)
    await db_session.flush()
    today = date(2025, 6, 8)
    with time_machine.travel(_at(today), tick=False):
        group = await _group(db_session, _HOUSING, today)
    # As main sets it aside: the whole, two payments of 14.80 in the next 62 days.
    due = sum((amount for _day, amount in _due(group, today, today + timedelta(days=62))), Decimal(0))
    assert due >= Decimal("29.60")
