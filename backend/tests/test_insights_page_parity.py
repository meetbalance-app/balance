"""The Insights page's month in exact money, in the installation's base: parity with the float page
(#1849, #1811).

`insights_page.build_month` reads every amount as `Money` in the base since #1849 (ADR-0045): the
months' income and spending and every category's months from money_agg's exact functions, each
currency's total converted once; sums and differences exact; a normal the exact mean rounded once.
The answer carries each figure as the float it has always sent.

This file holds the page, through its endpoint, to the float page as it stood before #1849: the
same months money_agg folds (`grouped_in_base`, `category_totals_in_base_by_month`, read as the
floats the page added) and the frozen float rules of
`test_insights_parity.py`, to the cent as `money_parity` records a float, on a ledger of two
currencies, with EUR and with USD as the base. The findings are the float rules' findings. A
normal may part from the float one only where its exact mean lies on half a minor unit
(`test_insights_parity.py` names why); this ledger holds none. The two demo households' Insights
month was measured equal to the cent before and after outside the suite (`money_parity.py`).
"""
from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from datetime import date
from typing import Any, TypeVar

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import exact_figures, money_agg
from app.services.insights import month_shift
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency
from tests.test_insights_parity import (
    _f_band,
    _f_furthest,
    _f_normal,
    _f_streak,
    _minor_units_of_float,
)

_K = TypeVar("_K")


def _ns(figures: Mapping[_K, Money | None]) -> dict[_K, float]:
    """`money_agg`'s exact figures as the floats the old page added; NaN where withheld."""
    return {key: math.nan if figure is None else float(figure.amount) for key, figure in figures.items()}


def _nss(by_month: Mapping[str, Mapping[_K, Money | None]]) -> dict[str, dict[_K, float]]:
    return {month: _ns(figures) for month, figures in by_month.items()}


pytestmark = pytest.mark.asyncio

NOW = "2026-09-30 12:00:00"
_FIRST = "2025-07"
_ids = itertools.count()

#: Per category, a month's payments as (amount, currency), from July 2025 through September 2026:
#: a level with a spread, a month without spending, a rise into a streak, and US dollars beside
#: euros in the same months.
_SPEND: dict[str, list[list[tuple[float, str]]]] = {
    "cat_groceries": [
        [(312.45, "EUR"), (20.10, "USD")], [(298.10, "EUR")], [(305.99, "EUR"), (12.34, "USD")],
        [(287.50, "EUR")], [(331.20, "EUR")], [(299.99, "EUR"), (7.77, "USD")], [(310.00, "EUR")],
        [(295.45, "EUR")], [(301.30, "EUR"), (15.01, "USD")], [(322.22, "EUR")], [(289.90, "EUR")],
        [(318.75, "EUR")], [(304.40, "EUR")], [(299.95, "EUR")], [(455.55, "EUR"), (33.33, "USD")],
    ],
    "cat_dining": [
        [(80.00, "EUR")], [(95.50, "USD")], [(72.25, "EUR")], [], [(88.80, "EUR")], [(91.15, "EUR")],
        [(79.99, "USD")], [(84.40, "EUR")], [(77.70, "EUR")], [(93.93, "EUR")], [(81.18, "EUR")],
        [(86.86, "EUR")], [(90.09, "EUR")], [(88.88, "USD")], [(12.50, "EUR")],
    ],
    "cat_transport": [
        [(60.00, "EUR")], [(61.10, "EUR")], [(59.90, "EUR")], [(60.60, "EUR")], [(62.20, "EUR")],
        [(58.80, "EUR")], [(60.05, "EUR")], [(61.61, "EUR")], [(59.59, "EUR")], [(60.06, "EUR")],
        [(61.01, "EUR")], [(95.00, "EUR")], [(98.25, "USD")], [(101.10, "EUR")], [(104.40, "EUR")],
    ],
}
#: A salary a month, in euros, and once in dollars.
_INCOME: list[list[tuple[float, str]]] = [
    [(2500.00, "EUR")] for _ in range(14)
] + [[(2500.00, "EUR"), (150.00, "USD")]]


