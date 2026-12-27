"""A refund is a spend undone: it nets the envelope's Spent, and it is not income (#1236).

HER RULING OF 20 SEPTEMBER 2026, form (a). Since #1231 a shop's refund is filed under the shop's
expense category; read as outflows only, the +12,50 left the envelope that paid and reached Ready
to assign — the euro was in one place (R18) but the wrong one. So `spent` per envelope is minus
the sum of EVERY amount on it, `available = opening + budgeted - spent` stands as written, the row
says what came back, and the three readers of one figure — the board, the alert, the running
balance — move together. Each claim below was broken deliberately (the sign filter put back in
`_sum_spending_for_month`, in the alert, in the rollover's month walk, the income branch filter
removed) and the test named it.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import alerts, budget_envelopes, budget_rollover

pytestmark = pytest.mark.asyncio

_CID = "cat_groceries_refund"
_INCOME = "cat_income"


def _month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


async def _seed(db: AsyncSession, month: date, *, budget: float = 300.0) -> None:
    db.add(
        Account(
            id="acc_refund", iban="NL91SPNREFUND001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(Category(id=_CID, name="Groceries", monthly_budget=budget))
    if await db.get(Category, _INCOME) is None:
        db.add(Category(id=_INCOME, name="Income"))
    await db.flush()
    db.add(
        BudgetEnvelope(
            id="env_refund", month_key=_month_key(month), category_id=_CID,
            opening_balance=0.0, budgeted_amount=budget, spent_amount=0.0,
            rollover_in=0.0, rollover_out=0.0, closing_balance=0.0, status="open",
        )
    )
    await db.commit()


def _txn(tid: str, day: date, amount: float, *, category: str | None = _CID) -> Transaction:
    return Transaction(
        id=tid, account_id="acc_refund", booking_date=day, value_date=day,
        amount=amount, currency="EUR", category_id=category,
        counterparty_name="Supermarket", is_internal_transfer=False,
    )


async def _row(client: AsyncClient, month_key: str) -> dict:
    payload = (await client.get("/api/v1/budgets/envelopes", params={"month_key": month_key})).json()
    return next(item for item in payload["items"] if item["category_id"] == _CID)


async def test_a_refund_lowers_spent_raises_available_and_is_said_on_the_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    month = date(2026, 6, 1)
    await _seed(db_session, month)
    db_session.add_all([
        _txn("txn_out_1", date(2026, 6, 3), -150.0),
        _txn("txn_out_2", date(2026, 6, 12), -50.0),
        _txn("txn_back", date(2026, 6, 14), 12.5),
    ])
    await db_session.commit()

    row = await _row(client, "2026-06")
    assert row["spent_amount"] == pytest.approx(187.5), "200 out, 12,50 back: net 187,50"
    assert row["available_amount"] == pytest.approx(300.0 - 187.5)
    assert row["refunded_amount"] == pytest.approx(12.5), "the subline's segment: what came back"


async def test_a_month_with_only_a_refund_reads_below_zero_and_says_so(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her edge case: more back than out. The figure carries its sign; nothing absorbs it."""
    month = date(2026, 6, 1)
    await _seed(db_session, month, budget=100.0)
    db_session.add(_txn("txn_only_back", date(2026, 6, 5), 30.0))
    await db_session.commit()

    row = await _row(client, "2026-06")
    assert row["spent_amount"] == pytest.approx(-30.0)
    assert row["available_amount"] == pytest.approx(130.0), "above budgeted + opening, and correct"
    assert row["refunded_amount"] == pytest.approx(30.0)


async def test_nothing_back_prints_no_segment(client: AsyncClient, db_session: AsyncSession) -> None:
    month = date(2026, 6, 1)
    await _seed(db_session, month)
    db_session.add(_txn("txn_out_only", date(2026, 6, 3), -80.0))
    await db_session.commit()

    row = await _row(client, "2026-06")
    assert row["spent_amount"] == pytest.approx(80.0)
    assert row["refunded_amount"] == 0.0


