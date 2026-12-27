"""A closed account counts up to its closing day; one left out counts in no figure (#1078).

The owner's decision of 4 October 2026, F21 and F41. CLOSING an account keeps it in net worth and
in the months up to its closing day, and in nothing after: its balance leaves the figures of today,
a past day after its closing day does not hold it, and its bookings after that day are in no total
while the transaction list still shows them. LEAVING ONE OUT keeps it in the accounts list and takes
it out of every figure on every day, as a hidden account is taken out (#1621).

One ledger for every figure path, its amounts chosen so each sum says which rows it took: 1,000 on
an open account, 300 on one closed on 10 September, 5,000 on one left out. Bookings in Groceries:
open 10 in August and 25 on 19 September; closed 30 in August, 40 on 5 September (before its
closing day) and 70 on 15 September (after it); left out 100 in August and 60 on 18 September.
So September spends 65 (25 + 40) and August 40 (10 + 30); a sum that took the 70 or the left-out
rows says so in its own number. Today is pinned on 20 September 2026.
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import _eb_account_ids
from app.models.account import Account
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import alerts, budget_rollover, net_worth_history
from app.services.assistant import execute_query
from app.services.net_worth import compute_net_worth_traced
from app.services.report_planner import _dataset_for_widget
from app.services.report_scope import SCOPE_CASHFLOW, SCOPE_SPEND, build_scope

pytestmark = pytest.mark.asyncio

#: 12:00 in Amsterdam on 20 September 2026.
NOW = datetime(2026, 9, 20, 10, 0, tzinfo=UTC)
TODAY = date(2026, 9, 20)
CLOSED_ON = date(2026, 9, 10)

OPEN = "acc_1078_open"
CLOSED = "acc_1078_closed"
LEFT = "acc_1078_left"


def _account(account_id: str, balance: float, kind: str = "checking", **extra: object) -> Account:
    """An own, active, synced EUR account the bank states the balance of, a current one by default."""
    short = account_id.removeprefix("acc_1078_")
    return Account(
        id=account_id,
        iban=f"NL00CLSE{short.upper():0>10}",
        name=f"{short.title()} 1078",
        balance=balance,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
        manual_account_kind=kind,
        balance_source="provider",
        created_at=datetime(2026, 7, 1, 9, 0),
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
        counterparty_name="Bakker 1078",
        category_id="cat_groceries",
        is_internal_transfer=False,
    )


ROWS = {
    "t1078_open_aug": (OPEN, date(2026, 8, 10), -10.0),
    "t1078_open_sep": (OPEN, date(2026, 9, 19), -25.0),
    "t1078_closed_aug": (CLOSED, date(2026, 8, 15), -30.0),
    "t1078_closed_before": (CLOSED, date(2026, 9, 5), -40.0),
    "t1078_closed_after": (CLOSED, date(2026, 9, 15), -70.0),
    "t1078_left_aug": (LEFT, date(2026, 8, 20), -100.0),
    "t1078_left_sep": (LEFT, date(2026, 9, 18), -60.0),
}
#: The rows a figure counts: every one but the closed account's after its closing day and the left
#: out account's.
COUNTED = {"t1078_open_aug", "t1078_open_sep", "t1078_closed_aug", "t1078_closed_before"}


async def _ledger(db: AsyncSession) -> None:
    db.add_all([
        _account(OPEN, 1000.0),
        # Under its own floor of 1,000: an alert would name it, if it still counted.
        _account(CLOSED, 300.0, closed_on=CLOSED_ON, low_balance_threshold=1000.0),
        _account(LEFT, 5000.0, counts_in=False, low_balance_threshold=10000.0),
    ])
    await db.flush()
    db.add_all(_txn(txn_id, *row) for txn_id, row in ROWS.items())
    await db.commit()


def _value(day: net_worth_history.NetWorthDay) -> float | None:
    return None if day.figure is None else float(day.figure.amount)


# ── today's figures: the balance of neither ─────────────────────────────────────────────────────


@time_machine.travel(NOW, tick=False)
async def test_net_worth_and_the_panel_count_only_the_open_account(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    value, _trace = await compute_net_worth_traced(db_session)
    summary = (await client.get("/api/v1/dashboard/summary")).json()
    panel = (await client.get("/api/v1/accounts/summary")).json()

    assert value == pytest.approx(1000.0)
    assert summary["net_worth"] == pytest.approx(1000.0)
    assert summary["accounts_balance_total"] == pytest.approx(1000.0)
    assert panel["total_base"] == pytest.approx(1000.0)


@time_machine.travel(NOW, tick=False)
async def test_safe_to_spend_and_ready_to_assign_count_only_the_open_account(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    now = await budget_rollover.budget_money_as_of(db_session, on=TODAY)

    assert card["buffer"] == pytest.approx(1000.0)
    assert now.total is not None and float(now.total.amount) == pytest.approx(1000.0)
    assert now.accounts == 1


@time_machine.travel(NOW, tick=False)
async def test_the_board_warns_about_neither(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    low = await alerts._low_balance_alerts(db_session, 0.0)
    assert {alert.account_id for alert in low} & {CLOSED, LEFT} == set()


@time_machine.travel(NOW, tick=False)
async def test_no_card_alert_names_a_closed_or_left_out_card(db_session: AsyncSession) -> None:
    """Three synced cards standing positive, a sign the bank never stated, each with a purchase and
    no settlement account: both card alerts name the open one, and neither of the other two."""
    cards = {
        "acc_1078_card_open": {},
        "acc_1078_card_closed": {"closed_on": CLOSED_ON},
        "acc_1078_card_left": {"counts_in": False},
    }
    db_session.add_all(_account(card, 250.0, "card", **extra) for card, extra in cards.items())
    await db_session.flush()
    db_session.add_all(
        _txn(f"t1078_{card}", card, date(2026, 9, 5), -20.0) for card in cards
    )
    await db_session.commit()

    unsigned = await alerts._card_sign_unestablished_alerts(db_session)
    unsettled = await alerts._card_settlement_unknown_alerts(db_session)

    assert [alert.account_id for alert in unsigned] == ["acc_1078_card_open"]
    assert [alert.account_id for alert in unsettled] == ["acc_1078_card_open"]


# ── today's balance on the other readers: the statement, the currency card, goals, the copilot ──


@time_machine.travel(NOW, tick=False)
async def test_the_statement_and_the_currency_card_hold_only_the_open_account(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="balance_statement", from_date=date(2026, 9, 1),
        to_date=TODAY, dimensions=["line"], metrics=["amount"], merged_filters={},
    )
    exposure = (await client.get("/api/v1/dashboard/currency-exposure")).json()

    cash = next(row for row in rows if row["label"] == "Cash & bank")
    net_worth = next(row for row in rows if row["group"] == "result")
    assert cash["amount"] == pytest.approx(1000.0)
    assert net_worth["amount"] == pytest.approx(1000.0)
    assert [(row["currency"], row["balance"]) for row in exposure] == [
        ("EUR", pytest.approx(1000.0))
    ]


@time_machine.travel(NOW, tick=False)
async def test_no_goal_is_drawn_for_a_closed_or_left_out_account(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    for account_id in (OPEN, CLOSED, LEFT):
        account = await db_session.get(Account, account_id)
        assert account is not None
        account.savings_goal = 20000.0
    await db_session.commit()

    goals = (await client.get("/api/v1/dashboard/savings-goals")).json()

    assert [goal["account_id"] for goal in goals] == [OPEN]


@time_machine.travel(NOW, tick=False)
async def test_the_copilot_sums_only_the_open_account_by_name(db_session: AsyncSession) -> None:
    """All three names hold "1078", so the balance asked for by that name is the open 1,000 alone."""
    await _ledger(db_session)
    answer = await execute_query(
        db_session,
        AssistantQuery(intent="account_balance", entity="1078", date_from=TODAY, date_to=TODAY),
        source="test",
    )
    assert (answer.value.amount, answer.value.currency) == (Decimal(1000), "EUR")


# ── a past day: the closed account up to its closing day ────────────────────────────────────────


@time_machine.travel(NOW, tick=False)
async def test_a_past_day_holds_the_closed_account_up_to_its_closing_day(
    db_session: AsyncSession,
) -> None:
    """Computed days, no snapshot stored: on 8 September the open account stood at 1,025 (the 25
    of the 19th not yet booked) and the closed one at 370 (the 70 of the 15th not yet booked); on
    12 September the closed one counts no more. The left-out 5,060 is on neither day."""
    await _ledger(db_session)
    before = await net_worth_history.net_worth_on(db_session, date(2026, 9, 8))
    on_the_day = await net_worth_history.net_worth_on(db_session, CLOSED_ON)
    after = await net_worth_history.net_worth_on(db_session, date(2026, 9, 12))

    assert before.computed and _value(before) == pytest.approx(1395.0)
    assert _value(on_the_day) == pytest.approx(1395.0)
    assert after.computed and _value(after) == pytest.approx(1025.0)
    assert after.unknown_legs == ()


@time_machine.travel(NOW, tick=False)
async def test_the_series_draws_it_up_to_its_closing_day(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    series = await net_worth_history.net_worth_series(
        db_session, from_date=date(2026, 8, 1), to_date=date(2026, 9, 19), today=TODAY
    )
    points = {point.day: _value(point) for point in series}

    # 31 August: open 1,025 and closed 300 + 70 + 40 = 410.
    assert points[date(2026, 8, 31)] == pytest.approx(1435.0)
    assert points[date(2026, 9, 19)] == pytest.approx(1000.0)


@time_machine.travel(NOW, tick=False)
async def test_ready_to_assign_on_a_past_day_follows_the_closing_day(
    db_session: AsyncSession,
) -> None:
    await _ledger(db_session)
    before = await budget_rollover.budget_money_as_of(db_session, on=date(2026, 9, 8))
    after = await budget_rollover.budget_money_as_of(db_session, on=date(2026, 9, 12))

    assert before.total is not None and float(before.total.amount) == pytest.approx(1395.0)
    assert after.total is not None and float(after.total.amount) == pytest.approx(1025.0)


@time_machine.travel(NOW, tick=False)
async def test_a_stored_day_after_the_closing_day_no_longer_holds_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Closed today with a closing day ten days back: the stored days written in between counted it
    (1,025 + 370 on the 12th), so it comes off them; a stored day before the closing day keeps it."""
    db_session.add_all([
        _account(OPEN, 1000.0),
        _account(CLOSED, 300.0),
        NetWorthSnapshot(snapshot_date=date(2026, 9, 8), total_balance=1395.0),
        NetWorthSnapshot(snapshot_date=date(2026, 9, 12), total_balance=1395.0),
    ])
    await db_session.flush()
    db_session.add_all(
        _txn(txn_id, *row) for txn_id, row in ROWS.items() if row[0] in {OPEN, CLOSED}
    )
    await db_session.commit()
    response = await client.patch(
        f"/api/v1/accounts/{CLOSED}", json={"closed_on": CLOSED_ON.isoformat()}
    )
    assert response.status_code == 200, response.text

    kept = await net_worth_history.net_worth_on(db_session, date(2026, 9, 8))
    taken_off = await net_worth_history.net_worth_on(db_session, date(2026, 9, 12))

    assert _value(kept) == pytest.approx(1395.0) and not kept.less_hidden
    assert _value(taken_off) == pytest.approx(1025.0) and taken_off.less_hidden


