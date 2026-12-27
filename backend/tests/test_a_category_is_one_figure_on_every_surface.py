"""#1999 — a category's spend is one figure: the month's spend spread over its categories, wherever it
is printed.

V8 (the owner's decision of 1 October 2026) spreads a period's spend, each currency's total
converted once, over its categories by the largest-remainder method, so the lines add up to it. The
dashboard's category card and Insights printed that; the years table, the copilot, the digest and
the trend pill folded each category on its own, so with a foreign currency the same category in the
same month was a minor unit apart between them.

The ledger: a parent with three subcategories, the parent paying 20.00 in the base and each
subcategory 10.01 in the other currency, in August 2026. Base EUR (USD quote 1.25): each
subcategory is 8.008 euros, its own fold 8.01, and the month's 44.02 spread gives 20.00, 8.01,
8.01 and 8.00. Base USD: each is 12.5125 dollars, its own fold 12.51, and the month's 57.54 spread
gives 20.00, 12.52, 12.51 and 12.51.
"""
from __future__ import annotations

import itertools
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import _cashflow_excluded_category_ids
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import alerts, assistant, copilot_digest, exact_figures
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

NOW = "2026-09-15 12:00:00"
_ids = itertools.count()
PARENT, CHILDREN = "cat_fold_p", ("cat_fold_a", "cat_fold_b", "cat_fold_c")
AUGUST = (date(2026, 8, 1), date(2026, 8, 31))
#: What the month's spread gives each category, per base.
SPREAD = {
    "EUR": {PARENT: "20.00", "cat_fold_a": "8.01", "cat_fold_b": "8.01", "cat_fold_c": "8.00"},
    "USD": {PARENT: "20.00", "cat_fold_a": "12.52", "cat_fold_b": "12.51", "cat_fold_c": "12.51"},
}


def _row(day: date, amount: float, currency: str, category_id: str) -> Transaction:
    return Transaction(
        id=f"txn_fold_{next(_ids)}", account_id="acc_fold", booking_date=day, amount=amount,
        currency=currency, category_id=category_id,
    )


async def _ledger(db: AsyncSession, base: str, *extra: Transaction) -> str:
    """The family and its August; the other currency, which the subcategories pay in."""
    other = "USD" if base == "EUR" else "EUR"
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(Account(id="acc_fold", iban="NL00FOLD0000000001", name="Current", balance=0.0,
                   currency=base, is_active=True, is_manual=False))
    db.add(Category(id=PARENT, name="Fold family", color="#71717a"))
    await db.flush()
    db.add_all(
        Category(id=cid, name=f"Fold {cid[-1]}", color="#71717a", parent_id=PARENT) for cid in CHILDREN
    )
    await db.flush()
    db.add_all([
        _row(AUGUST[0], -20.0, base, PARENT),
        *(_row(AUGUST[0], -10.01, other, cid) for cid in CHILDREN),
        *extra,
    ])
    await db.commit()
    return other


def _amounts(figures: dict[Any, Any]) -> dict[Any, str]:
    return {key: None if value is None else f"{Decimal(str(value)):.2f}" for key, value in figures.items()}


@time_machine.travel(NOW, tick=False)
async def test_the_years_table_says_what_insights_says_for_a_family_of_four(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session, base_currency.code)

    page = (await client.get("/api/v1/insights/month", params={"m": "2026-08"})).json()
    at = page["months"].index("2026-08")
    insights = {c["id"]: c["values"][at] for c in page["categories"]}
    table = (await client.get("/api/v1/insights/years", params={"lens": "month", "end": 2026})).json()
    years = {
        row["id"]: row["cells"][table["columns"].index(8)]["shown"] for row in table["all_rows"]
    }

    family = (PARENT, *CHILDREN)
    assert _amounts({cid: insights[cid] for cid in family}) == SPREAD[base_currency.code]
    assert _amounts({cid: years[cid] for cid in family}) == SPREAD[base_currency.code]
    # The year lens is its months added: the same figures again.
    by_year = (await client.get("/api/v1/insights/years", params={"lens": "year"})).json()
    year = {row["id"]: row["cells"][by_year["columns"].index(2026)]["shown"] for row in by_year["all_rows"]}
    assert _amounts({cid: year[cid] for cid in family}) == SPREAD[base_currency.code]


@time_machine.travel(NOW, tick=False)
async def test_the_copilot_and_the_digest_read_the_card(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session, base_currency.code)
    card = (await client.get(
        "/api/v1/dashboard/categories",
        params={"from_date": AUGUST[0].isoformat(), "to_date": AUGUST[1].isoformat()},
    )).json()
    on_card = {item["category_id"]: item["total"] for item in card["items"]}
    assert _amounts({cid: on_card[cid] for cid in (PARENT, *CHILDREN)}) == SPREAD[base_currency.code]

    conversion = await exact_figures.conversion(db_session)
    filters = await assistant._cashflow_filters(db_session)
    excluded = await _cashflow_excluded_category_ids(db_session)
    period = [Transaction.booking_date >= AUGUST[0], Transaction.booking_date <= AUGUST[1]]
    copilot = await assistant._category_spend_in_base(
        db_session, [*period, *filters], conversion, excluded_category_ids=excluded
    )
    assert _amounts({cid: copilot[cid].amount for cid in (PARENT, *CHILDREN)}) == SPREAD[base_currency.code]
    # The family is its branch folded once, here the month: the card's four lines added.
    branch = await assistant._branch_spend(
        db_session, PARENT, [*period, *filters], conversion, excluded_category_ids=excluded
    )
    assert branch is not None
    assert branch.amount == sum(Decimal(v) for v in SPREAD[base_currency.code].values())

    digest = await copilot_digest._category_totals(
        db_session, filters, *AUGUST, excluded_category_ids=excluded
    )
    assert _amounts({cid: digest[cid][1].amount for cid in (PARENT, *CHILDREN)}) == SPREAD[
        base_currency.code
    ]


