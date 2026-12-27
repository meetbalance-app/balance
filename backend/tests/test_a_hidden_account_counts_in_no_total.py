"""A hidden account leaves every figure that filters on accounts, as it leaves the panel (#1621).

Hide wrote `is_active = False` until #579, which took an account out of every figure until the next
sync put it back. #579 gave the reader's word its own column, `hidden_by_user`, and only
`GET /accounts` read it: the panel's total and the Safe-to-spend card's low point left a hidden
account out, while net worth, the buffer, Ready to assign, the cashflow scope, the currency card,
the balance statement, the savings goals and two alerts still counted it. On the ledger below the
panel said 1,000 and net worth 6,000 — or nothing at all, because a hidden card whose sign was never
established withheld net worth for an account the reader could no longer see.

The help says a hidden account "leaves the board, the totals and the lists". Every reader now asks
`Account.counts_in_totals()`, and each test below was red before it did. The last one restores the
account and watches it come back, so the tests measure the flag and not an empty ledger.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import _eb_account_ids
from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import alerts, budget_rollover, net_worth_history, report_planner
from app.services.net_worth import compute_net_worth_traced
from app.services.net_worth_entries import LEG_ACCOUNT
from app.services.report_scope import SCOPE_CASHFLOW, build_scope

pytestmark = pytest.mark.asyncio


def _eur(amount: float) -> Money:
    """A euro amount of the statement, exactly: its lines are `Money` of the base (#1849)."""
    return Money(Decimal(repr(amount)), "EUR")


VISIBLE = "acc_1621_visible"
HIDDEN = "acc_1621_hidden"
BROKER = "acc_1621_broker"
SAVINGS = "acc_1621_savings"
CARD = "acc_1621_card"

#: What the panel shows: the one account in view.
IN_VIEW = 1000.0


def _account(
    account_id: str,
    balance: float,
    kind: str,
    *,
    manual: bool = False,
    hidden: bool = True,
    **extra: object,
) -> Account:
    """An own, active EUR account, synced unless `manual`, hidden unless `hidden` says otherwise."""
    short = account_id.removeprefix("acc_1621_")
    return Account(
        id=account_id,
        iban=f"NL00HIDE{short.upper():0>10}",
        name=f"{short.title()} 1621",
        balance=balance,
        currency="EUR",
        is_active=True,
        is_manual=manual,
        is_own_account=True,
        hidden_by_user=hidden,
        manual_account_kind=kind,
        **extra,
    )


def _txn(txn_id: str, account_id: str, day: date, amount: float) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id=account_id,
        booking_date=day,
        value_date=day,
        amount=amount,
        currency="EUR",
        counterparty_name="Bakery 1621",
        is_internal_transfer=False,
    )


async def _ledger(db: AsyncSession) -> date:
    """1,000 in view; a payment account, a broker, a savings goal and a card the reader hid."""
    today = today_local()
    db.add_all([
        _account(VISIBLE, IN_VIEW, "checking", hidden=False),
        # 5,000 under its own floor of 10,000: counted, the low-balance alert names it.
        _account(HIDDEN, 5000.0, "checking", low_balance_threshold=10000.0),
        # A tracking kind: Ready to assign takes it off a total it must no longer be in.
        _account(BROKER, 2000.0, "broker", manual=True),
        # A goal: counted, the goals card draws it.
        _account(SAVINGS, 400.0, "savings", manual=True, savings_goal=3000.0),
        # A synced card standing positive, a sign the wire never established: counted, it withholds
        # net worth and the board names it.
        _account(CARD, 250.0, "card"),
    ])
    await db.flush()
    db.add_all([
        _txn("t1621_visible", VISIBLE, today, -25.0),
        _txn("t1621_hidden_then", HIDDEN, today - timedelta(days=20), -100.0),
        _txn("t1621_hidden_now", HIDDEN, today, -60.0),
    ])
    await db.commit()
    return today


async def _panel_total(client: AsyncClient) -> float:
    """The accounts panel's total: what `GET /accounts` lists, added up."""
    return sum(row["balance"] for row in (await client.get("/api/v1/accounts")).json())