async def test_a_refund_without_a_rate_is_withheld_never_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1957: `refunded or zero` printed 0 where the refund could not be converted, the one value
    that says "nothing came back". A withheld refund stays withheld, like the Spent it is inside."""
    month = date(2026, 6, 1)
    await _seed(db_session, month)
    no_rate = _txn("txn_back_no_rate", date(2026, 6, 14), 12.5)
    no_rate.currency = "SEK"
    db_session.add_all([_txn("txn_out_eur", date(2026, 6, 3), -80.0), no_rate])
    await db_session.commit()

    row = await _row(client, "2026-06")
    assert row["spent_amount"] is None, "the refund is inside Spent, so Spent is withheld too"
    assert row["refunded_amount"] is None, "withheld, not 0"
    assert await budget_envelopes.refunds_for_month(db_session, "2026-06", [_CID]) == {_CID: None}


async def test_the_running_balance_visits_a_month_that_holds_only_a_refund(
    db_session: AsyncSession,
) -> None:
    """The rollover's walk used to select months by outflow; a refund-only month was skipped and
    the next month opened without it."""
    # The envelope's first month is May, so the running balance is anchored there.
    await _seed(db_session, date(2026, 5, 1), budget=0.0)
    db_session.add_all([
        _txn("txn_may_out", date(2026, 5, 20), -100.0),
        _txn("txn_jun_back", date(2026, 6, 4), 25.0),
    ])
    await db_session.commit()

    category = await db_session.get(Category, _CID)
    assert category is not None
    derived = await budget_rollover.derived_for_categories(db_session, [category], month_key="2026-07")
    july = derived[_CID]
    # May: 100 out on nothing assigned -> -100 available, and a shortfall does not roll (it is
    # floored to 0 for the next month, owner's rule of 9 September). June: 25 back on an opening of
    # 0 -> 25 available. July opens on that 25 — which only exists if the walk visited June.
    assert float(july.opening_balance.amount) == pytest.approx(25.0), (
        "June held only a refund; a walk that selects months by outflow skips it and July opens on 0"
    )


async def test_the_overrun_alert_reads_the_same_net_figure(
    db_session: AsyncSession,
) -> None:
    """280 out of 300 fires the overrun alert; 280 out with 40 back is 240, and it does not."""
    today = today_local()
    month = date(today.year, today.month, 1)
    await _seed(db_session, month)
    db_session.add_all([
        _txn("txn_now_out", month, -280.0),
        _txn("txn_now_back", month, 40.0),
    ])
    await db_session.commit()

    fired = await alerts.detect_alerts(db_session, low_balance_threshold=0.0)
    overrun = [a for a in fired if a.kind == "budget_overrun" and a.category_id == _CID]
    assert overrun == [], "240 of 300 is 80%: the alert must read the net figure the board shows"


async def test_a_categorised_refund_is_not_income_but_an_uncategorised_inflow_still_is(
    db_session: AsyncSession,
) -> None:
    """Her confirmation: a refund no longer counts in the board's expected income. An inflow with
    no category keeps counting, as it always did; salary under the income branch too."""
    await _seed(db_session, date(2026, 7, 1))
    if await db_session.get(Category, "cat_uncategorized") is None:
        db_session.add(Category(id="cat_uncategorized", name="Uncategorised"))
        await db_session.flush()
    db_session.add_all([
        # On the 1st, so the ledger has seen all three months of the window whole (#1622).
        _txn("txn_salary", date(2026, 4, 1), 3000.0, category=_INCOME),
        _txn("txn_unknown_in", date(2026, 5, 2), 60.0, category=None),
        # The app's own "no category": a manual entry typed without one is stored under this id.
        _txn("txn_uncategorised_in", date(2026, 5, 3), 40.0, category="cat_uncategorized"),
        _txn("txn_refund_in", date(2026, 6, 6), 12.5),
    ])
    await db_session.commit()

    expected = await budget_envelopes.expected_income(db_session, month_key="2026-07")
    assert expected is not None
    assert float(expected.amount) == pytest.approx(
        round((3000.0 + 60.0 + 40.0) / budget_envelopes.INCOME_MONTHS_AVERAGED, 2)
    ), "the 12,50 under Groceries is a spend undone, not income"


async def test_the_row_a_write_answers_with_carries_the_refund_too(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """One field, one answer: the row an adjust returns says the same 12,50 the board says."""
    month = date(2026, 6, 1)
    await _seed(db_session, month)
    db_session.add_all([
        _txn("txn_w_out", date(2026, 6, 3), -100.0),
        _txn("txn_w_back", date(2026, 6, 14), 12.5),
    ])
    await db_session.commit()

    written = await client.post(
        "/api/v1/budgets/envelopes/adjust",
        json={"month_key": "2026-06", "category_id": _CID, "amount": 10.0},
    )
    assert written.status_code == 200, written.text
    assert written.json()["refunded_amount"] == pytest.approx(12.5)
    assert written.json()["spent_amount"] == pytest.approx(87.5)