@time_machine.travel(NOW, tick=False)
async def test_the_trend_pill_says_what_insights_says_for_the_running_month(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Three quiet months and a dear September: the pill names the month's figure, the spread one."""
    base = base_currency.code
    other = "USD" if base == "EUR" else "EUR"
    quiet = [
        _row(date(2026, m, 1), -1.0, base, cid) for m in (6, 7) for cid in (PARENT, *CHILDREN)
    ]
    september = [_row(date(2026, 9, 1), -20.0, base, PARENT)] + [
        _row(date(2026, 9, 1), -10.01, other, cid) for cid in CHILDREN
    ]
    await _ledger(db_session, base, *quiet, *september)

    page = (await client.get("/api/v1/insights/month")).json()
    at = page["months"].index("2026-09")
    insights = {c["id"]: c["values"][at] for c in page["categories"]}
    assert _amounts({cid: insights[cid] for cid in (PARENT, *CHILDREN)}) == SPREAD[base]

    pills = (await client.get("/api/v1/dashboard/insights")).json()
    named = {
        p["params"]["category_id"]: p["params"]["current"]
        for p in pills
        if p["type"] == "avg_deviation"
    }
    assert named, pills
    for cid, current in named.items():
        assert _amounts({cid: current}) == {cid: SPREAD[base][cid]}


async def _budget_the_family(db: AsyncSession) -> None:
    """A budget on the parent: its envelope is the whole branch, the three subcategories in it."""
    await db.execute(update(Category).where(Category.id == PARENT).values(monthly_budget=100.0))
    await db.commit()


@time_machine.travel(NOW, tick=False)
async def test_the_envelope_folds_its_branch_once(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The envelope is its branch, and a branch is one figure: each currency's total over the four
    converted once (ADR-0045 rule 4). The board, its alert and the copilot's reads of the board added
    each category's own fold, 20.00 + 3 x 8.01 = 44.03 (57.53 in dollars), while the family folded
    once is 44.02 (57.54), the card's four lines added and the copilot's branch."""
    await _ledger(db_session, base_currency.code)
    await _budget_the_family(db_session)
    family = f"{sum(Decimal(v) for v in SPREAD[base_currency.code].values()):.2f}"

    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-08"})).json()
    rows, _ = await alerts._load_budget_spend(db_session, AUGUST[1])
    conversion = await exact_figures.conversion(db_session)
    filters = await assistant._cashflow_filters(db_session)
    excluded = await _cashflow_excluded_category_ids(db_session)
    period = [Transaction.booking_date >= AUGUST[0], Transaction.booking_date <= AUGUST[1]]
    branch = await assistant._branch_spend(
        db_session, PARENT, [*period, *filters], conversion, excluded_category_ids=excluded
    )
    named = await assistant._board_spend(db_session, PARENT, *AUGUST, conversion)
    by_month = await assistant._board_spend_by_month(db_session, PARENT, *AUGUST, conversion)
    assert branch is not None and named is not None

    figures = {
        "board": next(i["spent_amount"] for i in board["items"] if i["category_id"] == PARENT),
        "alert": next(r.spent_full for r in rows if r.category_id == PARENT),
        "copilot's branch": branch.amount,
        "copilot's board": named.amount,
        "copilot's month": by_month["2026-08"],
    }
    assert _amounts({k: getattr(v, "amount", v) for k, v in figures.items()}) == dict.fromkeys(
        figures, family
    )


@time_machine.travel(NOW, tick=False)
async def test_what_came_back_is_the_branch_folded_once(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Each subcategory got its 10.01 back: what came back into the envelope is the branch's
    inflows folded once, 30.03 converted once (24.02 euros, 37.54 dollars), not three own folds
    (24.03, 37.53); the spend nets to the parent's 20.00 in the base."""
    base = base_currency.code
    other = "USD" if base == "EUR" else "EUR"
    await _ledger(db_session, base, *(_row(date(2026, 8, 2), 10.01, other, cid) for cid in CHILDREN))
    await _budget_the_family(db_session)

    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-08"})).json()
    envelope = next(i for i in board["items"] if i["category_id"] == PARENT)

    assert _amounts({k: envelope[k] for k in ("spent_amount", "refunded_amount")}) == {
        "spent_amount": "20.00",
        "refunded_amount": {"EUR": "24.02", "USD": "37.54"}[base],
    }
