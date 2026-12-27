"""Phase-1 auditable-numbers: the Income / Expenses / Net-cashflow KPIs carry reconciling traces.

Mirrors ``test_net_worth_trace`` for the cashflow triad. The two enforcement invariants:
  (1) each trace's steps reproduce its result (``trace.reconciles()``); and
  (2) the number the endpoint emits equals the trace it ships with.
Plus: the per-currency ``steps`` (built from an independent breakdown query) reconcile to the
authoritative ``money_agg.sum_amount_in_base`` total (they are not the same code path), and a
missing quote withholds the figure.

The tests of the figures themselves run with EUR and with USD as the installation's base
(`base_currency`, #1849): the euro amounts at 1.25 dollars to the euro.
"""
from collections.abc import Mapping
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import cashflow, money_agg
from app.services.exact_figures import Conversion
from tests.conftest import BaseCurrency

_PERIOD = [
    Transaction.booking_date >= date(2026, 6, 1),
    Transaction.booking_date <= date(2026, 6, 30),
]


async def _cashflow(db: AsyncSession, conversion: Conversion) -> cashflow.CashflowInBase:
    return await cashflow.compute_cashflow_in_base(
        db,
        base_conditions=list(_PERIOD),
        base=conversion.base,
        quotes=conversion.quotes,
        coin_prices=conversion.coin_prices,
    )


def _in(base: str, by_base: Mapping[str, str]) -> Money:
    return Money(Decimal(by_base[base]), base)


