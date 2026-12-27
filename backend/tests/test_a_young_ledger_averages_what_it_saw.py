"""An average of months divides by the months the ledger saw whole (#1622).

A month before the first booking is not a month in which nothing happened, and the month the first
booking falls in holds only the days after it. Four averages counted one or the other as a month:
the Safe-to-spend burn (and with it the runway), the envelope board's Average spent, its one-click
suggestion and its expected income. Each case below is a ledger two whole months old, which every
install is at some point, and each assertion fails on the code before the fix.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes, observed_months

pytestmark = pytest.mark.asyncio

#: The dashboard's clock for the burn case: its six-month window is March to August.
_TODAY = date(2026, 9, 20)
#: The envelope board's month for the other cases: their windows end with May.
_MONTH = "2026-06"


def _account(account_id: str, iban: str, *, balance: float = 0.0) -> Account:
    return Account(
        id=account_id, iban=iban, name="Payment account", balance=balance, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True,
    )


def _txn(
    tid: str, account_id: str, on: date, amount: float, category: str | None = None
) -> Transaction:
    return Transaction(
        id=tid, account_id=account_id, booking_date=on, value_date=on, amount=amount,
        currency="EUR", category_id=category, counterparty_name="Shop",
        is_internal_transfer=False,
    )


async def test_a_month_counts_from_the_ledgers_first_1st(db_session: AsyncSession) -> None:
    """The rule of #763 in one place. A ledger that begins on the 1st keeps that month; one that
    begins on the 27th counts from the next, across a year end too; a scope with no booking has no
    first month. The caller's filters decide which bookings open the ledger."""
    db_session.add(_account("acc_young_rule", "NL91YOUNG0000000001"))
    await db_session.flush()
    scope = [Transaction.account_id == "acc_young_rule"]

    assert await observed_months.first_whole_month(db_session, scope) is None

    db_session.add(_txn("txn_rule_dec", "acc_young_rule", date(2025, 12, 27), -10.0))
    await db_session.flush()
    assert await observed_months.first_whole_month(db_session, scope) == date(2026, 1, 1)

    db_session.add(_txn("txn_rule_nov", "acc_young_rule", date(2025, 11, 1), -10.0))
    await db_session.flush()
    assert await observed_months.first_whole_month(db_session, scope) == date(2025, 11, 1)

    narrowed = [*scope, Transaction.booking_date >= date(2025, 12, 1)]
    assert await observed_months.first_whole_month(db_session, narrowed) == date(2026, 1, 1)


