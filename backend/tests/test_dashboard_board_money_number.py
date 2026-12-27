"""The dashboard board in exact money (#1849, #1850): every figure is a `Money` of the base, sent
as a JSON number on the base's grid, a withheld one is None (null on the wire, never NaN), and
every answer with a base amount names its base.

Measured before the change: the board's answers held floats; the investments total was the sum of
unrounded per-currency products (1160.074 euros for 1000.05 euros and 200.03 dollars); a category,
the period's spend and the forecast's actuals carried NaN for a withheld figure; the monthly cash
flow, the net-worth points, the daily spend, the category breakdown, the recurring lists and the
forecast named no base; and on a dollar base the investments, category-spend and Safe-to-spend
traces still said EUR. Every test runs with EUR and with USD as the base, one with the yen.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import dashboard
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.transaction import Transaction
from app.services.recurring_expenses import invalidate_recurring_cache
from tests.conftest import USD_QUOTE, BaseCurrency

pytestmark = pytest.mark.asyncio

NOW = "2026-09-20 12:00:00"
TODAY = date(2026, 9, 20)

#: Each month from February to the running September: a salary, the rent, groceries in euros and a
#: meal in dollars, and an expense nobody filed. (id, day of the month, amount, currency, account,
#: category, counterparty)
_MONTHLY = (
    ("sal", 1, 3000.00, "EUR", "acc_mn_eur", None, "Acme Payroll"),
    ("rent", 3, -1200.00, "EUR", "acc_mn_eur", "cat_mn_rent", "Landlord"),
    ("food", 10, -45.55, "EUR", "acc_mn_eur", "cat_mn_food", "Grocer"),
    ("usd", 12, -12.34, "USD", "acc_mn_usd", "cat_mn_food", "Diner"),
    ("misc", 15, -9.99, "EUR", "acc_mn_eur", None, "Kiosk"),
)

#: The money fields of each answer the board reads, by path (`[]` for every item of a list).
_MONEY: dict[str, tuple[str, ...]] = {
    "/api/v1/dashboard/summary?compare=yoy": (
        "net_worth", "net_worth_delta_month", "total_income_month", "total_expenses_month",
        "cashflow_month", "investments_total", "accounts_balance_savings",
        "accounts_balance_non_savings", "accounts_balance_total", "yoy_income", "yoy_expenses",
        "yoy_cashflow", "yoy_net_worth_delta",
    ),
    "/api/v1/dashboard/networth?from_date=2026-02-01": ("[].balance",),
    "/api/v1/dashboard/daily-spend": ("days[].total",),
    "/api/v1/dashboard/cashflow?from_date=2026-02-01": ("[].income", "[].expenses", "[].net"),
    "/api/v1/dashboard/categories": (
        "items[].total", "items[].budget", "items[].board_spent", "items[].board_budget",
        "items[].projected_total", "items[].effective_budget", "grand_total",
        "uncategorized_total", "total_spend",
    ),
    "/api/v1/dashboard/recurring": (
        "[].average_amount", "[].last_amount", "[].monthly_equivalent", "[].annual_cost",
        "[].monthly_equivalent_year_ago",
    ),
    "/api/v1/dashboard/recurring-income": (
        "[].average_amount", "[].last_amount", "[].monthly_equivalent", "[].annual_amount",
    ),
    "/api/v1/dashboard/forecast": (
        "actual_income", "actual_expenses", "actual_net", "baseline_income", "baseline_expenses",
        "projected_income", "projected_expenses", "projected_net", "current_net_worth",
        "projected_net_worth", "current_balance", "projected_balance",
        "expected_income_remaining", "expected_expenses_remaining", "expected_net_remaining",
        "daily_actuals[].income", "daily_actuals[].expenses", "daily_actuals[].net",
        "upcoming_recurring[].amount",
    ),
    "/api/v1/dashboard/safe-to-spend": (
        "buffer", "upcoming_bills", "card_balances_due", "safe_to_spend", "per_day",
        "monthly_burn", "cards[].amount",
    ),
    "/api/v1/dashboard/internal-transfer-reconciliation": ("residual_base", "orphans[].amount_base"),
}

#: Where each answer names its base: on the answer, or on each item of a list.
_NAMES_ITS_BASE = {
    "/api/v1/dashboard/summary?compare=yoy": "base_currency",
    "/api/v1/dashboard/networth?from_date=2026-02-01": "[].base_currency",
    "/api/v1/dashboard/daily-spend": "base_currency",
    "/api/v1/dashboard/cashflow?from_date=2026-02-01": "[].base_currency",
    "/api/v1/dashboard/categories": "base_currency",
    "/api/v1/dashboard/recurring": "[].base_currency",
    "/api/v1/dashboard/recurring-income": "[].base_currency",
    "/api/v1/dashboard/forecast": "base_currency",
    "/api/v1/dashboard/safe-to-spend": "base_currency",
    "/api/v1/dashboard/internal-transfer-reconciliation": "base_currency",
}


async def _ledger(db: AsyncSession, *, quotes: dict[str, str] | None = None) -> None:
    """Two linked accounts (euros, dollars), a savings account, a card, two holdings and eight
    months of bookings, the first booked on the 1st so every month is whole."""
    for currency, quote in {"USD": str(USD_QUOTE), **(quotes or {})}.items():
        db.add(ExchangeRate(currency=currency, rate=1.0 / float(quote), quote=quote, source="ecb"))
    db.add_all(
        [
            Category(id="cat_mn_food", name="Food", monthly_budget=300.0),
            Category(id="cat_mn_rent", name="Rent", monthly_budget=0.0),
            Account(id="acc_mn_eur", iban="NL91TESTMNEUR00001", name="Checking", balance=2500.10,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="acc_mn_usd", iban="NL91TESTMNUSD00001", name="Dollars", balance=1000.07,
                    currency="USD", is_active=True, is_manual=False, is_own_account=True),
            Account(id="acc_mn_sav", iban="NL91TESTMNSAV00001", name="Savings", balance=5000.0,
                    currency="EUR", is_active=True, is_manual=True, manual_account_kind="savings",
                    is_own_account=True),
            Account(id="acc_mn_card", iban="NL91TESTMNCRD00001", name="Visa", balance=-400.10,
                    currency="EUR", is_active=True, is_manual=False, manual_account_kind="card",
                    balance_source="provider", is_own_account=True),
            Investment(id="inv_mn_eur", name="World", kind="etf", current_value=1000.05,
                       currency="EUR", is_active=True),
            Investment(id="inv_mn_usd", name="US", kind="etf", current_value=200.03,
                       currency="USD", is_active=True),
        ]
    )
    await db.flush()
    for month in range(2, 10):
        for id_, day, amount, currency, account, category, party in _MONTHLY:
            booked = date(2026, month, day)
            if booked > TODAY:
                continue
            db.add(
                Transaction(id=f"mn_{id_}_{month}", account_id=account, booking_date=booked,
                            value_date=booked, amount=amount, currency=currency,
                            category_id=category, counterparty_name=party,
                            is_internal_transfer=False)
            )
    await db.commit()
    invalidate_recurring_cache()


def _at(body: Any, path: str) -> list[Any]:
    """Every value at `path` (`a.b`, `[]` for each item of a list) in `body`."""
    values = [body]
    for part in path.split("."):
        name, each = (part[:-2], True) if part.endswith("[]") else (part, False)
        values = [value[name] if name else value for value in values]
        if each:
            values = [item for value in values for item in value]
    return values


#: The decimals of the bases these tests run on (ISO 4217).
_DECIMALS = {"EUR": 2, "USD": 2, "JPY": 0}


def _off_the_grid(value: object, base: str) -> bool:
    """Whether `value` is no JSON number with at most the base's decimals (None is a withheld one)."""
    if value is None:
        return False
    if isinstance(value, bool) or not isinstance(value, int | float):
        return True
    return (Decimal(repr(value)).scaleb(_DECIMALS[base]) % 1) != 0


