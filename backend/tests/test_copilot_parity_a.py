"""The copilot answers with what Balance already computes (#1453, part A).

The owner's rule of 24 September 2026: the copilot uses exactly what the rest of the app has — the
same services, definitions and endpoints — and never a version of its own. Each test below seeds the
one ledger and puts the same question to the copilot and to the card, board, report or endpoint the
issue names, and each was written to fail on the code before the change:

    row 2  a normal month's income  the forecast card's `baseline_income`
    row 3  bills still to come      `projected_bill`, as the Safe-to-spend card prices them
    row 4  "how am I doing"         the board's financial-health score
    row 5  spending per category    the category card, and a named category's Spent on the board
    row 6  merchants                the report's top-merchants block, named as the dashboard does
    row 7  income per payer         the income-sources card
    row 8  one counterparty         the counterparty page's rows

The ledger carries what those differences hid in: a split, a subcategory, a refund, a one-off credit
filed as income, an internal transfer under a counterparty's name, a hand-kept account, an account
the reader hid, a linked mortgage, a direct debit whose price rose within the year and which the
reader moved to the Subscriptions tab, a net-worth snapshot, a second currency with a rate (half
a unit of the base: the dollar on a euro base, the euro on a dollar base) and one without (GBP).
Every test runs on both bases (#1849), the ledger in the base, so its figures are the same numbers
on either. `test_copilot_parity_ledger.py` measures the other rows of the issue's table on this same
ledger.
"""
from __future__ import annotations

import calendar
from collections.abc import Iterator
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import partial

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import dashboard, dashboard_trends
from app.api.v1.endpoints.counterparties import counterparty_overview
from app.core.currency_sign import sign_of
from app.core.money import Money
from app.core.timezone import local_tz, now_utc, today_local
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.recurring_tab_override import RecurringTabOverride
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import (
    assistant,
    assistant_agent,
    copilot_digest,
    exact_figures,
    recurring_expenses,
    report_planner,
)
from app.services.recurring_expenses import RecurringExpenseGroup
from tests.conftest import BaseCurrency


def _number(figure):
    """A figure (`Money`, a plain number, or None where withheld) as a number (#1849)."""
    return float(figure.amount) if isinstance(figure, Money) else figure


def _whole(figure) -> str:
    """A figure in whole units as the copilot writes one: rounded half away from zero, once
    (ADR-0045). A float format rounds half to even, and on 1 March the burn is 44.50 (#2157)."""
    amount = figure.amount if isinstance(figure, Money) else Decimal(str(figure))
    return f"{amount.quantize(Decimal(1), rounding=ROUND_HALF_UP):,}"


pytestmark = pytest.mark.asyncio

PAY = "acc_pay_1453"
HAND = "acc_hand_1453"
SAVE = "acc_save_1453"
HIDDEN = "acc_hidden_1453"
LOAN = "acc_loan_1453"
WATER = "NL91WATR0000014536"
BRANCH = ("cat_groceries", "cat_market_1453")


def _month(back: int) -> date:
    """The first day of the month ``back`` months before this one."""
    first = today_local().replace(day=1)
    for _ in range(back):
        first = (first - timedelta(days=1)).replace(day=1)
    return first


def _last_month() -> tuple[date, date]:
    return _month(1), _month(0) - timedelta(days=1)


def _query(intent: str, first: date, last: date, entity: str | None = None) -> AssistantQuery:
    return AssistantQuery(
        intent=intent, entity=entity, date_from=first, date_to=last, period_label="custom"
    )


def the_other_at_half(base: str) -> tuple[str, ExchangeRate]:
    """The second currency, at half a unit of the base: the dollar on a euro base (its rate, euros
    per dollar), the euro on a dollar base (the dollar's quote, dollars per euro)."""
    if base == "EUR":
        return "USD", ExchangeRate(currency="USD", rate=0.5, source="test")
    return "EUR", ExchangeRate(currency="USD", rate=2.0, quote="0.5", source="ecb")


