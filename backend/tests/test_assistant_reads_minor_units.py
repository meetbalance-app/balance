"""The copilot and the question screen read a booking's amount from its `amount_minor` twin (#1852 PR3a).

Three kinds of row are where the twin and the float column could tell a different story, and each
is pinned here on the answers that read it:

- a sub-cent float (-0.004 EUR): its twin is 0, so it is neither money in nor money out;
- a missing twin (an amount past the exact range): its sign is unknown, so a sum over either side
  is withheld rather than short, a bound matches it nowhere and the question screen reads it as
  unread;
- yen beside euros: a bound and a size band are compared at each currency's own decimals.
"""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import assistant, questions
from app.services.assistant_agent import _recent_transactions

pytestmark = pytest.mark.asyncio

ACCOUNT = "acc_pr3a"
DAY = date(2026, 9, 15)
#: Past the exact range: 10^14 euros is 10^16 cents, more than a twin holds, so the twin is NULL.
UNREADABLE = -1e14


def _account() -> Account:
    return Account(
        id=ACCOUNT, iban="NL00PR3A0000000001", name="Pr3a", balance=0.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True, manual_account_kind="checking",
    )


def _row(
    txn_id: str, amount: float, *, currency: str = "EUR", name: str = "Shop", category: str | None = None,
    day: date = DAY,
) -> Transaction:
    return Transaction(
        id=txn_id, account_id=ACCOUNT, booking_date=day, value_date=day, amount=amount, currency=currency,
        counterparty_name=name, category_id=category, is_internal_transfer=False,
    )


async def _seed(db: AsyncSession, *rows: Transaction) -> None:
    db.add(_account())
    await db.flush()
    db.add_all(rows)
    await db.commit()


async def _ask(db: AsyncSession, intent: str):
    query = AssistantQuery(
        intent=intent, period_label="custom", date_from=date(2026, 9, 1), date_to=date(2026, 9, 30)
    )
    return await assistant._execute_query(db, query, source="local")


async def test_the_seeded_twins_are_what_the_cases_need(db_session: AsyncSession) -> None:
    await _seed(db_session, _row("t_sub", -0.004), _row("t_big", UNREADABLE), _row("t_yen", -5000, currency="JPY"))
    twins = {t.id: t.amount_minor for t in await db_session.run_sync(lambda s: s.query(Transaction).all())}
    assert twins == {"t_sub": 0, "t_big": None, "t_yen": -5000}


async def test_a_sub_cent_row_is_neither_money_in_nor_money_out(db_session: AsyncSession) -> None:
    await _seed(
        db_session,
        _row("t_paid", -10.0, name="Baker"),
        _row("t_sub_out", -0.004, name="Dust Ltd"),
        _row("t_sub_in", 0.004, name="Crumb Ltd"),
    )

    expense = await _ask(db_session, "expense_total")
    income = await _ask(db_session, "income_total")
    cashflow = await _ask(db_session, "cashflow")
    merchants = await _ask(db_session, "merchant_count")
    average = await _ask(db_session, "average_transaction")
    biggest = await _ask(db_session, "biggest_expense")

    # The float column counted the -0.004 as a payment and the +0.004 as income; their twins are 0.
    assert (expense.txn_count, income.txn_count, cashflow.txn_count) == (1, 0, 1)
    assert expense.value.amount == Decimal("10.00")
    assert merchants.value == 1
    assert average.value.amount == Decimal("10.00") and average.txn_count == 1
    assert biggest.entity == "Baker"


async def test_a_row_without_a_twin_withholds_both_sides(db_session: AsyncSession) -> None:
    # Same day: the later id is the latest payment, so `last_payment` reaches the unreadable row.
    await _seed(db_session, _row("t_paid", -10.0, name="Baker"), _row("t_zz_big", UNREADABLE, name="Huge Co"))

    expense = await _ask(db_session, "expense_total")
    income = await _ask(db_session, "income_total")
    last = await _ask(db_session, "last_payment")
    biggest = await _ask(db_session, "biggest_expense")

    # Its sign is unknown without the float, so it sits in both sets and neither sum comes up short.
    assert math.isnan(expense.value) and math.isnan(income.value)
    assert (expense.txn_count, income.txn_count) == (2, 1)
    # The latest payment is the unreadable row: its figure is withheld, never read as zero.
    assert last.understood and last.entity == "Huge Co" and math.isnan(last.value)
    # The unreadable row may be the biggest, so the biggest is withheld, never the 10.00 beside it.
    assert biggest.entity is None and math.isnan(biggest.value)