@time_machine.travel(NOW, tick=False)
async def test_a_stored_day_no_longer_holds_an_account_left_out_since(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all([
        _account(OPEN, 1000.0),
        _account(LEFT, 5000.0),
        NetWorthSnapshot(snapshot_date=date(2026, 9, 8), total_balance=6085.0),
    ])
    await db_session.flush()
    db_session.add_all(_txn(txn_id, *row) for txn_id, row in ROWS.items() if row[0] in {OPEN, LEFT})
    await db_session.commit()
    response = await client.patch(f"/api/v1/accounts/{LEFT}", json={"counts_in": False})
    assert response.status_code == 200, response.text

    day = await net_worth_history.net_worth_on(db_session, date(2026, 9, 8))

    # 6,085 stored, less the 5,060 the left-out account stood at that day.
    assert _value(day) == pytest.approx(1025.0) and day.less_hidden


# ── the bookings: up to the closing day, and none of the left-out account ────────────────────────


@time_machine.travel(NOW, tick=False)
async def test_cashflow_counts_the_closed_accounts_bookings_up_to_its_closing_day(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    summary = (await client.get("/api/v1/dashboard/summary")).json()
    months = (
        await client.get(
            "/api/v1/dashboard/cashflow", params={"from_date": "2026-08-01", "to_date": "2026-09-20"}
        )
    ).json()

    assert summary["total_expenses_month"] == pytest.approx(65.0)
    assert {point["month"]: point["expenses"] for point in months} == {
        "2026-08": pytest.approx(40.0),
        "2026-09": pytest.approx(65.0),
    }
    # The closed account is on the cashflow scope's list, for its days; the left-out one is not.
    assert sorted(await _eb_account_ids(db_session)) == [CLOSED, OPEN]


@time_machine.travel(NOW, tick=False)
async def test_the_report_scopes_take_the_same_rows(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    for name in (SCOPE_CASHFLOW, SCOPE_SPEND):
        scoped = await build_scope(db_session, name)
        rows = await db_session.execute(select(Transaction.id).where(*scoped.conditions))
        assert set(rows.scalars()) == COUNTED, name


@time_machine.travel(NOW, tick=False)
async def test_the_bookings_predicate_takes_the_same_rows(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    rows = await db_session.execute(
        select(Transaction.id).where(Account.booking_counts_in_totals())
    )
    assert set(rows.scalars()) == COUNTED


@time_machine.travel(NOW, tick=False)
async def test_the_envelopes_spend_what_the_cashflow_spends(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    spent = {}
    for month in ("2026-08", "2026-09"):
        response = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
        assert response.status_code == 200, response.text
        row = next(
            item for item in response.json()["items"] if item["category_id"] == "cat_groceries"
        )
        spent[month] = row["spent_amount"]

    assert spent == {"2026-08": pytest.approx(40.0), "2026-09": pytest.approx(65.0)}


@time_machine.travel(NOW, tick=False)
async def test_the_trend_card_and_insights_read_the_same_months(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    trend = (
        await client.get(
            "/api/v1/dashboard/category-trend", params={"category_id": "cat_groceries", "year": 2026}
        )
    ).json()
    page = (await client.get("/api/v1/insights/month", params={"m": "2026-09"})).json()
    groceries = next(row for row in page["categories"] if row["id"] == "cat_groceries")
    insights = dict(zip(page["months"], groceries["values"], strict=True))

    assert {point["month"]: point["total"] for point in trend if point["month"] in (8, 9)} == {
        8: pytest.approx(40.0),
        9: pytest.approx(65.0),
    }
    assert insights["2026-08"] == pytest.approx(40.0)
    assert insights["2026-09"] == pytest.approx(65.0)


@time_machine.travel(NOW, tick=False)
async def test_the_transaction_list_still_shows_every_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Visible, not counted: the ledger keeps the 70 after the closing day and the left-out rows."""
    await _ledger(db_session)
    response = await client.get("/api/v1/transactions", params={"page_size": 50})
    assert response.status_code == 200, response.text
    assert {row["id"] for row in response.json()["items"]} == set(ROWS)


@time_machine.travel(NOW, tick=False)
async def test_the_closed_account_still_marks_where_it_joined_the_line(
    db_session: AsyncSession,
) -> None:
    """It counts on the days up to its closing day, so the chart still says where it joined: its
    first booking on 15 August, beside the open account's on 10 August."""
    await _ledger(db_session)
    entered = {day for day, _leg in await net_worth_history.entries(db_session)}
    assert {date(2026, 8, 10), date(2026, 8, 15)} <= entered
