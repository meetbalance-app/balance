"""The trend answers carry `Money` and name their base (#1849, #1850, ADR-0045).

Net worth over time, the savings goals, the income sources, the category trends, the insight feed,
the currency exposure and the annual report sent floats, each rounded to the cent with `round`
where it was rounded at all, and named no currency. Each figure is now `Money` in the
installation's base (`MoneyNumber` on the wire), each currency's total converted once and rounded
once, a half away from zero; every answer says which base in `base_currency`; a figure a missing
quote withholds is null, never 0 (D8: the two fields that sent null under a non-null number now say
so). With EUR and with USD as the base.

THE CENTS THAT MOVE (V9's class): Python's `round` rounds a half to the even cent on the binary
float, so a figure whose exact value ends in half a cent went down where the money core rounds it
up. A dollar quote of 1.6 makes such halves: USD 0.20 is EUR 0.125, USD 120.20 is EUR 75.125.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.schemas.money import money_number
from tests.conftest import USD_QUOTE, BaseCurrency

pytestmark = pytest.mark.asyncio

_TODAY = date(2026, 6, 20)


def _pin_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.v1.endpoints.dashboard_trends.today_local", lambda: _TODAY)


def _account(account_id: str, balance: float, currency: str, **extra: object) -> Account:
    return Account(
        id=account_id, iban=f"NL00TRND{account_id[-6:]:0>10}", name=account_id, balance=balance,
        currency=currency, is_active=True, is_manual=False, is_own_account=True,
        manual_account_kind="checking", balance_source="provider", **extra,
    )


def _row(row_id: str, account_id: str, day: date, amount: float, currency: str, **extra: object) -> Transaction:
    return Transaction(
        id=row_id, account_id=account_id, booking_date=day, value_date=day, amount=amount,
        currency=currency, is_internal_transfer=False, raw_payload={"status": "BOOK"}, **extra,
    )


async def _quote(db: AsyncSession, quote: Decimal = USD_QUOTE) -> None:
    db.add(ExchangeRate(currency="USD", rate=1.0 / float(quote), quote=str(quote), source="ecb"))
    await db.commit()


async def _euro_base_with_a_dollar_at_1_6(db: AsyncSession) -> None:
    db.add(AppSetting(key="BASE_CURRENCY", value="EUR"))
    await _quote(db, Decimal("1.6"))


# ── Every answer names its base ──────────────────────────────────────────────


async def test_every_trend_answer_names_its_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _pin_today(monkeypatch)
    await _quote(db_session)
    db_session.add_all([
        _account("acc_tb_main", 1000.0, "EUR", savings_goal=5000.0),
        Category(id="cat_tb", name="Dining"),
        NetWorthSnapshot(snapshot_date=_TODAY - timedelta(days=3), total_balance=900.0),
    ])
    await db_session.flush()
    db_session.add_all([
        _row("t_tb_in", "acc_tb_main", date(2026, 6, 2), 900.0, "EUR", counterparty_name="Employer"),
        _row("t_tb_out", "acc_tb_main", date(2026, 6, 3), -30.0, "EUR", category_id="cat_tb"),
    ])
    await db_session.commit()

    answers = {
        "net-worth-history": (await client.get("/api/v1/dashboard/net-worth-history")).json(),
        "savings-goals": (await client.get("/api/v1/dashboard/savings-goals")).json(),
        "income-sources": (await client.get(
            "/api/v1/dashboard/income-sources", params={"from_date": "2026-06-01", "to_date": "2026-06-20"}
        )).json(),
        "category-trend": (await client.get(
            "/api/v1/dashboard/category-trend", params={"category_id": "cat_tb", "year": 2026}
        )).json(),
        "multi-category-trend": (await client.get(
            "/api/v1/dashboard/multi-category-trend", params={"year": 2026}
        )).json(),
        "currency-exposure": (await client.get("/api/v1/dashboard/currency-exposure")).json(),
    }
    for name, rows in answers.items():
        assert rows, name
        assert {row["base_currency"] for row in rows} == {base_currency.code}, name
    annual = (await client.get("/api/v1/dashboard/annual", params={"year": 2026})).json()
    assert annual["base_currency"] == base_currency.code


async def test_the_history_chart_sends_each_days_figure_exactly(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency,
) -> None:
    """A stored day is its snapshot, in the base; today is the live figure, converted once."""
    from app.core.timezone import today_local

    await _quote(db_session)
    today = today_local()
    db_session.add_all([
        _account("acc_tb_hist", 1000.01, "EUR"),
        NetWorthSnapshot(snapshot_date=today - timedelta(days=5), total_balance=1234.56),
    ])
    await db_session.commit()
    points = {p["date"]: p for p in (await client.get("/api/v1/dashboard/net-worth-history")).json()}
    assert points[(today - timedelta(days=5)).isoformat()]["balance"] == 1234.56
    # 1000.01 euros, 1250.0125 dollars: 1250.01.
    assert points[today.isoformat()]["balance"] == {"EUR": 1000.01, "USD": 1250.01}[base_currency.code]


async def test_the_goal_alert_and_the_copilot_read_the_cards_figures(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency,
) -> None:
    """`savings_goals_in_base`, what the goal alert and the copilot read, is the card's answer
    number for number."""
    from app.api.v1.endpoints.dashboard_trends import savings_goals_in_base
    from app.core.money import Money
    from app.core.timezone import today_local

    await _quote(db_session)
    db_session.add(_account("acc_tb_goal", 3000.01, "EUR", savings_goal=10000.0,
                            savings_target_date=date(2030, 1, 1)))
    await db_session.commit()
    (exact,) = await savings_goals_in_base(db_session, today_local())
    assert exact.goal == Money(Decimal("10000"), base_currency.code)
    assert exact.current_balance is not None and exact.current_balance.currency == base_currency.code
    (card,) = (await client.get("/api/v1/dashboard/savings-goals")).json()
    for field in ("current_balance", "goal", "required_monthly"):
        figure = getattr(exact, field)
        assert (None if figure is None else money_number(figure)) == card[field], field
    assert exact.progress == card["progress"]


async def test_the_copilots_income_sources_are_the_cards(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency,
) -> None:
    """`income_sources_in_base`, what the copilot reads, is the route's answer; the route keeps its
    published operation."""
    from app.api.v1.endpoints.dashboard_trends import income_sources_in_base

    await _quote(db_session)
    db_session.add(_account("acc_tb_inc", 0.0, "EUR"))
    await db_session.flush()
    db_session.add_all([
        _row("t_tb_i1", "acc_tb_inc", date(2026, 5, 2), 1234.56, "EUR", counterparty_name="Employer"),
        _row("t_tb_i2", "acc_tb_inc", date(2026, 5, 3), 0.07, "USD", counterparty_name="Tiny"),
    ])
    await db_session.commit()
    params = {"from_date": "2026-05-01", "to_date": "2026-05-31"}
    card = (await client.get("/api/v1/dashboard/income-sources", params=params)).json()
    exact = await income_sources_in_base(date(2026, 5, 1), date(2026, 5, 31), 1000, db=db_session)
    assert [
        (s.name, None if s.total is None else money_number(s.total)) for s in exact
    ] == [(s["name"], s["total"]) for s in card]
    operation = app.openapi()["paths"]["/api/v1/dashboard/income-sources"]["get"]
    assert operation["operationId"] == "get_income_sources_api_v1_dashboard_income_sources_get"


# ── The category trends ───────────────────────────────────────────────────────


async def test_each_trend_month_is_the_exact_month_total(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each currency's month total converted once: 0.07 + 0.07 dollars are 0.14 dollars, 0.112
    euros, 0.11 — two rows converted apart and added were 0.12 (0.056 each, rounded on the card)."""
    from app.services import money_agg

    _pin_today(monkeypatch)
    await _quote(db_session)
    db_session.add_all([_account("acc_tb_tr", 0.0, "EUR"), Category(id="cat_tb_tr", name="Fees")])
    await db_session.flush()
    db_session.add_all([
        _row("t_tb_tr1", "acc_tb_tr", date(2026, 4, 2), -0.07, "USD", category_id="cat_tb_tr"),
        _row("t_tb_tr2", "acc_tb_tr", date(2026, 4, 9), -0.07, "USD", category_id="cat_tb_tr"),
        _row("t_tb_tr3", "acc_tb_tr", date(2026, 5, 9), -10.0, "EUR", category_id="cat_tb_tr"),
    ])
    await db_session.commit()
    months = (await client.get(
        "/api/v1/dashboard/category-trend", params={"category_id": "cat_tb_tr", "year": 2026}
    )).json()
    assert [m["total"] for m in months][3:5] == {"EUR": [0.11, 10.0], "USD": [0.14, 12.5]}[base_currency.code]
    (multi,) = (await client.get(
        "/api/v1/dashboard/multi-category-trend", params={"year": 2026}
    )).json()
    assert multi["months"] == [m["total"] for m in months]
    april = await money_agg.category_totals_in_base(
        db_session,
        [Transaction.booking_date >= date(2026, 4, 1), Transaction.booking_date <= date(2026, 4, 30),
         Transaction.amount < 0],
        *base_currency.conversion,
        absolute=True,
    )
    figure = april["cat_tb_tr"]
    assert figure is not None and float(figure.amount) == months[3]["total"]


