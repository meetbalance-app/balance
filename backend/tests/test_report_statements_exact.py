"""The report builder's statements in exact money, in the installation's base (#1849, ADR-0045).

The profit and loss account and the cash-flow statement read `_gross_by_category`, which converted
every (category, currency) group and every split part to euros as a float; the statement of net
worth read `_net_worth_breakdown`, which did the same per line and added the wallets' euros to a
total in the base. Each side of a category and each line is now its currency totals in whole
minor units, each converted once into the base, and a total is its lines added. A wallet's value
is stored in the base, the figure net worth counts, and is added as it is.

THE YEN tell the rounding apart: 20 yen are 0.125 euros, which the float rounded to the even cent
(0.12) and the money core rounds half away from zero (0.13); in a dollar base they are 0.15625
dollars (0.16), where the float answered euros. Run with EUR and with USD as the base.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.manual_asset import ManualAsset
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget
from tests.conftest import BaseCurrency

pytestmark = pytest.mark.asyncio

_QUOTES = {"USD": "1.25", "JPY": "160"}
_LAST = today_local().replace(day=1) - timedelta(days=1)
_FIRST = _LAST.replace(day=1)

#: (category, amount, currency, splits): pay in euros; food in euros, yen and a split of dollars.
_BOOKINGS = (
    ("cat_rse_pay", 2000.00, "EUR", None),
    ("cat_rse_food", -100.10, "EUR", None),
    ("cat_rse_food", -20.0, "JPY", None),
    ("cat_rse_food", -0.14, "USD", [
        {"category_id": "cat_rse_food", "amount": -0.07},
        {"category_id": "cat_rse_fun", "amount": -0.07},
    ]),
)

#: Per base: Food's expense (100.10 EUR + 20 JPY + 0.07 USD; 100.29 in euros on its own fold) as a
#: line of both statements, its share of one fold (#1999): in euros the expense side's 100.34 over
#: Food's 100.281 and Fun's 0.056, so Fun takes the last cent.
_FOOD_PNL = {"EUR": 100.28, "USD": 125.36}


def _decimal(value: float) -> Decimal:
    return Decimal(repr(value))


async def _seed(db: AsyncSession) -> None:
    db.add_all(
        ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")
        for code, quote in _QUOTES.items()
    )
    db.add_all([
        Account(id="acc_rse", iban="NL00RSEA0000000001", name="Statements", balance=1899.76,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Category(id="cat_rse_pay", name="Pay RSE"),
        Category(id="cat_rse_food", name="Food RSE"),
        Category(id="cat_rse_fun", name="Fun RSE"),
    ])
    await db.flush()
    db.add_all(
        Transaction(id=f"rse_{n}", account_id="acc_rse", booking_date=_FIRST + timedelta(days=n),
                    amount=amount, currency=currency, category_id=category, splits=splits,
                    is_internal_transfer=False)
        for n, (category, amount, currency, splits) in enumerate(_BOOKINGS)
    )
    await db.commit()


async def _statement(db: AsyncSession, key: str) -> list[dict]:
    return await _dataset_for_widget(
        db=db, datasource_key=key, from_date=_FIRST, to_date=_LAST, dimensions=["line"],
        metrics=["amount"], merged_filters={"compare_to": "none"},
    )


async def test_the_profit_and_loss_converts_each_currency_total_once(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    rows = await _statement(db_session, "profit_loss")
    line = {(row["group"], row["kind"], row["label"]): row["amount"] for row in rows}
    assert line[("expense", "line", "Food RSE")] == _FOOD_PNL[base_currency.code]
    for group, total in (("income", "Total income"), ("expense", "Total expenses")):
        lines = [row["amount"] for row in rows if row["group"] == group and row["kind"] == "line"]
        assert _decimal(line[(group, "total", total)]) == sum(_decimal(v) for v in lines), group
    net = _decimal(line[("income", "total", "Total income")]) - _decimal(
        line[("expense", "total", "Total expenses")]
    )
    assert _decimal(line[("result", "total", "Net result")]) == net


async def test_the_cash_flow_statement_is_its_lines_added(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    rows = await _statement(db_session, "cashflow_statement")
    lines = [row for row in rows if row["kind"] == "line"]
    food = next(row for row in lines if row["label"] == "Food RSE")
    # Its share of the Net result (#1999): in euros Food's 100.281 takes the cent the floors leave.
    assert food["amount"] == -_FOOD_PNL[base_currency.code]
    totals = [row for row in rows if row["kind"] == "total" and row["group"] != "result"]
    for total in totals:
        members = [row["amount"] for row in lines if row["group"] == total["group"]]
        assert _decimal(total["amount"]) == sum(_decimal(v) for v in members), total["label"]
    result = next(row for row in rows if row["group"] == "result")
    assert _decimal(result["amount"]) == sum(_decimal(row["amount"]) for row in lines)


async def test_the_cash_flow_statement_nets_to_the_net_result(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """One period's net is one figure (#1999): the profit and loss folds each side once, so the
    cash-flow statement's Net cash flow is its Net result, in both columns, and the sections still
    add up to it. In euros the categories' own folds came to 1899.65 against a Net result of 1899.66."""
    await _seed(db_session)
    after = _LAST + timedelta(days=1)
    for (start, end), column in (((_FIRST, _LAST), "amount"), ((after, after + (_LAST - _FIRST)), "previous")):
        statements = {
            key: await _dataset_for_widget(
                db=db_session, datasource_key=key, from_date=start, to_date=end, dimensions=["line"],
                metrics=["amount", "previous"], merged_filters={"compare_to": "previous_period"},
            )
            for key in ("profit_loss", "cashflow_statement")
        }
        net = next(r[column] for r in statements["profit_loss"] if r["label"] == "Net result")
        cash = statements["cashflow_statement"]
        assert next(r[column] for r in cash if r["label"] == "Net cash flow") == net, column
        sections = [r[column] for r in cash if r["kind"] == "total" and r["group"] != "result"]
        assert sum(_decimal(v) for v in sections) == _decimal(net), column


