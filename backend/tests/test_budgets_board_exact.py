"""The budgets board's totals in exact money, in the installation's base (#1849, ADR-0045).

The board's lines come from the services #1849 converted (the walk, the targets, the refunds), as
floats that are each an exact figure; its total lines added those floats and rounded the sum to the
cent again. They are now the exact sums of the lines as printed (`exact_figures`), and a stored
figure is its whole-minor-unit twin. On the data the board holds, every line is on the grid, so
each total is the float total to the cent: the parity below, with EUR and with USD as the base.

The one cent that moves: a move of 2.675. The two envelopes store it by the one rule as 2.68
(`budget_envelopes.stored_amount`); the answer said `round(2.675, 2)`, which is 2.67, beside them.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import exact_figures
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

_MONTH = "2026-08"
_FIRST = date(2026, 8, 1)

#: Spending on three budgeted categories in two currencies, with cents a float sum carries badly.
_BOOKINGS = (
    ("cat_bx_food", -12.34, "EUR"),
    ("cat_bx_food", -0.1, "EUR"),
    ("cat_bx_food", -0.2, "EUR"),
    ("cat_bx_food", -45.67, "USD"),
    ("cat_bx_home", -999.99, "EUR"),
    ("cat_bx_home", -100.01, "USD"),
    ("cat_bx_fun", -333.33, "EUR"),
    ("cat_bx_fun", 0.03, "USD"),
)


def _minor(value: float | None) -> int | None:
    """A float figure in whole cents, as `money_parity` records it (its shortest decimal)."""
    if value is None:
        return None
    return int((Decimal(repr(value)) * 100).to_integral_value())


async def _seed(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add_all(
        [
            Category(id="cat_bx_food", name="Food", color="#71717a", monthly_budget=300.1),
            Category(id="cat_bx_home", name="Home", color="#71717a", monthly_budget=1200.2),
            Category(id="cat_bx_fun", name="Fun", color="#71717a", monthly_budget=0.3,
                     target_type="monthly", target_amount=500.07),
            Account(
                id="acc_bx", iban="NL00BXAC0000000001", name="Board exact", balance=4321.09,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
        ]
    )
    await db.flush()
    db.add_all(
        Transaction(
            id=f"bx_{n}", account_id="acc_bx", booking_date=_FIRST + timedelta(days=n % 27),
            amount=amount, currency=currency, category_id=category, is_internal_transfer=False,
        )
        for n, (category, amount, currency) in enumerate(_BOOKINGS)
    )
    await db.commit()


@pytest.mark.asyncio
async def test_the_board_totals_are_the_sums_of_its_lines_to_the_cent(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert resp.status_code == 200, resp.text
    board = resp.json()
    items = board["items"]
    assert {i["category_id"] for i in items} >= {"cat_bx_food", "cat_bx_home", "cat_bx_fun"}

    def lines(field: str) -> list[float]:
        return [item[field] for item in items]

    for total, field in (
        ("total_budgeted", "budgeted_amount"),
        ("total_spent", "spent_amount"),
        ("total_available", "available_amount"),
        ("total_to_target", "target_needed"),
    ):
        # The exact sum of the lines as printed, and the float total as it was, to the cent.
        assert _minor(board[total]) == sum(_minor(v) for v in lines(field)), total
        assert _minor(board[total]) == _minor(round(sum(lines(field)), 2)), total
    overspent = [-v for v in lines("available_amount") if v < 0]
    assert overspent, "an envelope is in the red"
    assert _minor(board["total_overspent"]) == sum(_minor(v) for v in overspent)
    # The stored assignment is the row's twin, on the grid.
    for item in items:
        assert _minor(item["budgeted_amount"]) == _minor(round(item["budgeted_amount"], 2))
    fun = next(i for i in items if i["category_id"] == "cat_bx_fun")
    assert fun["target_amount"] == 500.07


@pytest.mark.asyncio
async def test_the_close_preview_totals_are_the_sums_of_its_lines(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    # The preview reads the stored envelopes: an assignment on each stores them.
    for category, amount in (("cat_bx_food", 10.01), ("cat_bx_home", 0.07), ("cat_bx_fun", 5.55)):
        allocated = await client.post(
            "/api/v1/budgets/envelopes/allocate",
            json={"month_key": _MONTH, "category_id": category, "amount": amount},
        )
        assert allocated.status_code == 200, allocated.text
    resp = await client.get(
        "/api/v1/budgets/envelopes/close-preview", params={"month_key": _MONTH}
    )
    assert resp.status_code == 200, resp.text
    preview = resp.json()
    assert preview["items"]
    for total, field in (
        ("total_rollover_out", "rollover_out"),
        ("total_pre_close_balance", "pre_close_balance"),
    ):
        values = [item[field] for item in preview["items"]]
        assert _minor(preview[total]) == sum(_minor(v) for v in values), total
        assert _minor(preview[total]) == _minor(round(sum(values), 2)), total


@pytest.mark.asyncio
async def test_a_move_answers_the_amount_the_envelopes_stored(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    before = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    start = {i["category_id"]: i["budgeted_amount"] for i in before.json()["items"]}

    moved = await client.post(
        "/api/v1/budgets/envelopes/move",
        json={
            "month_key": _MONTH,
            "from_category_id": "cat_bx_home",
            "to_category_id": "cat_bx_food",
            "amount": 2.675,
        },
    )
    assert moved.status_code == 200, moved.text
    body = moved.json()
    # `round(2.675, 2)` is 2.67; the envelopes moved 2.68, by the one rule, and the answer says so.
    assert body["moved"] == 2.68
    assert _minor(body["from_envelope"]["budgeted_amount"]) == _minor(start["cat_bx_home"]) - 268
    assert _minor(body["to_envelope"]["budgeted_amount"]) == _minor(start["cat_bx_food"]) + 268


@pytest.mark.parametrize("base", ["EUR", "USD", "JPY"])
def test_a_figure_is_read_once_and_the_lines_add_exactly(base: str) -> None:
    if base == "JPY":
        # A base without decimals reads a half yen away from zero, once.
        assert exact_figures.read(2.5, base) == Money(Decimal(3), base)
        lines = [1.0, 2.0, 1234.0, -7.0]
    else:
        # Float noise lands on its cent; an exact figure is read as it is.
        assert exact_figures.read(0.1 + 0.2, base) == Money(Decimal("0.30"), base)
        lines = [0.1, 0.2, 1234.56, -0.07]
    expected = sum((exact_figures.read(v, base) for v in lines), from_minor(0, base))
    assert exact_figures.total(lines, base) == expected
    assert exact_figures.total([], base) == from_minor(0, base)


def test_a_withheld_line_withholds_the_total_never_a_zero() -> None:
    assert exact_figures.read(math.nan, "EUR") is None
    assert exact_figures.read(None, "EUR") is None
    assert exact_figures.total([1.0, math.nan], "EUR") is None
    assert exact_figures.total([1.0, None], "EUR") is None
    assert exact_figures.trace_value(None) is None


def test_a_stored_figure_is_its_twin_and_its_float_only_without_one() -> None:
    # The twin wins over a float that says something else: it is the figure the row holds.
    assert exact_figures.stored(1234, 99.99, "EUR") == Money(Decimal("12.34"), "EUR")
    assert exact_figures.stored(None, 2.675, "EUR") == Money(Decimal("2.68"), "EUR")
    assert exact_figures.stored(None, math.nan, "EUR") is None