async def test_the_burn_and_the_runway_leave_out_the_month_the_ledger_began_in(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The measured case. 100 from the 27th of June, then 1000 in July and in August, and a buffer
    of 7000: the burn is 1000 and the buffer lasts 7.0 months. With June averaged as a month the
    card read 700 and 10.0, three months more than the ledger shows. The trace names the months
    the burn was taken over, so the panel a reader opens to check it agrees."""
    monkeypatch.setattr("app.api.v1.endpoints.dashboard.today_local", lambda: _TODAY)
    monkeypatch.setattr("app.api.v1.endpoints._dashboard_helpers.today_local", lambda: _TODAY)

    async def _no_bills(*_args: object, **_kwargs: object) -> list[object]:
        return []

    monkeypatch.setattr("app.services.recurring_expenses.detect_recurring_expenses", _no_bills)
    db_session.add(_account("acc_young_burn", "NL91YOUNG0000000002", balance=7000.0))
    await db_session.flush()
    db_session.add_all([
        _txn("txn_burn_jun", "acc_young_burn", date(2026, 6, 27), -100.0),
        _txn("txn_burn_jul", "acc_young_burn", date(2026, 7, 10), -1000.0),
        _txn("txn_burn_aug", "acc_young_burn", date(2026, 8, 10), -1000.0),
    ])
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/safe-to-spend")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["monthly_burn"] == pytest.approx(1000.0)
    assert body["runway_months"] == pytest.approx(7.0)
    assert [i["name"] for i in body["monthly_burn_trace"]["inputs"]] == ["2026-07", "2026-08"]


async def test_average_spent_divides_by_the_months_the_ledger_saw(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """400 in April and 400 in May, on a ledger begun on 1 April: the average is 400. It was
    divided by twelve whatever the ledger's age, and proposed 66.67, a budget at a sixth of what
    the envelope costs."""
    db_session.add(_account("acc_young_avg", "NL91YOUNG0000000003", balance=1000.0))
    # A planned envelope, as in `test_auto_assign.py` (#1257): with the plan at 0 and nothing
    # assigned or held the row is not on the board. The plan's figure is not what is averaged.
    for cat in (await db_session.execute(select(Category))).scalars().all():
        cat.monthly_budget = 50.0 if cat.id == "cat_groceries" else 0.0
    db_session.add(
        BudgetEnvelope(
            id="env_young_avg", month_key=_MONTH, category_id="cat_groceries",
            opening_balance=0.0, budgeted_amount=0.0, spent_amount=0.0, closing_balance=0.0,
            rollover_in=0.0, rollover_out=0.0, status="open",
        )
    )
    await db_session.flush()
    db_session.add_all([
        _txn("txn_avg_apr", "acc_young_avg", date(2026, 4, 1), -400.0, "cat_groceries"),
        _txn("txn_avg_may", "acc_young_avg", date(2026, 5, 12), -400.0, "cat_groceries"),
    ])
    await db_session.commit()

    resp = await client.get("/api/v1/budgets/envelopes/auto-assign", params={"month_key": _MONTH})
    assert resp.status_code == 200, resp.text
    options = {o["strategy"]: o for o in resp.json()["options"]}

    assert options["averageSpent"]["wanted"] == pytest.approx(400.0, abs=0.01)


async def test_the_suggestion_is_the_median_of_the_months_the_ledger_saw(
    db_session: AsyncSession,
) -> None:
    """300 in April and 500 in May on a ledger begun on 1 April: the median of the two is 400.
    March had not happened to this ledger, and as a zero it made the median of three 300."""
    db_session.add(_account("acc_young_sugg", "NL91YOUNG0000000004"))
    await db_session.flush()
    db_session.add_all([
        _txn("txn_sugg_apr", "acc_young_sugg", date(2026, 4, 1), -300.0, "cat_groceries"),
        _txn("txn_sugg_may", "acc_young_sugg", date(2026, 5, 12), -500.0, "cat_groceries"),
    ])
    await db_session.commit()

    got = await budget_envelopes.suggested_allocations(
        db_session, _MONTH, ["cat_groceries"], openings={}
    )

    assert got["cat_groceries"] == Money(Decimal(400), "EUR")


async def test_expected_income_waits_until_the_ledger_has_seen_its_three_months(
    db_session: AsyncSession,
) -> None:
    """3000 on 1 April and on 1 May, asked in June: two of the sentence's three months exist, and
    divided by three they promised 2000. The sentence names three months, so the estimate waits
    for three, and once the ledger holds March from its 1st it is the salary, 3000."""
    db_session.add(_account("acc_young_income", "NL91YOUNG0000000005"))
    await db_session.flush()
    db_session.add_all([
        _txn("txn_inc_apr", "acc_young_income", date(2026, 4, 1), 3000.0),
        _txn("txn_inc_may", "acc_young_income", date(2026, 5, 1), 3000.0),
    ])
    await db_session.commit()

    assert await budget_envelopes.expected_income(db_session, month_key=_MONTH) is None

    db_session.add(_txn("txn_inc_mar", "acc_young_income", date(2026, 3, 1), 3000.0))
    await db_session.commit()

    assert await budget_envelopes.expected_income(db_session, month_key=_MONTH) == Money(
        Decimal(3000), "EUR"
    )