async def test_the_statement_of_net_worth_puts_each_line_into_the_base_once(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    db_session.add_all([
        # A wallet's value is stored in the base, as net worth reads it (#1849): 100.00 in either.
        CryptoWallet(id="cw_rse", label="Wallet", blockchain="bitcoin", address="bc1qrse",
                     balance_native=0.001, balance_eur=100.00, is_active=True),
        ManualAsset(id="ma_rse_yen", name="Yen", kind="valuables", current_value=20.0,
                    currency="JPY", is_active=True),
    ])
    await db_session.commit()
    # The running month: its statement is today's, where a wallet has a value (RPT-6, #2825).
    today = today_local()
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="balance_statement", from_date=today.replace(day=1),
        to_date=today, dimensions=["line"], metrics=["amount"], merged_filters={"compare_to": "none"},
    )
    line = {(row["group"], row["label"]): row["amount"] for row in rows}
    expected = {"EUR": {"Crypto": 100.00, "Valuables": 0.13}, "USD": {"Crypto": 100.00, "Valuables": 0.16}}
    for label, amount in expected[base_currency.code].items():
        assert line[("asset", label)] == amount, label
    assets = [row["amount"] for row in rows if row["group"] == "asset" and row["kind"] == "line"]
    assert _decimal(line[("asset", "Total assets")]) == sum(_decimal(v) for v in assets)


def _group(
    label: str, category: str, payments: list[tuple[int, float]], monthly: float, base: str
) -> object:
    from types import SimpleNamespace

    from app.core.money import from_float
    from app.services.recurring_expenses import ExpenseFigures

    return SimpleNamespace(
        label=label, category_name=category, category_id=None, cadence="monthly",
        key_kind="merchant", key_value=label, is_fixed_cost=True, is_subscription=False,
        payments=tuple(
            (_FIRST + timedelta(days=day), from_float(amount, base)) for day, amount in payments
        ),
        first_date=_FIRST, monthly_equivalent=monthly, annual_cost=round(monthly * 12, 2),
        last_amount=payments[-1][1], occurrences=len(payments),
        # The detector's exact figures, which the report reads (#1849).
        figures=ExpenseFigures(
            average=from_float(monthly, base), last=from_float(payments[-1][1], base),
            monthly_equivalent=from_float(monthly, base),
            annual_cost=from_float(round(monthly * 12, 2), base), monthly_equivalent_year_ago=None,
        ),
    )


async def test_a_recurring_month_is_its_payments_added_exactly(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency
) -> None:
    """The month rows went out as float sums: three payments of 9.99 were 29.970000000000002 on
    the wire. A month adds its payments per currency in minor units and converts each total once;
    the dataset's total is the rows added."""
    from app.services import report_planner
    from app.services.exact_figures import json_numbers
    from app.services.report_planner import _metric_totals

    groups = [
        _group("Gym", "Sport", [(1, 9.99), (2, 9.99)], 9.99, base_currency.code),
        _group("Music", "Media", [(3, 9.99)], 0.1, base_currency.code),
        _group("News", "Media", [(4, 0.2)], 0.2, base_currency.code),
    ]

    async def _detected(*_args: object, **_kwargs: object) -> list[object]:
        return groups

    monkeypatch.setattr(report_planner, "detect_recurring_expenses", _detected)
    by_month = await _dataset_for_widget(
        db=db_session, datasource_key="fixed_costs", from_date=_FIRST, to_date=_LAST,
        dimensions=["month"], metrics=["amount"], merged_filters={},
    )
    assert [row["amount"] for row in by_month] == [30.17]
    assert json_numbers(_metric_totals(by_month, ["amount"])) == {"amount": 30.17}
    by_category = await _dataset_for_widget(
        db=db_session, datasource_key="fixed_costs", from_date=_FIRST, to_date=_LAST,
        dimensions=["category"], metrics=["monthly_equivalent"], merged_filters={},
    )
    figures = {row["category"]: row["monthly_equivalent"] for row in by_category}
    assert figures == {"Sport": 9.99, "Media": 0.3}
    assert json_numbers(_metric_totals(by_category, ["monthly_equivalent"])) == {
        "monthly_equivalent": 10.29
    }