async def _seed(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(Account(id="acc_ipp", iban="NL00INPP0000000001", name="Current", balance=1500.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    rows: list[Transaction] = []
    for k in range(15):
        month = month_shift(_FIRST, k)
        payments = [(cid, -a, c) for cid, months in _SPEND.items() for a, c in months[k]]
        payments += [(None, a, c) for a, c in _INCOME[k]]
        for n, (cid, amount, currency) in enumerate(payments):
            rows.append(Transaction(
                id=f"txn_ipp_{next(_ids)}", account_id="acc_ipp",
                booking_date=date(int(month[:4]), int(month[5:7]), 1 + n),
                amount=amount, currency=currency, category_id=cid,
            ))
    db.add_all(rows)
    await db.commit()


async def _float_page(db: AsyncSession, shown: str) -> dict[str, Any]:
    """The page's figures as the float page computed them before #1849, over this ledger: the
    float boundary of money_agg in the base, and the frozen float rules. A month's categories are
    its spend spread over them (V8, `spread=True`), as the page reads them since that decision."""
    conversion = await exact_figures.conversion(db)
    window = [Transaction.booking_date >= date(2025, 7, 1), Transaction.account_id == "acc_ipp"]
    label = func.strftime("%Y-%m", Transaction.booking_date)
    income = _ns(await money_agg.grouped_in_base(
        db, label, Transaction.amount, [*window, Transaction.amount > 0], *conversion
    ))
    spent = _ns(await money_agg.grouped_in_base(
        db, label, func.abs(Transaction.amount), [*window, Transaction.amount < 0], *conversion
    ))
    by_month = _nss(await money_agg.category_totals_in_base_by_month(
        db, [*window, Transaction.amount < 0], *conversion, absolute=True, spread=True
    ))
    months = [month_shift(_FIRST, k) for k in range(15)]
    series = {cid: {m: by_month.get(m, {}).get(cid, 0.0) for m in months} for cid in _SPEND}
    return {"income": income, "spent": spent, "series": series, "months": months}


@pytest.mark.parametrize("shown", ["2026-09", "2026-06"])
@time_machine.travel(NOW, tick=False)
async def test_the_exact_page_agrees_with_the_float_page_to_the_cent(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency, shown: str
) -> None:
    await _seed(db_session)
    resp = await client.get("/api/v1/insights/month", params={"m": shown})
    assert resp.status_code == 200, resp.text
    page = resp.json()
    old = await _float_page(db_session, shown)
    base = base_currency.code

    def cents(value: float | None) -> int | None:
        return None if value is None else _minor_units_of_float(value, base)

    assert page["month"] == shown
    assert cents(page["figures"]["spent"]) == cents(old["spent"][shown])
    assert cents(page["figures"]["income"]) == cents(old["income"][shown])
    assert cents(page["figures"]["over"]) == cents(old["income"][shown] - old["spent"][shown])
    for point in page["cashflow"]:
        m = point["month"]
        assert cents(point["income"]) == cents(old["income"].get(m, 0.0)), m
        assert cents(point["spent"]) == cents(old["spent"].get(m, 0.0)), m
        assert cents(point["over"]) == cents(old["income"].get(m, 0.0) - old["spent"].get(m, 0.0)), m
    by_id = {category["id"]: category for category in page["categories"]}
    assert sorted(by_id) == sorted(_SPEND)
    for cid, series in old["series"].items():
        category = by_id[cid]
        assert [cents(v) for v in category["values"]] == [cents(series[m]) for m in old["months"]]
        assert cents(category["value"]) == cents(series[shown])
        assert cents(category["normal"]) == cents(_f_normal(series, shown))
        band = _f_band(series, shown)
        assert band is not None
        assert [cents(edge) for edge in category["band"]] == [cents(edge) for edge in band]
        normal = _f_normal(series, shown)
        assert normal is not None
        assert category["delta_pct"]["norm"] == pytest.approx(
            (series[shown] - normal) / normal * 100, rel=1e-9
        )
    # The decisions: 01, 02 and 03 name the categories the float rules named.
    above = _f_furthest(old["series"], shown, 1.0)
    below = _f_furthest(old["series"], shown, -1.0)
    streak = _f_streak(old["series"], shown, exclude=above["category_id"] if above else None)
    expected = [
        (number, finding["category_id"])
        for number, finding in ((1, above), (2, below), (3, streak))
        if finding is not None
    ]
    found = [(f["number"], f["category_id"]) for f in page["findings"]]
    assert found[: len(expected)] == expected
    for finding in page["findings"]:
        if finding["number"] in (1, 2):
            source = above if finding["number"] == 1 else below
            assert source is not None
            assert cents(finding["difference"]) == cents(source["difference"])
            assert finding["pct"] == pytest.approx(source["pct"], rel=1e-9)


@time_machine.travel(NOW, tick=False)
async def test_the_page_states_its_figures_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A month of 2,500.00 euros and 150.00 dollars of income: in the euro base 2,620.00 (the
    dollars converted once at 1.25 a euro), in the dollar base 3,275.00."""
    await _seed(db_session)
    resp = await client.get("/api/v1/insights/month", params={"m": "2026-09"})
    assert resp.status_code == 200, resp.text
    income = resp.json()["figures"]["income"]
    assert income == {"EUR": 2620.00, "USD": 3275.00}[base_currency.code]


@time_machine.travel(NOW, tick=False)
async def test_a_months_categories_add_up_to_its_spend(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """V8 (the owner's decision of 1 October 2026): the month's spend, each currency's total
    converted once, is spread over its categories by the largest-remainder method, so they add up
    to it to the cent; each category stays within one minor unit of its own currency totals
    converted on their own. This ledger's spend is all filed under the three categories."""
    await _seed(db_session)
    resp = await client.get("/api/v1/insights/month", params={"m": "2026-09"})
    assert resp.status_code == 200, resp.text
    page = resp.json()
    base = base_currency.code
    conversion = await exact_figures.conversion(db_session)
    window = [Transaction.booking_date >= date(2025, 7, 1), Transaction.account_id == "acc_ipp"]
    own = _nss(await money_agg.category_totals_in_base_by_month(
        db_session, [*window, Transaction.amount < 0], *conversion, absolute=True
    ))
    spent = {point["month"]: point["spent"] for point in page["cashflow"]}
    moved = 0
    for k, month in enumerate(page["months"]):
        values = [category["values"][k] for category in page["categories"]]
        if month in spent:
            assert sum(_minor_units_of_float(v, base) for v in values) == _minor_units_of_float(
                spent[month], base
            ), month
        for category in page["categories"]:
            alone = own.get(month, {}).get(category["id"], 0.0)
            gap = _minor_units_of_float(category["values"][k], base) - _minor_units_of_float(
                alone, base
            )
            assert abs(gap) <= 1, (month, category["id"])
            moved += abs(gap)
    # The dollar months move a cent somewhere in one base or the other.
    assert moved > 0 or base == "EUR"