@time_machine.travel(NOW, tick=False)
async def test_every_board_figure_is_a_number_on_the_bases_grid_and_names_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session)
    off: dict[str, list[str]] = {}
    unnamed: list[str] = []
    for path, fields in _MONEY.items():
        response = await client.get(path)
        assert response.status_code == 200, f"{path}: {response.text[:300]}"
        body = response.json()
        for field in fields:
            bad = [repr(v) for v in _at(body, field) if _off_the_grid(v, base_currency.code)]
            if bad:
                off[f"{path} {field}"] = bad
        named = _at(body, _NAMES_ITS_BASE[path])
        if not named or any(code != base_currency.code for code in named):
            unnamed.append(path)
    assert off == {}
    assert unnamed == []


@time_machine.travel(NOW, tick=False)
async def test_the_answers_hold_money_of_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """In process (the copilot and the parity probe read these): `Money`, never a float."""
    await _ledger(db_session)
    base = base_currency.code
    summary = await dashboard.get_summary(from_date=None, to_date=None, compare="yoy", db=db_session)
    card = await dashboard.get_safe_to_spend(db=db_session)
    forecast = await dashboard.get_forecast(db=db_session)
    breakdown = await dashboard.get_categories(from_date=None, to_date=None, db=db_session)
    figures = {
        "net_worth": summary.net_worth,
        "investments_total": summary.investments_total,
        "accounts_balance_total": summary.accounts_balance_total,
        "yoy_net_worth_delta": summary.yoy_net_worth_delta,
        "buffer": card.buffer,
        "monthly_burn": card.monthly_burn,
        "per_day": card.per_day,
        "actual_income": forecast.actual_income,
        "current_balance": forecast.current_balance,
        "total_spend": breakdown.total_spend,
        "items[0].total": breakdown.items[0].total,
    }
    held = {name: (type(f).__name__, getattr(f, "currency", None)) for name, f in figures.items()}
    expected = dict.fromkeys(figures, ("Money", base))
    expected["yoy_net_worth_delta"] = ("NoneType", None)  # a year back there was no ledger yet
    assert held == expected
    # 1000.05 euros and 200.03 dollars: each currency's total converted once, then added.
    assert summary.investments_total is not None
    assert summary.investments_total.amount == {"EUR": Decimal("1160.07"), "USD": Decimal("1450.09")}[base]