async def test_the_previous_column_adds_up_as_well(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The column a period is compared against is its lines added too: in the American demo the
    expenses' previous total moved a cent onto the sum of its lines (#1849)."""
    await _seed(db_session)
    before = _FIRST - timedelta(days=10)
    db_session.add_all(
        Transaction(id=f"rse_prev_{n}", account_id="acc_rse", booking_date=before, amount=amount,
                    currency=currency, category_id=category, is_internal_transfer=False)
        for n, (category, amount, currency) in enumerate((
            ("cat_rse_food", -20.0, "JPY"),
            ("cat_rse_fun", -20.0, "JPY"),
            ("cat_rse_food", -0.07, "USD"),
            ("cat_rse_pay", 1000.0, "EUR"),
        ))
    )
    await db_session.commit()
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="profit_loss", from_date=_FIRST, to_date=_LAST,
        dimensions=["line"], metrics=["amount", "previous"],
        merged_filters={"compare_to": "previous_period"},
    )
    for group in ("income", "expense"):
        lines = [r["previous"] for r in rows if r["group"] == group and r["kind"] == "line"]
        total = next(r["previous"] for r in rows if r["group"] == group and r["kind"] == "total")
        assert _decimal(total) == sum(_decimal(v) for v in lines), group



@pytest.mark.parametrize(
    ("bookings", "previous"),
    [
        # Income in a currency without a rate, last period only: the category is on no line.
        ((("gift", "before", 500.0, "AED"),), {"EUR": None, "USD": None}),
        # Spend without a rate now, unmeasured, and 50 in the base last period.
        ((("gift", "now", -10.0, "AED"), ("gift", "before", -50.0, "base")),
         {"EUR": -140.0, "USD": -140.0}),
        # The same beside two lines that each spent 10.02 in the other currency last period: folded
        # once with the expense side that is 16.03 (25.05), and the cash-flow statement says so too,
        # where it added the lines' own folds, 16.04 (25.06).
        ((("gift", "now", -10.0, "AED"), ("gift", "before", -50.0, "base"),
          ("fun", "now", -100.0, "base"), ("food", "before", -10.02, "other"),
          ("fun", "before", -10.02, "other")),
         {"EUR": -156.03, "USD": -165.05}),
    ],
    ids=["withheld-before", "unmeasured-now", "unmeasured-now-converted"],
)
async def test_the_previous_net_result_holds_every_category(
    db_session: AsyncSession,
    base_currency: BaseCurrency,
    bookings: tuple[tuple[str, str, float, str], ...],
    previous: dict[str, float | None],
) -> None:
    """The previous column's Net result is every category's, as the cash-flow statement's Net cash
    flow beside it is (#1999). Taken as the two printed sides' previous totals, it left out a
    category put on no line, so a withheld income came out as -90, and a category unmeasured this
    period, so its 50 went missing (-90 against -140). Food spent 100 now and 90 before, in the
    base."""
    base = base_currency.code
    currency = {"base": base, "other": "USD" if base == "EUR" else "EUR", "AED": "AED"}
    when = {"now": _FIRST, "before": _FIRST - timedelta(days=10)}
    db_session.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"))
    db_session.add_all([
        Account(id="acc_rse", iban="NL00RSEA0000000001", name="Statements", balance=0.0,
                currency=base, is_active=True, is_manual=False, is_own_account=True),
        *(Category(id=f"cat_rse_{name}", name=f"{name.title()} RSE") for name in ("food", "fun", "gift")),
    ])
    await db_session.flush()
    db_session.add_all(
        Transaction(id=f"rse_net_{n}", account_id="acc_rse", booking_date=when[day], amount=amount,
                    currency=currency[code], category_id=f"cat_rse_{name}", is_internal_transfer=False)
        for n, (name, day, amount, code) in enumerate(
            (("food", "now", -100.0, "base"), ("food", "before", -90.0, "base"), *bookings)
        )
    )
    await db_session.commit()

    net = {}
    for key, label in (("profit_loss", "Net result"), ("cashflow_statement", "Net cash flow")):
        rows = await _dataset_for_widget(
            db=db_session, datasource_key=key, from_date=_FIRST, to_date=_LAST, dimensions=["line"],
            metrics=["amount", "previous"], merged_filters={"compare_to": "previous_period"},
        )
        net[key] = next(r["previous"] for r in rows if r["label"] == label)
    assert net == dict.fromkeys(net, previous[base])