async def test_the_panel_and_net_worth_state_one_total(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The panel said 1,000; net worth said 6,000, or nothing, over a card nobody could see."""
    await _ledger(db_session)
    summary = (await client.get("/api/v1/dashboard/summary")).json()
    value, trace = await compute_net_worth_traced(db_session)

    assert await _panel_total(client) == pytest.approx(IN_VIEW)
    assert value == pytest.approx(IN_VIEW)
    assert [step.count for step in trace.steps if step.op == "sum_accounts"] == [1]
    assert summary["net_worth"] == pytest.approx(IN_VIEW)
    assert summary["accounts_balance_total"] == pytest.approx(IN_VIEW)


async def test_the_statement_and_the_currency_card_hold_what_the_panel_holds(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The balance statement adds up to net worth line by line, and the currency card sums the same
    accounts; both read `is_active` alone before #1621."""
    await _ledger(db_session)
    sheet = await report_planner._net_worth_breakdown_in_base(db_session)
    (row,) = (await client.get("/api/v1/dashboard/currency-exposure")).json()

    assert sheet["net_worth"] == _eur(IN_VIEW)
    assert sheet["total_assets"] - sheet["total_liabilities"] == _eur(IN_VIEW)
    assert row["currency"] == "EUR"
    assert row["balance_eur"] == pytest.approx(IN_VIEW)


async def test_the_buffer_and_ready_to_assign_leave_it_out(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The Safe-to-spend card printed a buffer holding the hidden 5,000 above a low point without
    it; Ready to assign took a hidden broker off a total it was no longer in."""
    today = await _ledger(db_session)
    card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    now = await budget_rollover.budget_money_as_of(db_session, on=today)
    yesterday = await budget_rollover.budget_money_as_of(
        db_session, on=today - timedelta(days=1)
    )

    assert card["buffer"] == pytest.approx(IN_VIEW)
    assert float(now.total.amount) == pytest.approx(IN_VIEW)
    assert now.accounts == 1
    # Rolled back over what was booked after yesterday on the accounts that count: the visible 25,
    # not the hidden 60.
    assert float(yesterday.total.amount) == pytest.approx(IN_VIEW + 25.0)


async def test_its_payments_reach_no_cashflow_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The month's expenses held the hidden account's payments; the cashflow scope and the report's
    restatement of it listed the account."""
    await _ledger(db_session)
    summary = (await client.get("/api/v1/dashboard/summary")).json()
    scoped = await build_scope(db_session, SCOPE_CASHFLOW)

    assert summary["total_expenses_month"] == pytest.approx(25.0)
    assert await _eb_account_ids(db_session) == [VISIBLE]
    assert scoped.scope.account_ids == (VISIBLE,)


async def test_the_board_says_nothing_about_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """No low-balance alert for the hidden account under its floor, no "this card holds net worth
    back" for a card that no longer does, no goal drawn for a hidden savings account."""
    await _ledger(db_session)
    low = await alerts._low_balance_alerts(db_session, 0.0)
    unsigned = await alerts._card_sign_unestablished_alerts(db_session)
    goals = (await client.get("/api/v1/dashboard/savings-goals")).json()

    assert HIDDEN not in {alert.account_id for alert in low}
    assert CARD not in {alert.account_id for alert in unsigned}
    assert goals == []


async def test_its_history_leaves_it_out_too(db_session: AsyncSession) -> None:
    """A past day walks back from the accounts the live figure counts, and a hidden account enters
    the series as an inactive one does: not on its first booking, twenty days back."""
    today = await _ledger(db_session)
    holdings = await net_worth_history.load_holdings(db_session)
    entered = {day for day, _leg in await net_worth_history.entries(db_session)}

    assert [h.balance for h in holdings if h.leg == LEG_ACCOUNT] == [round(IN_VIEW * 100)]
    assert today - timedelta(days=20) not in entered


async def test_restoring_it_brings_it_back_into_every_total(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The control: the 5,000 restored counts on the panel and in net worth alike, so the tests
    above measure the flag."""
    await _ledger(db_session)
    response = await client.patch(f"/api/v1/accounts/{HIDDEN}", json={"hidden_by_user": False})
    assert response.status_code == 200, response.text

    value, _trace = await compute_net_worth_traced(db_session)
    assert await _panel_total(client) == pytest.approx(IN_VIEW + 5000.0)
    assert value == pytest.approx(IN_VIEW + 5000.0)
