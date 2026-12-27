"""The report planner's transaction datasets, exact and in the installation's base (#1849, #1811).

`_grouped_transaction_dataset`, the merchants, the transfers to savings, the formula's variables, the
holdings and an envelope's actual sum per currency over the `amount_minor` twins, a split part read onto its currency's grid, and
convert each currency's total into the base once (`money_agg`). A row shows its own fold; a whole-dataset total (`_metric_totals`) merges the rows'
currency totals and folds them once, so it is not the sum of the rounded rows (what `allocate`
would change: the parts would add up to the total). Run with EUR and with USD as the base.

THE YEN tell the rounding apart: 20 yen are 0.125 euros, which the float fold rounded half to even
(0.12) and the money core rounds half away from zero (0.13); 10 yen are 0.0625 euros (0.06) in a
row of their own.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget, _forget_unrounded, _metric_totals

pytestmark = pytest.mark.asyncio

_QUOTES = {"USD": "1.25", "JPY": "160"}

_LAST = today_local().replace(day=1) - timedelta(days=1)
_SECOND = _LAST.replace(day=1)
_FIRST = (_SECOND - timedelta(days=1)).replace(day=1)

#: (day, amount, currency, splits) of every booking.
_BOOKINGS = (
    (_FIRST, 100.0, "EUR", None),
    (_FIRST, 10.0, "JPY", None),
    (_FIRST, -50.10, "USD", None),
    (_SECOND, 10.0, "JPY", None),
    (_SECOND, -20.0, "JPY", None),
)

_TREND = {
    "EUR": {
        _FIRST: {"income": "100.06", "expense": "40.08", "net": "59.98"},
        _SECOND: {"income": "0.06", "expense": "0.13", "net": "-0.06"},
        "total": {"income": "100.13", "expense": "40.21", "net": "59.92"},
    },
    "USD": {
        _FIRST: {"income": "125.08", "expense": "50.10", "net": "74.98"},
        _SECOND: {"income": "0.08", "expense": "0.16", "net": "-0.08"},
        "total": {"income": "125.16", "expense": "50.26", "net": "74.90"},
    },
}

#: A USD booking of -30.00 split 10.01 / 19.99, beside a -5.00 EUR booking in the first category.
_CATEGORIES = {
    "EUR": {"cat_rpp_a": ("13.01", 2), "cat_rpp_b": ("15.99", 1), "total": "29.00"},
    "USD": {"cat_rpp_a": ("16.26", 2), "cat_rpp_b": ("19.99", 1), "total": "36.25"},
}


async def _seed(db: AsyncSession) -> None:
    db.add_all(
        ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")
        for code, quote in _QUOTES.items()
    )
    db.add_all([
        Account(
            id="acc_rpp", iban="NL00RPPA0000000001", name="Report parity", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        ),
        Category(id="cat_rpp_a", name="Parity A"),
        Category(id="cat_rpp_b", name="Parity B"),
    ])
    await db.flush()


def _exact(value: object) -> Decimal:
    """A cell's number, or a total's `Money` (#1849)."""
    if isinstance(value, Money):
        return value.amount
    assert isinstance(value, float), value
    return Decimal(repr(value))


async def test_the_trend_folds_each_currency_once_per_row_and_per_total(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed(db_session)
    db_session.add_all(
        Transaction(
            id=f"rpp_{n}", account_id="acc_rpp", booking_date=day, amount=amount,
            currency=currency, is_internal_transfer=False,
        )
        for n, (day, amount, currency, _) in enumerate(_BOOKINGS)
    )
    await db_session.commit()

    metrics = ["income", "expense", "net"]
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="income_vs_expense_trend", from_date=_FIRST,
        to_date=_LAST, dimensions=["month"], metrics=metrics, merged_filters={},
    )
    expected = _TREND[base_currency]
    for row in rows:
        month = _FIRST if row["month"] == _FIRST.strftime("%Y-%m") else _SECOND
        assert {m: _exact(row[m]) for m in metrics} == {
            m: Decimal(v) for m, v in expected[month].items()
        }, row["month"]
    totals = _metric_totals(rows, metrics)
    _forget_unrounded(rows)
    assert {m: _exact(totals[m]) for m in metrics} == {
        m: Decimal(v) for m, v in expected["total"].items()
    }
    # The formula's variables are the period's totals, its net a subtraction that never rounds.
    (formula,) = await _dataset_for_widget(
        db=db_session, datasource_key="formula", from_date=_FIRST, to_date=_LAST,
        dimensions=["line"], metrics=["value"], merged_filters={"formula": "net"},
    )
    assert {m: _exact(formula[m]) for m in metrics} == {
        m: Decimal(v) for m, v in expected["total"].items()
    }


async def test_a_split_part_is_read_in_minor_units_under_its_own_category(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed(db_session)
    db_session.add_all([
        Transaction(
            id="rpp_split", account_id="acc_rpp", booking_date=_SECOND, amount=-30.0,
            currency="USD", is_internal_transfer=False, category_id="cat_rpp_a",
            splits=[
                {"category_id": "cat_rpp_a", "amount": -10.01},
                {"category_id": "cat_rpp_b", "amount": -19.99},
            ],
        ),
        Transaction(
            id="rpp_eur", account_id="acc_rpp", booking_date=_SECOND, amount=-5.0,
            currency="EUR", is_internal_transfer=False, category_id="cat_rpp_a",
        ),
    ])
    await db_session.commit()

    metrics = ["expense", "transaction_count"]
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="top_categories_by_spend", from_date=_SECOND,
        to_date=_LAST, dimensions=["category"], metrics=metrics, merged_filters={},
    )
    expected = _CATEGORIES[base_currency]
    measured = {
        row["category_id"]: (_exact(row["expense"]), row["transaction_count"])
        for row in rows
        if row["category_id"] in ("cat_rpp_a", "cat_rpp_b")
    }
    assert measured == {
        key: (Decimal(expected[key][0]), expected[key][1]) for key in ("cat_rpp_a", "cat_rpp_b")
    }
    assert _exact(_metric_totals(rows, metrics)["expense"]) == Decimal(expected["total"])


_MERCHANT_SHOP = {"EUR": "40.21", "USD": "50.26"}


async def test_a_merchant_is_summed_per_currency_and_a_rateless_one_is_withheld_whole(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed(db_session)
    db_session.add_all(
        Transaction(
            id=f"rpp_m{n}", account_id="acc_rpp", booking_date=_SECOND, amount=amount,
            currency=currency, is_internal_transfer=False, counterparty_name=name,
        )
        for n, (name, amount, currency) in enumerate(
            (("Shop", -50.10, "USD"), ("Shop", -20.0, "JPY"), ("Kiosk", -3.0, "SEK"))
        )
    )
    await db_session.commit()

    metrics = ["amount", "income", "expense", "net"]
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="top_merchants", from_date=_SECOND, to_date=_LAST,
        dimensions=["merchant"], metrics=metrics, merged_filters={},
    )
    by_name = {row["merchant"]: row for row in rows}
    shop = Decimal(_MERCHANT_SHOP[base_currency])
    assert {m: _exact(by_name["Shop"][m]) for m in metrics} == {
        "amount": shop, "income": Decimal("0.0"), "expense": shop, "net": -shop,
    }
    assert {m: by_name["Kiosk"][m] for m in metrics} == dict.fromkeys(metrics)
    assert "amount" not in _metric_totals(rows, metrics)


_SAVINGS = {"EUR": "0.13", "USD": "0.16"}


async def test_the_transfer_to_savings_is_its_currency_total_converted_once(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed(db_session)
    db_session.add(
        Account(
            id="acc_rpp_sav", iban="NL00RPPA0000000002", name="Parity savings", balance=0.0,
            currency="EUR", is_active=True, is_manual=True, is_own_account=True,
            manual_account_kind="savings",
        )
    )
    await db_session.flush()
    for n in range(2):
        db_session.add_all([
            Transaction(
                id=f"rpp_out{n}", account_id="acc_rpp", booking_date=_SECOND, amount=-10.0,
                currency="JPY", is_internal_transfer=True, matched_transfer_id=f"rpp_in{n}",
            ),
            Transaction(
                id=f"rpp_in{n}", account_id="acc_rpp_sav", booking_date=_SECOND, amount=10.0,
                currency="JPY", is_internal_transfer=True, matched_transfer_id=f"rpp_out{n}",
            ),
        ])
    await db_session.commit()

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="money_flow", from_date=_SECOND, to_date=_LAST,
        dimensions=["source", "target"], metrics=["amount"], merged_filters={},
    )
    (saved,) = [row["amount"] for row in rows if row["target"] == "Savings"]
    assert _exact(saved) == Decimal(_SAVINGS[base_currency])


_HOLDINGS = {"EUR": "0.13", "USD": "0.16"}


async def test_holdings_of_one_kind_are_their_currency_total_converted_once(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed(db_session)
    valued = datetime.combine(_SECOND, datetime.min.time())
    db_session.add_all(
        Investment(
            id=f"inv_rpp_{n}", name=f"Parity fund {n}", kind="etf", currency="JPY",
            current_value=10.0, last_valued=valued, is_active=True,
        )
        for n in range(2)
    )
    await db_session.commit()

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="investment_value_history", from_date=_SECOND,
        to_date=_LAST, dimensions=["investment_kind"], metrics=["value_eur", "position_count"],
        merged_filters={},
    )
    assert [(_exact(row["value_eur"]), row["position_count"]) for row in rows] == [
        (Decimal(_HOLDINGS[base_currency]), 2)
    ]


async def test_an_envelopes_actual_is_its_currency_total_converted_once(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed(db_session)
    db_session.add_all(
        Transaction(
            id=f"rpp_env{n}", account_id="acc_rpp", booking_date=_SECOND, amount=amount,
            currency="JPY", is_internal_transfer=False, category_id="cat_rpp_a",
        )
        for n, amount in enumerate((-10.0, -10.0, 5.0))
    )
    await db_session.commit()

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="budget_vs_actual_envelope", from_date=_SECOND,
        to_date=_LAST, dimensions=["category"], metrics=["actual", "transaction_count"],
        merged_filters={},
    )
    (row,) = [row for row in rows if row["category_id"] == "cat_rpp_a"]
    # Two: the 5.0 coming in is not in the actual, nor among the rows the drilldown lists (DRL-5).
    assert (_exact(row["actual"]), row["transaction_count"]) == (Decimal(_SAVINGS[base_currency]), 2)
