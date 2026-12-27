"""The copilot's budget answers and its comparison with last month are what the board and the KPI
band draw for the same month (#1579).

The clock stands at noon on 10 September 2026. On the board, Groceries (Boodschappen) is budgeted
500 in September and carries 300 in from August, with 450 spent; Dining (Eten & Drinken) has no
budget in September and lives on the 200 August carried in, with 50 spent. A row's meter runs to
what the envelope had, carried in plus assigned, and the dashboard's budget card totals the same
ceilings, so Groceries stands at 56 % where the copilot said 90 %, and Dining, which the copilot
left out, is a row with money left. The KPI band sets the month to date against the same days of
the month before, and leaves the comparison out when the ledger does not reach that window. Each
test asks the copilot first and the screen's endpoint second, and each was red on the code before
the change.
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantAnswer, AssistantQuery
from app.services import assistant

pytestmark = pytest.mark.asyncio

NOW = "2026-09-10 12:00:00"
ACCOUNT = "acc_1579"
MONTH_TO_DATE = (date(2026, 9, 1), date(2026, 9, 10))



def _number(figure):
    """A figure (`Money`, a plain number, or None where withheld) as a number (#1849)."""
    return float(figure.amount) if isinstance(figure, Money) else figure

def _txn(txn_id: str, day: date, amount: float, category_id: str | None = None) -> Transaction:
    return Transaction(
        id=txn_id, account_id=ACCOUNT, booking_date=day, value_date=day, amount=amount,
        currency="EUR", category_id=category_id, counterparty_name="Shop 1579",
        is_internal_transfer=False,
    )


def _envelope(envelope_id: str, category_id: str, budgeted: float) -> BudgetEnvelope:
    """An August envelope with ``budgeted`` assigned and nothing spent: what it carries out."""
    return BudgetEnvelope(
        id=envelope_id, month_key="2026-08", category_id=category_id, opening_balance=0.0,
        budgeted_amount=budgeted, spent_amount=0.0, rollover_in=0.0, rollover_out=0.0,
        closing_balance=budgeted, status="open",
    )


async def _ledger(db: AsyncSession, *rows: Transaction) -> None:
    """One linked payment account, and ``rows`` on it."""
    db.add(Account(id=ACCOUNT, iban="NL91ABNA0000015791", name="Payment 1579", balance=2000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all(rows)
    await db.commit()


async def _two_envelopes(db: AsyncSession) -> None:
    """The board of the module docstring and nothing else on it: the seed's other budgets are zeroed
    rather than deleted, because other rows refer to those categories."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    groceries = await db.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 500.0
    db.add_all([
        _envelope("env_1579_groceries", "cat_groceries", 300.0),
        _envelope("env_1579_dining", "cat_dining", 200.0),
    ])
    await _ledger(
        db,
        _txn("t1579_groceries", date(2026, 9, 5), -450.0, "cat_groceries"),
        _txn("t1579_dining", date(2026, 9, 5), -50.0, "cat_dining"),
    )


async def _ask(
    db: AsyncSession, intent: str, first: date, last: date, *, label: str = "this_month",
    entity: str | None = None,
) -> AssistantAnswer:
    query = AssistantQuery(
        intent=intent, entity=entity, period_label=label, date_from=first, date_to=last
    )
    return await assistant.execute_query(db, query, source="test")


async def _board(client: AsyncClient) -> dict:
    """September's envelope board, as the Budgets screen and the dashboard's budget card read it."""
    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-09"})
    assert response.status_code == 200, response.text
    return response.json()


async def _expenses(client: AsyncClient, first: str, last: str) -> float:
    """The Expenses figure the KPI band reads for one window: the dashboard summary's."""
    response = await client.get(
        "/api/v1/dashboard/summary", params={"from_date": first, "to_date": last}
    )
    assert response.status_code == 200, response.text
    return float(response.json()["total_expenses_month"])


# ── the budget ──────────────────────────────────────────────────────────────────────────────────


@time_machine.travel(NOW, tick=False)
async def test_budget_status_divides_by_what_the_envelope_had(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A row's meter runs to carried in plus assigned, and the card totals those ceilings under what
    was spent: 450 of 800 for Groceries, 500 of 1,000 on the board. The copilot divided by the
    assignment alone and over the rows that had one: 90 %, with Groceries its only row."""
    await _two_envelopes(db_session)
    answer = await _ask(db_session, "budget_status", *MONTH_TO_DATE)
    board = await _board(client)

    ceilings = {
        item["category_id"]: item["opening_balance"] + item["budgeted_amount"]
        for item in board["items"]
    }
    meters = {
        item["category_name"]: round(item["spent_amount"] / ceilings[item["category_id"]] * 100)
        for item in board["items"]
    }
    assert meters == {"Boodschappen": 56, "Eten & Drinken": 25}
    assert {row.label: row.amount for row in answer.rows} == meters
    assert _number(answer.value) == pytest.approx(round(board["total_spent"] / sum(ceilings.values()) * 100))
    assert _number(answer.value) == pytest.approx(50.0)


@time_machine.travel(NOW, tick=False)
async def test_remaining_budget_counts_an_envelope_living_on_its_carry_over(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """What is left is the board's available on every row it draws: 350 in Groceries and 150 in
    Dining, which has no budget this month and spends what August carried in. The copilot counted
    the rows with an assignment only, 350 in all, and did not know Dining by name."""
    await _two_envelopes(db_session)
    total = await _ask(db_session, "remaining_budget", *MONTH_TO_DATE)
    dining = await _ask(db_session, "remaining_budget", *MONTH_TO_DATE, entity="Eten & Drinken")
    board = await _board(client)
    available = {item["category_id"]: item["available_amount"] for item in board["items"]}

    assert board["total_available"] == pytest.approx(500.0)
    assert _number(total.value) == pytest.approx(board["total_available"])
    assert available["cat_dining"] == pytest.approx(150.0)
    assert dining.understood
    assert _number(dining.value) == pytest.approx(available["cat_dining"])


@time_machine.travel(NOW, tick=False)
async def test_save_tips_name_an_envelope_living_on_its_carry_over_that_went_red(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Dining has no budget this month and 200 carried in; another 200 spent puts it 50 in the red
    on the board. The tips named an envelope in the red only when it had been assigned something
    this month, so they said nothing about it."""
    await _two_envelopes(db_session)
    db_session.add(_txn("t1579_dining_more", date(2026, 9, 6), -200.0, "cat_dining"))
    await db_session.commit()
    tips = await _ask(db_session, "save_tips", *MONTH_TO_DATE)
    board = await _board(client)
    available = {item["category_id"]: item["available_amount"] for item in board["items"]}

    assert available["cat_dining"] == pytest.approx(-50.0)
    assert [_number(row.amount) for row in tips.rows if row.label == "Eten & Drinken"] == [
        pytest.approx(-available["cat_dining"])
    ]


# ── the comparison with last month ──────────────────────────────────────────────────────────────


@time_machine.travel(NOW, tick=False)
async def test_this_month_against_last_month_is_the_kpi_bands_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """On 10 September the band sets 1-10 September against 1-10 August (#1080): 900 against 1,000,
    so 100 less. The copilot set it against the ten days just before the month, 22-31 August, and
    said 300 more: a third figure beside the band's and Insights' (#1568)."""
    await _ledger(
        db_session,
        # The ledger reaches August's 1st, so the band measures that window.
        _txn("t1579_jul", date(2026, 7, 1), -300.0),
        _txn("t1579_aug_a", date(2026, 8, 5), -1000.0),
        _txn("t1579_aug_b", date(2026, 8, 15), -400.0),
        _txn("t1579_aug_c", date(2026, 8, 25), -600.0),
        _txn("t1579_sep", date(2026, 9, 5), -900.0),
    )
    answer = await _ask(db_session, "compare_spending", *MONTH_TO_DATE)
    current = await _expenses(client, "2026-09-01", "2026-09-10")
    previous = await _expenses(client, "2026-08-01", "2026-08-10")
    rows = {row.key: _number(row.amount) for row in answer.rows}

    assert (current, previous) == (pytest.approx(900.0), pytest.approx(1000.0))
    assert rows == {"current_spend": pytest.approx(current), "previous_spend": pytest.approx(previous)}
    assert _number(answer.value) == pytest.approx(current - previous)


@time_machine.travel("2026-10-10 12:00:00", tick=False)
async def test_a_finished_month_is_set_against_the_whole_month_before(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """September, thirty days, against all of August: 200 against 600. The span of thirty days just
    before September began on 2 August and missed the 500 paid on the 1st."""
    await _ledger(
        db_session,
        _txn("t1579_aug_first", date(2026, 8, 1), -500.0),
        _txn("t1579_aug_late", date(2026, 8, 20), -100.0),
        _txn("t1579_sep_early", date(2026, 9, 3), -200.0),
    )
    answer = await _ask(
        db_session, "compare_spending", date(2026, 9, 1), date(2026, 9, 30), label="last_month"
    )
    current = await _expenses(client, "2026-09-01", "2026-09-30")
    previous = await _expenses(client, "2026-08-01", "2026-08-31")
    rows = {row.key: _number(row.amount) for row in answer.rows}

    assert (current, previous) == (pytest.approx(200.0), pytest.approx(600.0))
    assert rows == {"current_spend": pytest.approx(current), "previous_spend": pytest.approx(previous)}
    assert _number(answer.value) == pytest.approx(current - previous)


@pytest.mark.parametrize(
    ("first", "last", "label", "spent"),
    [
        # The month to date, against 1-10 September.
        (date(2026, 10, 1), date(2026, 10, 10), "this_month", 900.0),
        # A finished month, against all of August.
        (date(2026, 9, 1), date(2026, 9, 30), "last_month", 1200.0),
        # Any other period, against the 33 days just before it: 6 August to 7 September.
        (date(2026, 9, 8), date(2026, 10, 10), "custom", 1100.0),
    ],
)
@time_machine.travel("2026-10-10 12:00:00", tick=False)
async def test_a_window_the_ledger_does_not_reach_is_withheld_as_the_band_withholds_it(
    db_session: AsyncSession, first: date, last: date, label: str, spent: float
) -> None:
    """The ledger begins on 5 September, so it never saw 1-10 September, August or the days from
    6 August whole, and the band leaves its pill out rather than compare with a window nobody
    measured (#1538). The copilot compared with a span of its own and read what that span happened
    to hold as the whole of it. Now the previous side is withheld in every shape, and no currency is
    named beside it, because none is to blame."""
    await _ledger(
        db_session,
        _txn("t1579_sep_a", date(2026, 9, 5), -1000.0),
        _txn("t1579_sep_b", date(2026, 9, 20), -200.0),
        _txn("t1579_oct", date(2026, 10, 5), -900.0),
    )
    answer = await _ask(db_session, "compare_spending", first, last, label=label)
    rows = {row.key: _number(row.amount) for row in answer.rows}

    assert rows == {"current_spend": pytest.approx(spent), "previous_spend": None}
    assert answer.value is None
    assert answer.unconvertible_currencies == []


@time_machine.travel("2026-07-10 12:00:00", tick=False)
async def test_a_hand_kept_row_older_than_the_bank_link_does_not_make_the_window_measured(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The bank's history starts on 17 June and a hand-kept cash tin holds one row of 10 May (#1975).
    The band reads the cashflow's first whole month, July, and leaves its pill out of 1-10 July
    against 1-10 June. The copilot read its floor from the date range, which counts the cash tin,
    took 1-10 June as measured, and set 300 against a previous 0."""
    db_session.add(Account(id="acc_1975_cash", iban="NL00CASH0000019750", name="Cash tin 1975",
                           balance=0.0, currency="EUR", is_active=True, is_manual=True,
                           is_own_account=True))
    await _ledger(
        db_session,
        Transaction(id="t1975_cash", account_id="acc_1975_cash", booking_date=date(2026, 5, 10),
                    value_date=date(2026, 5, 10), amount=-20.0, currency="EUR",
                    is_internal_transfer=False),
        _txn("t1975_jun", date(2026, 6, 17), -100.0),
        _txn("t1975_jul", date(2026, 7, 5), -300.0),
    )
    floor = (await client.get("/api/v1/dashboard/first-whole-month")).json()
    assert floor["cashflow"] == "2026-07-01", "the band's floor, which leaves its pill out"

    answer = await _ask(db_session, "compare_spending", date(2026, 7, 1), date(2026, 7, 10))
    rows = {row.key: _number(row.amount) for row in answer.rows}

    assert rows == {"current_spend": pytest.approx(300.0), "previous_spend": None}
    assert answer.value is None