def _txn(
    tid: str,
    account: str,
    day: date,
    amount: float,
    *,
    currency: str,
    category: str | None = None,
    name: str | None = None,
    description: str | None = None,
    splits: list[dict] | None = None,
    internal: bool = False,
) -> Transaction:
    return Transaction(
        id=tid, account_id=account, booking_date=day, value_date=day, amount=amount,
        currency=currency, category_id=category, counterparty_name=name, description=description,
        splits=splits, is_internal_transfer=internal,
    )


async def _ledger(db: AsyncSession, base: str = "EUR") -> None:
    """The one ledger every row is measured on, in ``base``; its dates follow today, so it never ages."""
    other, rate = the_other_at_half(base)
    txn = partial(_txn, currency=base)
    # Created now by the clock the tests read, not by SQLite's own: an account is counted from the
    # day it was created, and under `--travel-to` the database's `func.now()` stays on the real day
    # (#1745), which put the savings account and the mortgage on the base day of row 13.
    now = now_utc()
    db.add_all([
        Account(id=PAY, iban="NL91PAYA0000014531", name="Payment 1453", balance=2500.0,
                currency=base, is_active=True, is_manual=False, is_own_account=True,
                created_at=now),
        Account(id=HAND, iban="NL91HAND0000014532", name="Hand-kept 1453", balance=0.0,
                currency=base, is_active=True, is_manual=True, is_own_account=True,
                created_at=now),
        Account(id=SAVE, iban="NL91SAVE0000014533", name="Savings 1453", balance=1000.0,
                currency=base, is_active=True, is_manual=True, manual_account_kind="savings",
                is_own_account=True, savings_goal=5000.0, created_at=now),
        # An account the reader hid: not listed, and in no figure (#1621) — not net worth, the
        # buffer, a cashflow figure, an envelope, a subscription or the merchants.
        Account(id=HIDDEN, iban="NL91HIDE0000014534", name="Hidden 1453", balance=300.0,
                currency=base, is_active=True, is_manual=False, is_own_account=True,
                hidden_by_user=True, created_at=now),
        # A linked mortgage: money owed, never money held (#1333).
        Account(id=LOAN, iban="NL91LOAN0000014535", name="Mortgage 1453", balance=-150000.0,
                currency=base, is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="debt", balance_source="provider", created_at=now),
        rate,
        Category(id="cat_market_1453", name="Markt 1453", parent_id="cat_groceries",
                 monthly_budget=0.0),
    ])
    await db.flush()
    lm = _month(1)
    db.add_all([
        # A salary for six complete months; beside it a one-off payout and an allowance without a
        # counterparty name, both filed as income, and a refund filed under groceries.
        *(
            txn(f"sal_{n}", PAY, _month(n).replace(day=25), 3000.0, category="cat_salary",
                name="Werkgever BV")
            for n in range(1, 7)
        ),
        txn("oneoff", PAY, _month(3).replace(day=5), 2000.0, category="cat_income_other",
            name="Belastingdienst"),
        txn("allowance", PAY, lm.replace(day=15), 150.0, category="cat_income_other",
            description="Toeslag 1453"),
        txn("ah_refund", PAY, lm.replace(day=12), 20.0, category="cat_groceries",
            name="Albert Heijn 1453"),
        # Groceries last month: on the category, on its subcategory, and a split part filed under
        # dining.
        txn("ah_1", PAY, lm.replace(day=10), -100.0, category="cat_groceries",
            name="Albert Heijn 1453"),
        txn("market", PAY, lm.replace(day=10), -60.0, category="cat_market_1453", name="Markt Oost"),
        txn("ah_split", PAY, lm.replace(day=11), -90.0, category="cat_dining",
            name="Albert Heijn 1453",
            splits=[{"category_id": "cat_groceries", "amount": -30.0},
                    {"category_id": "cat_dining", "amount": -60.0}]),
        # A payment from the hand-kept account.
        txn("bakery", HAND, lm.replace(day=14), -70.0, category="cat_dining", name="Bakker Zuid"),
        # One counterparty paid from two accounts and in two currencies, and money moved to an own
        # account under its name: the latest row, and not a payment.
        txn("gym_1", HAND, _month(2).replace(day=10), -30.0, name="Gym Oost"),
        txn("gym_2", PAY, lm.replace(day=10), -30.0, name="Gym Oost"),
        txn("gym_3", PAY, lm.replace(day=20), -20.0, currency=other, name="Gym Oost"),
        txn("gym_own", PAY, _month(0), -200.0, name="Gym Oost", internal=True),
        txn("barber", PAY, _month(2).replace(day=15), -40.0, currency=other, name="Kapper Zwart"),
        # A currency without a rate, on the hand-kept account, so no cashflow figure is withheld by it.
        txn("travel", HAND, _month(3).replace(day=5), -100.0, currency="GBP", category="cat_travel",
            name="Reisbureau West"),
        # This month: groceries, so the board has a budget to score.
        txn("ah_now", PAY, _month(0), -25.0, category="cat_groceries", name="Albert Heijn 1453"),
        # And a payment from the account the reader hid.
        txn("butcher", HIDDEN, _month(0), -45.0, category="cat_dining", name="Slager Noord"),
        # A direct debit every thirty days, fourteen times, 30.00 a year ago and 34.00 for the last
        # three: the subscriptions card's year-over-year pair, on a charge the reader moved to the
        # Subscriptions tab.
        *(
            Transaction(
                id=f"water_{n}", account_id=PAY, booking_date=today_local() - timedelta(days=30 * n),
                value_date=today_local() - timedelta(days=30 * n), amount=-34.0 if n < 3 else -30.0,
                currency=base, counterparty_name="Waterbedrijf 1453", counterparty_iban=WATER,
                sepa_mandate_ref="MND-WATER-1453", is_internal_transfer=False,
            )
            for n in range(14)
        ),
        # The first net-worth snapshot, twenty days ago.
        NetWorthSnapshot(snapshot_date=today_local() - timedelta(days=20), total_balance=1000.0),
    ])
    await db.merge(RecurringTabOverride(key_kind="iban", key_value=WATER, tab="subscriptions"))
    await db.commit()