async def _seed_account(db_session: AsyncSession, *, account_id: str) -> Account:
    account = Account(
        id=account_id,
        iban=f"NL91TEST{account_id[-10:].upper():0>10}",
        name="Cashflow-trace account",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    db_session.add(account)
    await db_session.flush()
    return account


@pytest.mark.asyncio
async def test_cashflow_traces_reconcile_and_agree_with_money_agg(
    db_session: AsyncSession, base_currency: BaseCurrency
):
    account = await _seed_account(db_session, account_id="acc_cft_reconcile")
    db_session.add_all(
        [
            Transaction(id="cft_in_eur1", account_id=account.id, booking_date=date(2026, 6, 3),
                        amount=300.0, currency="EUR", is_internal_transfer=False),
            Transaction(id="cft_in_eur2", account_id=account.id, booking_date=date(2026, 6, 5),
                        amount=200.0, currency="EUR", is_internal_transfer=False),
            Transaction(id="cft_ex_eur1", account_id=account.id, booking_date=date(2026, 6, 7),
                        amount=-80.0, currency="EUR", is_internal_transfer=False),
            Transaction(id="cft_ex_eur2", account_id=account.id, booking_date=date(2026, 6, 9),
                        amount=-20.0, currency="EUR", is_internal_transfer=False),
        ]
    )
    await db_session.commit()

    result = await _cashflow(db_session, base_currency.conversion)

    # Hand oracle: income 500, expenses 100, cashflow 400 euros; 625, 125 and 500 dollars at 1.25.
    assert result.income == _in(base_currency.code, {"EUR": "500", "USD": "625"})
    assert result.expenses == _in(base_currency.code, {"EUR": "100", "USD": "125"})
    assert result.cashflow == _in(base_currency.code, {"EUR": "400", "USD": "500"})
    assert result.income_trace.currency == base_currency

    # Invariant (1): every trace's steps reproduce its result.
    assert result.income_trace.reconciles()
    assert result.expense_trace.reconciles()
    assert result.cashflow_trace.reconciles()

    # The emitted total equals the authoritative (guarded) money_agg helper — the per-currency
    # steps come from an independent breakdown query yet reconcile to it.
    money_agg_income = await money_agg.sum_amount_in_base(
        db_session, [*_PERIOD, Transaction.amount > 0], *base_currency.conversion
    )
    assert money_agg_income is not None and result.income == money_agg_income
    assert Decimal(repr(result.income_trace.result)) == money_agg_income.amount

    # Net cashflow trace is the two signed operands.
    assert [s.op for s in result.cashflow_trace.steps] == ["income", "expenses"]
    income_step, expense_step = result.cashflow_trace.steps
    assert income_step.result == {"EUR": 500.0, "USD": 625.0}[base_currency.code]
    assert expense_step.result == {"EUR": -100.0, "USD": -125.0}[base_currency.code]

    # Clean EUR-only data trips no degraded-condition flag.
    assert result.income_trace.flags == []
    assert result.cashflow_trace.flags == []


@pytest.mark.asyncio
async def test_income_is_withheld_when_a_transaction_currency_has_no_rate(
    db_session: AsyncSession,
):
    """It used to answer 600 — 500 EUR plus 100 USD valued 1:1 — with a flag beside it. The three
    cashflow figures fall together because they are one arithmetic chain: income, expenses, and
    the difference between them."""
    account = await _seed_account(db_session, account_id="acc_cft_fx")
    db_session.add_all(
        [
            Transaction(id="cft_fx_eur", account_id=account.id, booking_date=date(2026, 6, 4),
                        amount=500.0, currency="EUR", is_internal_transfer=False),
            Transaction(id="cft_fx_usd", account_id=account.id, booking_date=date(2026, 6, 6),
                        amount=100.0, currency="USD", is_internal_transfer=False),
        ]
    )
    await db_session.commit()

    result = await _cashflow(db_session, Conversion("EUR", {"EUR": Decimal(1)}, {}))

    assert result.income is None
    assert result.cashflow is None, "a difference is only as answerable as its operands"
    assert result.income_trace.result is None
    assert result.income_trace.reconciles()
    assert [step.op for step in result.income_trace.steps] == ["fx_rate_missing"]
    assert "USD" in (result.income_trace.steps[0].detail or {}).get("currencies", "")


@pytest.mark.asyncio
async def test_income_still_splits_by_currency_when_every_rate_is_there(
    db_session: AsyncSession,
):
    """The positive control — only what the missing currency touches goes blank."""
    account = await _seed_account(db_session, account_id="acc_cft_ok")
    db_session.add_all(
        [
            Transaction(id="cft_ok_eur", account_id=account.id, booking_date=date(2026, 6, 4),
                        amount=500.0, currency="EUR", is_internal_transfer=False),
            Transaction(id="cft_ok_usd", account_id=account.id, booking_date=date(2026, 6, 6),
                        amount=100.0, currency="USD", is_internal_transfer=False),
        ]
    )
    await db_session.commit()

    result = await _cashflow(db_session, Conversion("EUR", {"EUR": Decimal(1), "USD": Decimal("1.25")}, {}))

    assert result.income == Money(Decimal("580"), "EUR")  # 500 + 100 / 1.25
    assert result.income_trace.reconciles()
    assert {s.op for s in result.income_trace.steps} == {"income_eur", "income_usd"}
    usd_step = next(s for s in result.income_trace.steps if s.op == "income_usd")
    assert usd_step.detail == {"native_currency": "USD", "native_amount": 100.0}


@pytest.mark.asyncio
async def test_summary_endpoint_emits_reconciling_cashflow_traces(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
):
    db_session.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"))
    account = await _seed_account(db_session, account_id="acc_cft_endpoint")
    db_session.add_all(
        [
            Transaction(id="cft_ep_income", account_id=account.id, booking_date=date(2026, 6, 10),
                        amount=250.0, currency="EUR", is_internal_transfer=False),
            Transaction(id="cft_ep_expense", account_id=account.id, booking_date=date(2026, 6, 12),
                        amount=-90.0, currency="EUR", is_internal_transfer=False),
        ]
    )
    await db_session.commit()

    resp = await client.get(
        "/api/v1/dashboard/summary", params={"from_date": "2026-06-01", "to_date": "2026-06-30"}
    )
    assert resp.status_code == 200
    body = resp.json()

    for field, figure_id, emitted in (
        ("income_trace", "dashboard.income", body["total_income_month"]),
        ("expense_trace", "dashboard.expenses", body["total_expenses_month"]),
        ("cashflow_trace", "dashboard.cashflow", body["cashflow_month"]),
    ):
        trace = body[field]
        assert trace is not None, field
        assert trace["figure_id"] == figure_id
        assert trace["currency"] == base_currency
        # Invariant (2): the emitted number equals the trace it ships with.
        assert trace["result"] == pytest.approx(emitted, abs=MONEY_EPSILON)
        # Invariant (1) over the wire: the steps reproduce the result.
        assert abs(sum(s["result"] for s in trace["steps"]) - trace["result"]) <= MONEY_EPSILON
    assert body["cashflow_month"] == pytest.approx(base_currency.of(160.0))


@pytest.mark.asyncio
async def test_historical_net_worth_before_the_first_snapshot_is_calculated_for_its_own_day(
    client: AsyncClient, db_session: AsyncSession
):
    """A closed period that predates the first snapshot is answered for ITS OWN end (#1559).

    Nothing ever writes a snapshot for a past date, so on a fresh install the series is a day
    old while the first sync pulls in one to two YEARS of transactions. Every month the user
    pages back to therefore predates it. The reader used to fall back to the earliest snapshot
    and date the figure with that snapshot's day: today's net worth under a heading like "June".
    It is now calculated from the bookings and dated valuations of that day, dated the period
    end, and marked as calculated. Note ``net_worth_trace`` stays null for historical reads by
    design — that is the accepted Phase-0 limitation, not the thing under test here.
    """
    from app.models.net_worth_snapshot import NetWorthSnapshot

    # The snapshot is dated today and the period is the month before today's, so the period
    # predates the first snapshot on every calendar day — which is the case under test. The
    # literal July-2026 snapshot and June-2026 period this used to name put the period end on or
    # after today for every day up to 30 June, and the summary then read a LIVE figure dated
    # today (#770): the assertion was measuring the calendar, not the label.
    snapshot_date = today_local()
    period_to = snapshot_date.replace(day=1) - timedelta(days=1)
    period_from = period_to.replace(day=1)
    db_session.add(NetWorthSnapshot(snapshot_date=snapshot_date, total_balance=24_400.0))
    # One account, first booked on the period's first day, and moved by 400 since the period.
    account = await _seed_account(db_session, account_id="acc_hist_nw")
    account.balance = 24_400.0
    db_session.add_all(
        [
            Transaction(id="txn_hist_nw_open", account_id=account.id, booking_date=period_from,
                        amount=20_000.0, currency="EUR"),
            Transaction(id="txn_hist_nw_since", account_id=account.id, booking_date=snapshot_date,
                        amount=400.0, currency="EUR"),
        ]
    )
    await db_session.commit()

    resp = await client.get(
        "/api/v1/dashboard/summary",
        params={
            "from_date": period_from.isoformat(),
            "to_date": period_to.isoformat(),
            "compare": "yoy",
        },
    )
    assert resp.status_code == 200
    body = resp.json()

    assert body["net_worth_as_of"] == period_to.isoformat(), "the day asked for, not a later one"
    assert body["net_worth_computed"] is True
    # The balance walked back over what moved it after the period: 24 400 − 400.
    assert body["net_worth"] == pytest.approx(24_000.0, abs=MONEY_EPSILON)

    # A year earlier nothing was known yet, so there is no comparison. The field is nullable and
    # the KPI renders nothing for null: drop it, do not invent it.
    assert body["yoy_net_worth_delta"] is None
