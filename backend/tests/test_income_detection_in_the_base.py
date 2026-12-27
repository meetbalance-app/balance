"""The forecast's income detection weighs a category's net as the income picker does (#1849).

`detect_income_categories` (the forecast's and the copilot card's recurring income) and
`GET /categories/income-active` (the picker) ask one question of an income category: is its net
above zero? Since #1849 the picker answers it in the base, each currency's total in whole minor
units (`exact_figures.net_above_zero`); the detection still added the floats across currencies
one to one, so 100 dollars in and 85 euros out read as +15 to it and -5 euros to the picker.

PARITY: one currency, and a currency without a quote whose totals agree on a sign, are what the
float code said, on a euro and on a dollar base. MOVES: a net across currencies, both ways.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import detect_income_categories
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

#: (category, amount, currency or None for the base), booked once in each of four months.
_MONTHLY = (
    # PARITY: one currency.
    ("cat_ie_salary", 2500.00, None),
    # PARITY: a currency without a quote needs none while its totals agree on a sign.
    ("cat_ie_nok", 500.00, "NOK"),
    # MOVES: 100 dollars are 80 euros, so 100 dollars in and 85 euros out is -5 euros a month
    # (-6.25 dollars), where one to one said +15.
    ("cat_ie_mixed_down", 100.00, "USD"),
    ("cat_ie_mixed_down", -85.00, "EUR"),
    # MOVES, the other way: 90 euros in and 100 dollars out is +10 euros, where one to one said -10.
    ("cat_ie_mixed_up", 90.00, "EUR"),
    ("cat_ie_mixed_up", -100.00, "USD"),
)


async def _seed(db: AsyncSession, base: str) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(
        Account(
            id="acc_ie", iban="NL00INCO0000000001", name="Income", balance=0.0, currency=base,
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add_all(
        Category(id=cid, name=cid, color="#5f8068", icon="tag", parent_id="cat_income")
        for cid in sorted({category for category, _, _ in _MONTHLY})
    )
    await db.flush()
    today = today_local()
    db.add_all(
        Transaction(
            id=f"t_ie_{month}_{n}", account_id="acc_ie",
            booking_date=today - timedelta(days=month * 31), value_date=today - timedelta(days=month * 31),
            amount=amount, currency=currency or base, category_id=category, is_internal_transfer=False,
        )
        for month in range(4)
        for n, (category, amount, currency) in enumerate(_MONTHLY)
    )
    await db.commit()


async def test_one_currency_and_agreeing_signs_are_what_the_float_code_said(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session, base_currency.code)
    found = set(await detect_income_categories(db_session))
    assert {"cat_ie_salary", "cat_ie_nok"} <= found


async def test_a_net_across_currencies_is_weighed_in_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session, base_currency.code)
    found = set(await detect_income_categories(db_session))
    assert "cat_ie_mixed_down" not in found
    assert "cat_ie_mixed_up" in found


async def test_the_forecast_and_the_picker_agree(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The finding: the picker moved to the base with #1849 and the detection did not, so the two
    put the same category on different sides."""
    await _seed(db_session, base_currency.code)
    ours = {category for category, _, _ in _MONTHLY}
    found = set(await detect_income_categories(db_session)) & ours
    resp = await client.get("/api/v1/categories/income-active?months=6")
    assert resp.status_code == 200, resp.text
    assert found == {c["id"] for c in resp.json()} & ours