async def test_a_trend_month_without_a_quote_is_null_and_says_so(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D8: the month was sent as null under a schema that said "number"; the schema says null now."""
    _pin_today(monkeypatch)
    db_session.add_all([_account("acc_tb_nq", 0.0, "EUR"), Category(id="cat_tb_nq", name="Travel")])
    await db_session.flush()
    db_session.add(_row("t_tb_nq", "acc_tb_nq", date(2026, 3, 2), -40.0, "GBP", category_id="cat_tb_nq"))
    await db_session.commit()
    months = (await client.get(
        "/api/v1/dashboard/category-trend", params={"category_id": "cat_tb_nq", "year": 2026}
    )).json()
    assert months[2]["total"] is None and months[1]["total"] == 0.0
    schemas = app.openapi()["components"]["schemas"]
    for name, field in (("CategoryTrendMonth", "total"), ("AnnualCategory", "total")):
        assert {"type": "null"} in schemas[name]["properties"][field]["anyOf"], name


# ── The annual report ─────────────────────────────────────────────────────────


async def test_the_annual_categories_add_up_to_their_total(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency,
) -> None:
    """V8: the categories are lines of one total, each currency's year total converted once and
    spread over them. Two categories of 0.01 euros on a dollar base: the total is 0.025 dollars,
    0.03; each on its own was 0.0125, 0.01, and the lines added to 0.02."""
    await _quote(db_session)
    db_session.add_all([
        _account("acc_tb_an", 0.0, "EUR"),
        Category(id="cat_tb_a1", name="One"),
        Category(id="cat_tb_a2", name="Two"),
    ])
    await db_session.flush()
    db_session.add_all([
        _row("t_tb_a1", "acc_tb_an", date(2025, 3, 2), -0.01, "EUR", category_id="cat_tb_a1"),
        _row("t_tb_a2", "acc_tb_an", date(2025, 3, 3), -0.01, "EUR", category_id="cat_tb_a2"),
    ])
    await db_session.commit()
    report = (await client.get("/api/v1/dashboard/annual", params={"year": 2025})).json()
    lines = [Decimal(str(c["total"])) for c in report["categories"]]
    assert sum(lines) == {"EUR": Decimal("0.02"), "USD": Decimal("0.03")}[base_currency.code]
    assert Decimal(str(report["total_expenses"])) == sum(
        Decimal(str(m["expenses"])) for m in report["months"]
    )


# ── The insight feed ──────────────────────────────────────────────────────────


async def test_the_large_debit_is_rounded_once(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """USD 120.20 is EUR 75.125 at 1.6: 75.13, where `round` gave 75.12."""
    _pin_today(monkeypatch)
    await _euro_base_with_a_dollar_at_1_6(db_session)
    db_session.add(_account("acc_tb_ld", 5000.0, "EUR"))
    await db_session.flush()
    db_session.add_all(
        _row(f"t_tb_ld{n}", "acc_tb_ld", _TODAY - timedelta(days=n + 1), -10.0, "EUR",
             counterparty_name="Corner Shop")
        for n in range(12)
    )
    db_session.add(_row("t_tb_ldbig", "acc_tb_ld", _TODAY - timedelta(days=3), -120.20, "USD",
                        counterparty_name="Big Store"))
    await db_session.commit()
    (large,) = [i for i in (await client.get("/api/v1/dashboard/insights")).json() if i["type"] == "large_debit"]
    assert (large["value"], large["params"]["amount"], large["base_currency"]) == (75.13, 75.13, "EUR")


async def test_the_merchant_spike_converts_each_months_currency_total_once(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """USD 40 in April and May (EUR 25 each), USD 120.20 in June (EUR 75.125): the current figure
    75.13, the usual 25.00, the ratio of the two 3.0."""
    _pin_today(monkeypatch)
    await _euro_base_with_a_dollar_at_1_6(db_session)
    db_session.add(_account("acc_tb_sp", 0.0, "EUR"))
    await db_session.flush()
    db_session.add_all([
        _row("t_tb_sp0", "acc_tb_sp", date(2026, 3, 30), -5.0, "EUR", counterparty_name="Kiosk"),
        _row("t_tb_sp1", "acc_tb_sp", date(2026, 4, 10), -20.0, "USD", counterparty_name="Bar"),
        _row("t_tb_sp2", "acc_tb_sp", date(2026, 4, 11), -20.0, "USD", counterparty_name="Bar"),
        _row("t_tb_sp3", "acc_tb_sp", date(2026, 5, 10), -40.0, "USD", counterparty_name="Bar"),
        _row("t_tb_sp4", "acc_tb_sp", date(2026, 6, 5), -120.20, "USD", counterparty_name="Bar"),
    ])
    await db_session.commit()
    (spike,) = [i for i in (await client.get("/api/v1/dashboard/insights")).json() if i["type"] == "merchant_spike"]
    assert spike["params"] == {"name": "Bar", "ratio": 3.0, "current": 75.13, "avg": 25.0}
    assert spike["text"].endswith("(€75 vs €25)")


# ── The currency exposure ─────────────────────────────────────────────────────


async def test_the_exposure_is_each_currencys_total_converted_once(
    client: AsyncClient, db_session: AsyncSession,
) -> None:
    """USD 0.10 and 0.10 on two accounts: 0.20 dollars, EUR 0.125 at 1.6, 0.13 (`round` gave
    0.12). The rate is the quote's exact inverse, 0.625 euros a dollar."""
    await _euro_base_with_a_dollar_at_1_6(db_session)
    db_session.add_all([_account("acc_tb_e1", 0.10, "USD"), _account("acc_tb_e2", 0.10, "USD")])
    await db_session.commit()
    (row,) = (await client.get("/api/v1/dashboard/currency-exposure")).json()
    assert (row["balance"], row["balance_base"], row["rate"]) == (0.2, 0.13, 0.625)
    assert row["balance_eur"] == 0.13 and row["rate_is_fallback"] is False


async def test_a_rate_without_a_quote_is_no_rate_the_exposure_converts_at(
    client: AsyncClient, db_session: AsyncSession,
) -> None:
    """A rate typed as euros per unit (no quote, not a coin's price) is one the exact conversion
    withholds (#1849, W0a): the row stays, its base figure is null, the rate a 1.0 placeholder."""
    db_session.add_all([
        ExchangeRate(currency="CHF", rate=0.9, source="manual"),
        _account("acc_tb_chf", 100.0, "CHF"),
    ])
    await db_session.commit()
    (row,) = (await client.get("/api/v1/dashboard/currency-exposure")).json()
    assert (row["balance"], row["balance_base"], row["rate"], row["rate_is_fallback"]) == (
        100.0, None, 1.0, True
    )


async def test_a_dollar_ledger_names_its_base_with_no_quote_at_all(
    client: AsyncClient, db_session: AsyncSession,
) -> None:
    db_session.add(AppSetting(key="BASE_CURRENCY", value="USD"))
    db_session.add(_account("acc_tb_usd", 500.0, "USD"))
    await db_session.commit()
    (row,) = (await client.get("/api/v1/dashboard/currency-exposure")).json()
    assert (row["base_currency"], row["balance_base"], row["rate_is_fallback"]) == ("USD", 500.0, False)


async def test_a_currency_whose_balance_cannot_be_read_keeps_its_row(
    client: AsyncClient, db_session: AsyncSession,
) -> None:
    """THE ROW STAYS: the card says which currencies are held, so an account whose code is no
    currency or whose balance is no figure (an infinity has no twin) keeps its currency's row, both
    of its figures withheld (null), never 0. The rows beside it keep theirs."""
    db_session.add(AppSetting(key="BASE_CURRENCY", value="EUR"))
    db_session.add_all([
        _account("acc_tb_eur", 100.0, "EUR"),
        _account("acc_tb_bad", 12.34, "EURO"),
        _account("acc_tb_inf", math.inf, "USD"),
        _account("acc_tb_gbp", 10.0, "GBP"),
        _account("acc_tb_gbp_inf", -math.inf, "GBP"),
    ])
    await db_session.commit()
    rows = (await client.get("/api/v1/dashboard/currency-exposure")).json()
    assert {row["currency"]: (row["balance"], row["balance_base"]) for row in rows} == {
        "EUR": (100.0, 100.0), "EURO": (None, None), "USD": (None, None), "GBP": (None, None),
    }
    assert [row["rate_is_fallback"] for row in rows if row["currency"] == "EURO"] == [True]
