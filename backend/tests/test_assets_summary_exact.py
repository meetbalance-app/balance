"""The manual assets' summary in exact money, in the installation's base (#1849, ADR-0045).

`GET /assets/summary` converted each row to euros and added the floats: a dollar base was answered
in euros, and a total on half a cent went where the binary product fell (0.18 pounds at 0.8 a euro
is 0.225 euros, which `round` took to 0.22). It now follows the rule net worth's own asset steps
follow: each value its whole-minor-unit twin, each currency's total converted once and rounded a
half away from zero (`fx.sum_to_base`).
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.exchange_rate import ExchangeRate
from app.models.manual_asset import ManualAsset
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

_GBP_QUOTE = Decimal("0.8")

#: (id, kind, value, currency): a house in euros, a car and a loan in pounds, savings in dollars.
_ITEMS = (
    ("ast_house", "property", 250000.00, "EUR"),
    ("ast_car", "vehicle", 1.14, "GBP"),
    ("ast_savings", "other", 100.01, "USD"),
    ("ast_loan", "loan", 0.18, "GBP"),
)

#: Per base: the totals, each currency's total converted once and rounded a half away from zero.
#: EUR: 1.14 GBP is 1.425 → 1.43, 100.01 USD is 80.008 → 80.01, 0.18 GBP is 0.225 → 0.23.
#: USD: 250,000 EUR is 312,500.00, 1.14 GBP is 1.78125 → 1.78, 0.18 GBP is 0.28125 → 0.28.
_EXPECTED = {
    "EUR": (250081.44, 0.23, 250081.21),
    "USD": (312601.79, 0.28, 312601.51),
}


async def _seed(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(ExchangeRate(currency="GBP", rate=1.0 / float(_GBP_QUOTE), quote=str(_GBP_QUOTE),
                        source="ecb"))
    db.add_all(
        ManualAsset(id=id_, name=id_, kind=kind, current_value=value, currency=currency,
                    is_active=True)
        for id_, kind, value, currency in _ITEMS
    )
    await db.commit()


async def test_the_totals_are_each_currencys_total_converted_once_into_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    resp = await client.get("/api/v1/assets/summary")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assets, liabilities, net = _EXPECTED[base_currency.code]
    assert (body["total_assets"], body["total_liabilities"], body["net"]) == (
        assets,
        liabilities,
        net,
    )
    assert (body["asset_count"], body["liability_count"]) == (3, 1)
    assert body["unconvertible_currencies"] == []


async def test_a_currency_without_a_quote_withholds_the_totals_and_keeps_the_counts(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    db_session.add(ManualAsset(id="ast_chf", name="chf", kind="other", current_value=10.0,
                               currency="CHF", is_active=True))
    await db_session.commit()
    body = (await client.get("/api/v1/assets/summary")).json()
    assert (body["total_assets"], body["total_liabilities"], body["net"]) == (None, None, None)
    assert (body["asset_count"], body["liability_count"]) == (4, 1)
    assert body["unconvertible_currencies"] == ["CHF"]
    # The kinds keep their counts; their money is withheld with the totals.
    assert {(line["kind"], line["count"], line["value"]) for line in body["kinds"]} == {
        ("property", 1, None), ("vehicle", 1, None), ("other", 2, None), ("loan", 1, None)
    }


async def test_the_kinds_are_their_sides_total_spread_over_them(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """V8 for the group heads (#1919). At 1.111111 dollars a euro, 0.05 dollars is 0.05 euros on its
    own, and 0.10 dollars is 0.09: two kinds of 0.05 dollars each, converted on their own, came to
    0.10 under a total of 0.09. Each side's total is spread over its kinds, the debts over theirs."""
    db_session.add(ExchangeRate(currency="USD", rate=1.0 / 1.111111, quote="1.111111", source="ecb"))
    db_session.add_all(
        ManualAsset(id=id_, name=id_, kind=kind, current_value=0.05, currency="USD", is_active=True)
        for id_, kind in (("ks_ring", "valuable"), ("ks_cash", "cash"), ("ks_loan", "loan"),
                          ("ks_card", "credit"))
    )
    await db_session.commit()

    body = (await client.get("/api/v1/assets/summary")).json()

    assert (body["total_assets"], body["total_liabilities"]) == (0.09, 0.09)
    # Equal remainders go to the earlier kind; the largest line first, then the kind.
    assert [(line["kind"], line["count"], line["value"]) for line in body["kinds"]] == [
        ("cash", 1, 0.05), ("credit", 1, 0.05), ("loan", 1, 0.04), ("valuable", 1, 0.04)
    ]