@time_machine.travel(NOW, tick=False)
async def test_a_withheld_figure_is_none_never_nan(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Dirhams without a quote: what they reach is withheld, None in process and null on the
    wire; what they do not reach keeps its figure."""
    await _ledger(db_session)
    db_session.add(
        Account(id="acc_mn_aed", iban="NL91TESTMNAED00001", name="Dirhams", balance=50_000.0,
                currency="AED", is_active=True, is_manual=False, is_own_account=True)
    )
    await db_session.flush()
    db_session.add(
        Transaction(id="mn_aed", account_id="acc_mn_aed", booking_date=date(2026, 9, 5),
                    value_date=date(2026, 9, 5), amount=-100.0, currency="AED",
                    category_id="cat_mn_rent", counterparty_name="Souk", is_internal_transfer=False)
    )
    await db_session.commit()
    invalidate_recurring_cache()

    summary = await dashboard.get_summary(from_date=None, to_date=None, compare=None, db=db_session)
    breakdown = await dashboard.get_categories(from_date=None, to_date=None, db=db_session)
    forecast = await dashboard.get_forecast(db=db_session)
    card = await dashboard.get_safe_to_spend(db=db_session)
    rent = next(item for item in breakdown.items if item.category_id == "cat_mn_rent")
    food = next(item for item in breakdown.items if item.category_id == "cat_mn_food")
    withheld = {
        "net_worth": summary.net_worth,
        "total_expenses_month": summary.total_expenses_month,
        "rent.total": rent.total,
        "total_spend": breakdown.total_spend,
        "actual_expenses": forecast.actual_expenses,
        "actual_net": forecast.actual_net,
        "buffer": card.buffer,
        "per_day": card.per_day,
    }
    assert {name: figure for name, figure in withheld.items() if figure is not None} == {}
    # The income and a category the dirhams never touched keep their figures.
    assert type(summary.total_income_month).__name__ == "Money"
    assert type(food.total).__name__ == "Money"

    body = (await client.get("/api/v1/dashboard/categories")).json()
    rent_row = next(item for item in body["items"] if item["category_id"] == "cat_mn_rent")
    assert (rent_row["total"], body["total_spend"]) == (None, None)
    assert (await client.get("/api/v1/dashboard/forecast")).json()["actual_expenses"] is None


@time_machine.travel(NOW, tick=False)
async def test_the_traces_are_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session)
    base = base_currency.code
    summary = (await client.get("/api/v1/dashboard/summary")).json()
    categories = (await client.get("/api/v1/dashboard/categories")).json()
    card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    units = {
        "investments_total_trace": summary["investments_total_trace"]["currency"],
        "investments_total_trace.steps": {s["currency"] for s in summary["investments_total_trace"]["steps"]},
        "total_spend_trace": categories["total_spend_trace"]["currency"],
        "total_spend_trace.steps": {s["currency"] for s in categories["total_spend_trace"]["steps"]},
        "runway_trace.inputs": {i["unit"] for i in card["runway_trace"]["inputs"]},
        "per_day_trace": card["per_day_trace"]["unit"],
        "per_day_trace.numerator": card["per_day_trace"]["inputs"][0]["unit"],
        "monthly_burn_trace": card["monthly_burn_trace"]["unit"],
        "monthly_burn_trace.inputs": {i["unit"] for i in card["monthly_burn_trace"]["inputs"]},
    }
    assert units == {
        name: ({base} if name.endswith(("steps", "inputs")) else base) for name in units
    }
    # The investments steps add up to the total they explain, exactly.
    steps = summary["investments_total_trace"]["steps"]
    assert sum(Decimal(repr(s["result"])) for s in steps) == Decimal(repr(summary["investments_total"]))


@time_machine.travel(NOW, tick=False)
async def test_a_yen_base_has_whole_yen(client: AsyncClient, db_session: AsyncSession) -> None:
    """A base without decimals: every figure is whole yen, the daily allowance's trace says so."""
    db_session.add(AppSetting(key="BASE_CURRENCY", value="JPY"))
    await db_session.commit()
    await _ledger(db_session, quotes={"JPY": "160.25"})
    off: dict[str, list[str]] = {}
    for path in ("/api/v1/dashboard/summary?compare=yoy", "/api/v1/dashboard/categories",
                 "/api/v1/dashboard/safe-to-spend", "/api/v1/dashboard/forecast"):
        body = (await client.get(path)).json()
        assert body["base_currency"] == "JPY", path
        for field in _MONEY[path]:
            bad = [repr(v) for v in _at(body, field) if _off_the_grid(v, "JPY")]
            if bad:
                off[f"{path} {field}"] = bad
    assert off == {}
    card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert card["per_day_trace"]["result_precision"] == 0
    assert card["monthly_burn_trace"]["result_precision"] == 0