async def test_the_agent_bounds_and_orders_on_each_currencys_decimals(db_session: AsyncSession) -> None:
    await _seed(
        db_session,
        _row("t_eur", -50.0, name="Euro shop"),
        # 1000 yen is 1000 minor units against the 5000 of 50.00 euro: raw minor units rank it below.
        _row("t_yen", -1000, currency="JPY", name="Yen shop"),
        _row("t_round", 49.996, name="Rounded refund"),
        _row("t_sub", -0.004, name="Dust Ltd"),
        _row("t_big", UNREADABLE, name="Huge Co"),
    )

    async def names(**kwargs: object) -> list[str]:
        return [row["name"] for row in await _recent_transactions(db_session, limit=20, **kwargs)]

    # Largest first as each amount reads, yen beside euro; the twin of 49.996 is 50.00, a tie with
    # the 50.00 payment, so only the set of the two is pinned; the row without a twin comes last.
    ranked = await names(order="amount")
    assert ranked[0] == "Yen shop"
    assert set(ranked[1:3]) == {"Euro shop", "Rounded refund"}
    assert ranked[3:] == ["Dust Ltd", "Huge Co"]
    # Money out by the twin: the -0.004 is not, the unreadable row may be.
    assert await names(order="amount", flow="out") == ["Yen shop", "Euro shop", "Huge Co"]
    assert await names(order="amount", flow="in") == ["Rounded refund", "Huge Co"]
    # At least 50 in the row's own currency: 1000 yen is, and so is 49.996, which reads 50.00.
    assert set(await names(min_amount=Decimal("50"))) == {"Euro shop", "Yen shop", "Rounded refund"}
    assert set(await names(min_amount=Decimal("50.01"))) == {"Yen shop"}
    # At most 50: the two fifties and the zero; 1000 yen is not, the unreadable row is nowhere.
    assert set(await names(max_amount=Decimal("50"))) == {"Euro shop", "Rounded refund", "Dust Ltd"}
    assert set(await names(max_amount=Decimal("49.99"))) == {"Dust Ltd"}
    assert set(await names(min_amount=Decimal("1"), max_amount=Decimal("1000"))) == {
        "Euro shop", "Yen shop", "Rounded refund",
    }
    listed = await _recent_transactions(db_session, merchant="Huge Co")
    assert [row["amount"] for row in listed] == [None]


async def test_the_question_screens_usage_bands_each_row_in_its_own_currency(db_session: AsyncSession) -> None:
    await _seed(
        db_session,
        _row("t_almost_ten", -9.996, category="cat_groceries"),
        _row("t_yen", -500, currency="JPY", category="cat_groceries"),
        _row("t_cents", -9.99, category="cat_groceries"),
        _row("t_sub", -0.004, category="cat_groceries"),
        _row("t_big", UNREADABLE, category="cat_groceries"),
        _row("t_in", 12.0, category="cat_groceries"),
    )

    usage = await questions._usage(db_session)

    # -9.996 reads 10.00, the second band as `_band` puts it; 500 yen is under 1000 yen, the third.
    # The sub-cent row is no money either way and the unreadable row's band and sign are unknown.
    assert dict(usage.by_band) == {
        (False, 0): {"cat_groceries": 1},
        (False, 1): {"cat_groceries": 1},
        (False, 2): {"cat_groceries": 1},
        (True, 1): {"cat_groceries": 1},
    }
    assert questions._band(questions._amount(-999, None, "EUR", "EUR")) == 0
    assert questions._band(questions._amount(-1000, None, "EUR", "EUR")) == 1
    assert dict(usage.by_direction) == {False: {"cat_groceries": 3}, True: {"cat_groceries": 1}}


async def test_a_waiting_row_without_a_twin_is_unread_with_no_direction(db_session: AsyncSession) -> None:
    await _seed(
        db_session,
        _row("t_big", UNREADABLE, name="Huge Co"),
        _row("t_small", -12.5, name="Small Co"),
        _row("t_mixed_out", -20.0, name="Mixed Co"),
        _row("t_mixed_big", -UNREADABLE, name="Mixed Co"),
    )

    by_party = {q["party"]: q for q in await questions.build_questions(db_session)}

    # The float column read it as a payment of 10^14; without the twin it is not read at all.
    assert by_party["Huge Co"]["amount_total"] is None
    assert by_party["Huge Co"]["direction"] is None
    assert by_party["Small Co"]["amount_total"].amount == Decimal("12.50")
    assert by_party["Small Co"]["direction"] == "out"
    # One readable payment beside a row of unknown sign: the group claims neither way, as the
    # copilot counts that row both as money in and as money out.
    assert by_party["Mixed Co"]["amount_total"] is None
    assert by_party["Mixed Co"]["direction"] is None


async def test_a_trip_with_an_unreadable_payment_has_no_total(db_session: AsyncSession) -> None:
    def abroad(index: int, amount: float) -> Transaction:
        return _row(f"t_trip_{index}", amount, name="Cafe | Madrid, Land: ESP", day=date(2026, 9, 1 + index))

    await _seed(db_session, *(abroad(i, -10.0) for i in range(7)), abroad(7, UNREADABLE))

    trips = await questions._trips(db_session, lambda _key: False, "EUR")

    assert [trip["rows"] for trip in trips] == [8]
    assert trips[0]["amount_total"] is None


async def test_a_trip_reads_its_total_from_the_twins(db_session: AsyncSession) -> None:
    def abroad(index: int, amount: float) -> Transaction:
        return _row(f"t_trip_{index}", amount, name="Cafe | Madrid, Land: ESP", day=date(2026, 9, 1 + index))

    await _seed(db_session, *(abroad(i, -10.0) for i in range(7)), abroad(7, -0.004))

    trips = await questions._trips(db_session, lambda _key: False, "EUR")

    assert [trip["rows"] for trip in trips] == [8]
    assert trips[0]["amount_total"].amount == Decimal("70.00")
