"""A currency whose rate was typed without an ECB quote is named as having no rate (#1849).

Every exact figure converts at the ECB's quotes and a coin's price only (`exact_figures.conversion`),
so a rate typed as euros per unit, the inverse of no quote, converts nothing and the figure holding
its currency is withheld. The statements that name the currencies without a rate read the float
rates (`fx.load_rates`), where the typed rate counts, and named nothing: the dashboard and a report
withheld a figure and said no currency stopped it. They read the quotes and the prices now, and
`/system/fx/rates` lists such a currency beside the rates it hands the browser.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.services.fx_health import currencies_valued_without_a_rate

pytestmark = pytest.mark.asyncio


def _held(db: AsyncSession) -> None:
    """A euro account, a dirham account at a typed rate (0.90 euro per dirham, the inverse of no
    quote) and a franc account at the ECB's quote, with a coin's price beside them."""
    db.add_all([
        Account(id="eur_typed", iban="NL00TYPE0000018501", name="Euro", balance=100.0,
                currency="EUR", is_active=True, is_own_account=True),
        Account(id="aed_typed", iban="NL00TYPE0000018502", name="Dirham", balance=100.0,
                currency="AED", is_active=True, is_own_account=True),
        Account(id="chf_typed", iban="NL00TYPE0000018503", name="Franc", balance=100.0,
                currency="CHF", is_active=True, is_own_account=True),
        ExchangeRate(currency="AED", rate=0.9, source="manual"),
        ExchangeRate(currency="CHF", rate=1.0 / 0.9375, quote="0.9375", source="ecb"),
        ExchangeRate(currency="BTC", rate=50000.0, source="coingecko"),
    ])


async def test_the_global_statement_names_the_typed_currency(db_session: AsyncSession) -> None:
    _held(db_session)
    await db_session.flush()

    assert await currencies_valued_without_a_rate(db_session) == {"AED"}


async def test_the_dashboard_says_which_currency_withheld_its_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _held(db_session)
    await db_session.commit()

    summary = (await client.get("/api/v1/dashboard/summary")).json()

    assert summary["net_worth"] is None
    assert summary["fx_estimate_currencies"] == ["AED"]


async def test_the_browsers_rates_mark_the_typed_currency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _held(db_session)
    await db_session.commit()

    body = (await client.get("/api/v1/system/fx/rates")).json()

    assert body["without_a_quote"] == ["AED"]
    assert {"AED", "CHF", "BTC"} <= set(body["rates"])