# ── row 2: a normal month's income ───────────────────────────────────────────────────────────────


async def test_row2_a_normal_months_income_is_the_forecast_cards(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """The forecast card counts the income categories that recur, over the months the ledger saw
    whole; the copilot counted every credit — the refund, the allowance, the one-off payout — so its
    "typical month" was not the month the card projects from (3042.50 against 3000 here)."""
    await _ledger(db_session, base_currency)
    card = await dashboard.get_forecast(db=db_session)
    assert _number(card.baseline_income) == pytest.approx(3000.0)
    assert _number(await assistant._income_baseline(db_session)) == pytest.approx(_number(card.baseline_income))

    today = today_local()
    # A normal month's spending is the Safe-to-spend card's monthly burn, in every answer below.
    burn_figure = (await dashboard.get_safe_to_spend(db=db_session)).monthly_burn
    burn = _number(burn_figure)
    assert burn is not None

    rate = await assistant.execute_query(db_session, _query("savings_rate", _month(2), today), source="test")
    expected = (_number(card.baseline_income) - burn) / _number(card.baseline_income) * 100
    assert _number(rate.value) == pytest.approx(expected, abs=0.05)

    what_if = exact_figures.json_numbers(await assistant_agent._affordability(db_session, amount=Decimal(100), recurring=True, today=today))
    assert what_if["monthly_net_now"] == pytest.approx(_number(card.baseline_income) - burn, abs=0.01)

    brief = await assistant_agent._recent_brief(db_session, today, share_transactions=False)
    sign = sign_of(base_currency)
    assert (
        f"typical month (recent baseline): income {sign}{_whole(card.baseline_income)}, "
        f"spending {sign}{_whole(burn_figure)}"
    ) in brief


# ── row 3: bills still to come ───────────────────────────────────────────────────────────────────


def _bill(
    label: str, *, average: float | None, last: float | None, due: date, currency: str | None = None,
    base: str = "EUR",
) -> RecurringExpenseGroup:
    from tests.recurring_stub import figures

    return RecurringExpenseGroup(
        key_kind="name", key_value=label.lower(), label=label, counterparty_iban=None,
        category_id=None, category_name=None, cadence="monthly", occurrences=6,
        first_date=due - timedelta(days=180), last_date=due - timedelta(days=30),
        next_expected_date=due, is_active=True, amount_trend=None, confidence=0.9,
        is_subscription=False, is_fixed_cost=True, unconvertible_currency=currency,
        figures=figures(average, last, base=base),
    )


@pytest.fixture
def mid_month() -> Iterator[None]:
    """A day with days left in its month, pinned: on a month's last day no bill could fall due (#2112)."""
    with time_machine.travel(datetime.combine(date(2026, 6, 15), time(12, 0), tzinfo=local_tz()), tick=True):
        yield


def _bills_due(monkeypatch: pytest.MonkeyPatch, *, with_unconvertible: bool) -> None:
    """Two bills due before the month ends, one of which went up; optionally one nobody can convert."""
    today = today_local()
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    assert today < month_end, "the clock is pinned mid-month by the mid_month fixture"
    soon, later = today + timedelta(days=1), min(today + timedelta(days=3), month_end)

    async def detected(session: AsyncSession, *_args: object, **_kwargs: object) -> list[RecurringExpenseGroup]:
        # In the installation's base, as the detector hands its figures on.
        from app.services import exact_figures

        base = (await exact_figures.conversion(session)).base
        bills = [
            # Rose from 100 to 130: the card prices it at the last amount, the copilot took the average.
            _bill("Energie Noord", average=100.0, last=130.0, due=soon, base=base),
            _bill("Water Zuid", average=40.0, last=40.0, due=later, base=base),
        ]
        if with_unconvertible:
            bills.append(_bill("Streaming UK", average=None, last=None, due=later, currency="GBP"))
        return bills

    monkeypatch.setattr(recurring_expenses, "detect_recurring_expenses", detected)


async def test_row3_bills_to_come_are_priced_as_the_card_prices_them(
    mid_month: None, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency
) -> None:
    """The Safe-to-spend card prices a bill that went up at its last amount; the copilot's
    safe-to-spend answer, its affordability tool and the digest took the average (140, not 170)."""
    await _ledger(db_session, base_currency)
    _bills_due(monkeypatch, with_unconvertible=False)
    today = today_local()
    card = await dashboard.get_safe_to_spend(db=db_session)
    assert _number(card.upcoming_bills) == pytest.approx(170.0)

    answer = await assistant.execute_query(db_session, _query("safe_to_spend", _month(0), today), source="test")
    assert {row.key: _number(row.amount) for row in answer.rows}["upcoming_bills"] == pytest.approx(_number(card.upcoming_bills))
    assert _number(answer.value) == pytest.approx(_number(card.safe_to_spend), abs=0.01)

    bills = await assistant.execute_query(db_session, _query("upcoming_bills", _month(0), today), source="test")
    assert _number(bills.value) == pytest.approx(_number(card.upcoming_bills))

    what_if = exact_figures.json_numbers(await assistant_agent._affordability(db_session, amount=Decimal(50), recurring=False, today=today))
    assert what_if["upcoming_bills"] == pytest.approx(_number(card.upcoming_bills))
    assert what_if["safe_to_spend_now"] == pytest.approx(_number(card.safe_to_spend), abs=0.01)

    digest = await copilot_digest.build_digest(db_session, period="week")
    assert digest.facts["upcoming_bills_total"] == pytest.approx(_number(card.upcoming_bills))


async def test_row3_a_bill_without_a_rate_is_withheld_not_raised(
    mid_month: None, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency
) -> None:
    """The affordability tool raised on a bill it could not convert (#1349's class). Now every
    surface withholds the total, as the card does, and the tool gives no verdict on it."""
    await _ledger(db_session, base_currency)
    _bills_due(monkeypatch, with_unconvertible=True)
    today = today_local()
    card = await dashboard.get_safe_to_spend(db=db_session)
    assert _number(card.upcoming_bills) is None and _number(card.safe_to_spend) is None

    answer = await assistant.execute_query(db_session, _query("safe_to_spend", _month(0), today), source="test")
    assert answer.value is None
    assert "GBP" in answer.unconvertible_currencies

    what_if = exact_figures.json_numbers(await assistant_agent._affordability(db_session, amount=Decimal(50), recurring=False, today=today))
    assert what_if["upcoming_bills"] is None
    assert what_if["affordable"] is None

    digest = await copilot_digest.build_digest(db_session, period="week")
    assert digest.facts["upcoming_bills_total"] is None


# ── row 4: "how am I doing" ──────────────────────────────────────────────────────────────────────


async def test_row4_how_am_i_doing_is_the_boards_score(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """The board scores four parts of 25 and grades the total; the copilot composed its own verdict
    from net worth, a cashflow, a savings rate and a runway, and headlined it with the net worth."""
    await _ledger(db_session, base_currency)
    board = await dashboard.get_financial_health(db=db_session)
    # A goal, a budget spent on this month and a net worth: three measurable parts, so a score.
    assert board.total is not None
    answer = await assistant.execute_query(
        db_session, _query("financial_health", _month(0), today_local()), source="test"
    )
    assert answer.value == float(board.total)
    assert answer.entity == board.grade
    assert [(row.key, row.amount) for row in answer.rows] == [
        ("health_score", float(board.total)),
        *((f"health_{part.key}", part.score if part.available else None) for part in board.components),
    ]


# ── row 5: spending per category ─────────────────────────────────────────────────────────────────


async def test_row5_spending_per_category_is_the_cards_and_a_named_one_the_boards(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The category card counts a split part in its own category; the copilot grouped on the
    category (or its name) and charged a split to its parent in full. What a NAMED category cost is
    the Spent the envelope board draws on its row for that month (#1579): 100 on Boodschappen, 60 on
    Markt under it and 30 of a split, less the 20 refund, is 170. The copilot said 190, the gross
    outflows on the linked accounts folded over the branch, and this test held it to that sum of
    card slices, which no screen draws. A share is taken of the Expenses KPI, so its numerator stays
    in that scope: the card's figures for the branch."""
    await _ledger(db_session, base_currency)
    first, last = _last_month()
    response = await client.get(
        "/api/v1/budgets/envelopes", params={"month_key": first.strftime("%Y-%m")}
    )
    assert response.status_code == 200, response.text
    row = next(item for item in response.json()["items"] if item["category_id"] == "cat_groceries")
    assert row["spent_amount"] == pytest.approx(170.0)

    spent = await assistant.execute_query(
        db_session, _query("spend_by_category", first, last, "Boodschappen"), source="test"
    )
    assert _number(spent.value) == pytest.approx(row["spent_amount"])

    chart = dict(await assistant.build_monthly_series(
        db_session, intent="spend_by_category", entity="Boodschappen", date_from=first, date_to=last,
        filters=await assistant._cashflow_filters(db_session), conversion=await exact_figures.conversion(db_session),
    ))
    assert _number(chart[first.strftime("%Y-%m")]) == pytest.approx(_number(spent.value))

    card = await dashboard.get_categories(from_date=first, to_date=last, db=db_session)
    branch = sum(_number(item.total) for item in card.items if item.category_id in BRANCH)
    assert branch == pytest.approx(190.0)
    share = await assistant.execute_query(
        db_session, _query("category_share", first, last, "Boodschappen"), source="test"
    )
    assert _number(share.value) == pytest.approx(round(branch / _number(card.total_spend) * 100, 1))

    ranked = [
        (item.category_name, _number(item.total)) for item in card.items if _number(item.total) > 0
    ][:5]
    top = await assistant.execute_query(db_session, _query("top_categories", first, last), source="test")
    assert [(row.label, _number(row.amount)) for row in top.rows] == ranked

    summary = await assistant.execute_query(db_session, _query("month_summary", first, last), source="test")
    assert (summary.rows[-1].label, _number(summary.rows[-1].amount)) == ranked[0]


# ── row 6: merchants ─────────────────────────────────────────────────────────────────────────────


async def test_row6_merchants_are_the_reports_rows(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """The report's top merchants count a payment from a hand-kept account; the copilot read the
    payment accounts only, and named merchants with cleanings of its own."""
    await _ledger(db_session, base_currency)
    first, last = _last_month()
    report = await report_planner._dataset_for_widget(
        db=db_session, datasource_key="top_merchants", from_date=first, to_date=last,
        dimensions=["merchant"], metrics=["amount", "transaction_count"], merged_filters={},
    )
    names, _ = await dashboard._resolve_merchant_display_maps(
        db_session, {str(row["merchant"]) for row in report}
    )
    expected = [(names[str(row["merchant"])], row["amount"]) for row in report][:5]
    assert ("Bakker Zuid", 70.0) in expected

    answer = await assistant.execute_query(db_session, _query("top_merchants", first, last), source="test")
    assert [(row.label, _number(row.amount)) for row in answer.rows] == expected

    # The chip that proposes the question names the shop its answer names.
    today = today_local()
    chips = await assistant.dynamic_suggestions(db_session, today)
    chip = next(c for c in chips if c.intent == "top_merchants")
    this_month = await assistant.execute_query(
        db_session, _query("top_merchants", _month(0), today), source="test"
    )
    assert chip.params is not None and chip.params["name"] == this_month.rows[0].label


# ── row 7: income per payer ──────────────────────────────────────────────────────────────────────


async def test_row7_income_per_payer_is_the_cards(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """The income-sources card names a credit without a counterparty by its description; the copilot
    dropped it."""
    await _ledger(db_session, base_currency)
    first, last = _last_month()
    card = await dashboard_trends.income_sources_in_base(
        from_date=first, to_date=last, limit=1000, db=db_session
    )
    assert "Toeslag 1453" in [source.name for source in card]

    answer = await assistant.execute_query(db_session, _query("income_sources", first, last), source="test")
    assert [row.label for row in answer.rows] == [source.name for source in card][:5]
    assert [row.amount for row in answer.rows] == [source.total for source in card][:5]


# ── row 8: one counterparty ──────────────────────────────────────────────────────────────────────


async def test_row8_one_counterparty_is_its_pages_rows(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """The counterparty page counts every account and leaves out a transfer to an own account under
    the same name; four copilot answers filtered duplicates only, one read the payment accounts only,
    and the fallback in `recurring_cost` named the last payment in its own currency."""
    await _ledger(db_session, base_currency)
    today = today_local()
    since = date(2000, 1, 1)
    page = await counterparty_overview(name="Gym Oost", months=12, db=db_session)
    assert page.paid_total is not None
    assert float(page.paid_total.amount) == pytest.approx(70.0)  # 30 + 30 + 20 of the other at half
    assert page.transaction_count == 3

    spent = await assistant.execute_query(
        db_session, _query("spend_at_merchant", since, today, "Gym Oost"), source="test"
    )
    assert _number(spent.value) == pytest.approx(float(page.paid_total.amount))

    often = await assistant.execute_query(
        db_session, _query("payment_frequency", since, today, "Gym Oost"), source="test"
    )
    assert often.value == page.transaction_count

    latest = await assistant.execute_query(
        db_session, _query("last_payment", since, today, "Gym Oost"), source="test"
    )
    assert latest.date_from == page.last_date
    assert _number(latest.value) == pytest.approx(10.0)  # 20 of the other currency at half

    earliest = await assistant.execute_query(
        db_session, _query("first_payment", since, today, "Gym Oost"), source="test"
    )
    assert earliest.date_from == page.first_date

    barber = await counterparty_overview(name="Kapper Zwart", months=12, db=db_session)
    cost = await assistant.execute_query(
        db_session, _query("recurring_cost", since, today, "Kapper Zwart"), source="test"
    )
    assert barber.paid_total is not None
    assert _number(cost.value) == pytest.approx(float(barber.paid_total.amount))  # 40 of the other at half, not 40
