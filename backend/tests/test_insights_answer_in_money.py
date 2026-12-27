"""The Insights page, its table, "Why?" and the feed hand on `Money` in the base and name it (#1849,
#1850).

The page's month and its table were exact inside since #1849 but handed the endpoint floats
(`_wire`); the schemas now take the `Money` (`MoneyNumber`), a withheld figure as null where the
schema says so (D8), and each answer names its base. Shares, percentages and deviations stay
numbers that are not money (`Ratio`). "Why?" told the provider every amount was in euros and
converted the largest payment as a float; the feed's insights named no base. `price_index` and
`measured_series` take `Money`. Run with EUR and with USD as the base.
"""
from __future__ import annotations

import itertools
import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor
from app.main import app
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services import (
    exact_figures,
    fx,
    insight_why,
    insights,
    insights_page,
    insights_years,
    net_worth_history,
    price_index,
)
from app.services.insights import month_shift
from app.services.measured_series import nothing_measured
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

NOW = "2026-09-15 12:00:00"
_ids = itertools.count()


async def _ledger(db: AsyncSession, base: str, rows: list[tuple[str, float, str | None]]) -> None:
    """An account in the base and its bookings, (YYYY-MM-DD, amount, category) in the base."""
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(Account(id="acc_aim", iban="NL00AIMM0000000001", name="Current", balance=1500.0,
                   currency=base, is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all(
        Transaction(
            id=f"txn_aim_{next(_ids)}", account_id="acc_aim", booking_date=date.fromisoformat(day),
            amount=amount, currency=base, category_id=category_id, counterparty_name="Shop",
        )
        for day, amount, category_id in rows
    )
    await db.commit()


def _months(last: str, values: list[float], category_id: str | None) -> list[tuple[str, float, str | None]]:
    first = month_shift(last, 1 - len(values))
    return [(f"{month_shift(first, k)}-01", value, category_id) for k, value in enumerate(values)]


def _money_or_none(value: object, base: str) -> bool:
    return value is None or (isinstance(value, Money) and value.currency == base)


@time_machine.travel(NOW, tick=False)
async def test_the_month_hands_money_in_the_base_and_names_it(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    base = base_currency.code
    await _ledger(db_session, base, [
        *_months("2026-09", [-100.0 - 10 * k for k in range(13)] + [-400.55], "cat_groceries"),
        *_months("2026-09", [3000.0] * 14, None),
    ])
    db_session.add(NetWorthSnapshot(snapshot_date=date(2026, 8, 31), total_balance=1234.56))
    await db_session.commit()

    data = await insights_page.build_month(db_session, None)

    assert data["base_currency"] == base
    assert all(isinstance(v, Money) and v.currency == base for v in data["figures"].values())
    (groceries,) = data["categories"]
    assert all(_money_or_none(v, base) for v in [*groceries["values"], *groceries["normals"]])
    assert groceries["value"] == Money(Decimal("400.55"), base)
    assert all(isinstance(edge, Money) for edge in groceries["band"])
    assert all(_money_or_none(v, base) for v in data["compare"]["prev"].values() if not isinstance(v, str | bool))
    assert all(isinstance(f["value"], Money) for f in data["findings"] if "value" in f)
    assert all(_money_or_none(p[k], base) for p in data["cashflow"] for k in ("income", "spent", "over"))
    assert data["net_worth"] and all(isinstance(p["value"], Money) for p in data["net_worth"])
    assert all(p["value"].currency == base for p in data["net_worth"])
    # Shares stay numbers that are not money.
    assert all(isinstance(pct, float | type(None)) for pct in groceries["normal_pcts"])

    body = (await client.get("/api/v1/insights/month")).json()
    assert body["base_currency"] == base
    assert body["figures"] == exact_figures.json_numbers(data["figures"])
    assert body["categories"][0]["value"] == 400.55


async def test_the_schema_says_where_a_withheld_month_is_null() -> None:
    """D8: these carried NaN under a non-null `float`, sent as null; the schema now says null."""
    schemas = app.openapi()["components"]["schemas"]

    def nullable(schema: dict[str, Any]) -> bool:
        return {"type": "null"} in schema.get("anyOf", [])

    figures = schemas["InsightsFigures"]["properties"]
    assert all(nullable(figures[k]) for k in ("spent", "income", "over"))
    category = schemas["InsightsCategory"]["properties"]
    assert nullable(category["value"]) and nullable(category["values"]["items"])
    assert nullable(schemas["InsightsFinding"]["properties"]["spark"]["items"])
    assert "base_currency" in schemas["InsightsMonth"]["properties"]
    assert "base_currency" in schemas["InsightsYears"]["properties"]


@time_machine.travel(NOW, tick=False)
async def test_a_month_no_rate_converts_is_null_never_zero(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    base = base_currency.code
    await _ledger(db_session, base, _months("2026-09", [-100.0] * 14, "cat_groceries"))
    db_session.add(Transaction(id="txn_aim_chf", account_id="acc_aim", booking_date=date(2026, 9, 2),
                               amount=-50.0, currency="CHF", category_id="cat_groceries"))
    await db_session.commit()

    body = (await client.get("/api/v1/insights/month")).json()

    assert body["figures"]["spent"] is None
    (groceries,) = body["categories"]
    assert groceries["value"] is None and groceries["values"][-1] is None
    assert groceries["values"][-2] == 100.0


def _years_rows() -> list[tuple[str, float, str | None]]:
    return [
        (f"{y}-{m:02d}-01", amount, cid)
        for y, spend in ((2023, -100.0), (2024, -110.0), (2025, -160.0), (2026, -150.0))
        for m in range(1, 13) if (y, m) <= (2026, 9)
        for amount, cid in ((spend, "cat_groceries"), (2000.0, None))
    ]


@time_machine.travel(NOW, tick=False)
async def test_the_table_hands_money_in_the_money_lenses_and_shares_in_the_income_lens(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    base = base_currency.code
    await _ledger(db_session, base, _years_rows())

    view = await insights_years.build_years(db_session, "year", None)

    assert view["base_currency"] == base
    (row,) = view["rows"]
    cell = row["cells"][view["columns"].index(2024)]
    assert cell["shown"] == Money(Decimal("1320.00"), base)
    assert isinstance(cell["real"], Money) and cell["real"].currency == base
    assert isinstance(cell["deviation"], float)
    assert all(isinstance(p["value"], Money) for p in row["spark"])
    assert all(_money_or_none(c["shown"], base) for c in view["foot"]["spent"])
    # What the report builder stores: Money as its number, and no Unrounded anywhere.
    assert (await client.get("/api/v1/insights/years")).json() == exact_figures.json_numbers(view)

    shares = await insights_years.build_years(db_session, "income", None)
    share = shares["rows"][0]["cells"][shares["columns"].index(2024)]["shown"]
    assert isinstance(share, float) and share == pytest.approx(1320.0 / 24000.0 * 100)


@pytest.mark.parametrize("lens", ["year", "month", "income"])
@time_machine.travel(NOW, tick=False)
async def test_a_report_block_carries_the_table_the_page_answers(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency, lens: str
) -> None:
    """The report's years block holds the table as JSON (`exact_figures.json_numbers`), and its
    answer reads that copy back (`ReportResolvedWidget.years`): an amount there is a number."""
    await _ledger(db_session, base_currency.code, _years_rows())
    block = {"id": "w1", "type": "years_table",
             "datasource": {"key": "insights_years", "dimensions": [], "metrics": [], "filters": {"lens": lens}}}
    response = await client.post("/api/v1/reports/preview", json={
        "from_date": "2026-01-01", "to_date": "2026-09-15", "runtime_filters": {},
        "config_json": {"layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}], "widgets": [block]},
    })

    assert response.status_code == 200, response.text
    page = (await client.get("/api/v1/insights/years", params={"lens": lens, "end": 2026})).json()
    assert response.json()["resolved_widgets"][0]["years"] == page
    assert page["rows"][0]["cells"][0]["shown"] is not None


async def test_prices_of_another_year_take_money_and_round_once() -> None:
    today = date(2026, 9, 15)
    amount = Money(Decimal("1000.00"), "USD")
    factor = price_index.factor(2020, to_year=2026, to_month=8, today=today)
    assert factor is not None
    assert price_index.in_prices_of(amount, factor) == (amount * Decimal(repr(factor))).round()
    japan = price_index.factor(2020, to_year=2026, country="JP", today=today)
    assert japan is None and price_index.in_prices_of(amount, japan) is None


async def test_nothing_measured_takes_money_and_needs_no_tolerance(db_session: AsyncSession) -> None:
    zero, cent = from_minor(0, "USD"), from_minor(1, "USD")
    assert await nothing_measured(db_session, [zero, None, zero]) is True
    assert await nothing_measured(db_session, [zero, from_minor(-1, "USD")]) is False
    assert await nothing_measured(db_session, [cent]) is False


@time_machine.travel(NOW, tick=False)
async def test_why_names_the_base_and_converts_the_largest_payment_once(
    db_session: AsyncSession, base_currency: BaseCurrency, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = base_currency.code
    other = "EUR" if base == "USD" else "USD"
    db_session.add(Category(id="cat_why", name="Bread"))
    await _ledger(db_session, base, [("2026-06-03", -60.0, "cat_why"), ("2026-06-05", -33.33, "cat_why")])
    db_session.add(Transaction(id="txn_aim_other", account_id="acc_aim", booking_date=date(2026, 6, 4),
                               amount=-133.33, currency=other, category_id="cat_why",
                               counterparty_name="Abroad"))
    await db_session.commit()

    async def build_month(_db: AsyncSession, _month: str | None) -> dict[str, object]:
        return {
            "base_currency": base,
            "month": "2026-06",
            "findings": [{"number": 1, "kind": "category_above_normal", "category_id": "cat_why",
                          "value": Money(Decimal("226.66"), base), "normal": None, "spark": []}],
            "categories": [{"id": "cat_why", "name": "Bread"}],
            "figures": {"spent": None, "income": None, "over": None},
        }

    monkeypatch.setattr(insights_page, "build_month", build_month)
    facts = await insight_why.finding_facts(db_session, "2026-06", 1, share_transactions=True)

    assert facts is not None
    assert facts["currency"] == base
    assert facts["value"] == 226.66 and facts["normal"] is None
    # 133.33 of the other currency, converted once into the base and rounded once.
    converted = fx.to_base(Money(Decimal("133.33"), other), *base_currency.conversion)
    assert converted is not None and converted.amount in (Decimal("106.66"), Decimal("166.66"))
    largest = facts["largest_payment"]
    assert isinstance(largest, dict) and largest["merchant"] == "Abroad"
    assert largest["amount"] == float(converted.amount)
    json.dumps(facts)


@time_machine.travel(NOW, tick=False)
async def test_a_feed_insight_names_its_base_and_its_amount_exactly(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    base = base_currency.code
    await _ledger(db_session, base, [("2026-09-02", -49.99, None), ("2026-09-05", -49.99, None)])

    (found,) = await insights.duplicate_charge_signals(db_session)

    assert found.base_currency == base
    assert found.metric == 49.99 and found.evidence["amount"] == 49.99
    assert "49.99" in found.detail


@time_machine.travel(NOW, tick=False)
async def test_net_worth_is_read_from_the_exact_figure(
    db_session: AsyncSession, base_currency: BaseCurrency, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page reads each day's `figure` (#1849)."""
    base = base_currency.code
    await _ledger(db_session, base, _months("2026-09", [-10.0] * 3, "cat_groceries"))
    figure = Money(Decimal("777.77"), base)
    day = net_worth_history.NetWorthDay(
        day=date(2026, 7, 31), as_of=date(2026, 7, 31), computed=False,
        unknown_legs=(), figure=figure,
    )

    async def series(*_args: object, **_kwargs: object) -> list[net_worth_history.NetWorthDay]:
        return [day]

    monkeypatch.setattr(net_worth_history, "net_worth_series", series)
    data = await insights_page.build_month(db_session, None)

    assert data["net_worth"][0] == {"month": "2026-07", "value": figure, "computed": False}
