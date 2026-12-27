"""The trend endpoints in exact money, in the installation's base (#1849, ADR-0045).

`/dashboard/savings-goals` converted an account's balance and its pace to euros (`fx.to_eur`)
beside a goal stored in the base, and divided floats rounded with `round`; `/dashboard/income-sources`
converted each (source, currency) sum to euros and sent the float sum unrounded (0.07 dollars went
out as 0.056000000000000001 euros). Each figure is now its minor-unit twins, each currency's total
converted once into the base, an ask or a pace one division rounded once. With EUR and with USD as
the base.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

NOW = "2026-09-30 12:00:00"


async def _seed(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add_all([
        Account(id="acc_tx_save", iban="NL00TXSA0000000001", name="Savings", balance=3000.01,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="savings", savings_goal=10000.0,
                savings_target_date=date(2027, 1, 1),
                created_at=datetime(2026, 1, 1)),
        Account(id="acc_tx_pay", iban="NL00TXPA0000000001", name="Current", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=False),
    ])
    await db.flush()
    db.add_all([
        Transaction(id="tx_save_1", account_id="acc_tx_save", booking_date=date(2026, 7, 3),
                    amount=500.01, currency="EUR"),
        Transaction(id="tx_save_2", account_id="acc_tx_save", booking_date=date(2026, 8, 3),
                    amount=499.99, currency="EUR"),
        Transaction(id="tx_save_3", account_id="acc_tx_save", booking_date=date(2026, 8, 4),
                    amount=0.07, currency="USD"),
        Transaction(id="tx_in_usd", account_id="acc_tx_pay", booking_date=date(2026, 9, 3),
                    amount=0.07, currency="USD", counterparty_name="Tiny Dollars"),
        Transaction(id="tx_in_eur", account_id="acc_tx_pay", booking_date=date(2026, 9, 4),
                    amount=1234.56, currency="EUR", counterparty_name="Employer"),
    ])
    await db.commit()


@time_machine.travel(NOW, tick=False)
async def test_a_goal_compares_its_balance_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    resp = await client.get("/api/v1/dashboard/savings-goals")
    assert resp.status_code == 200, resp.text
    goal = next(g for g in resp.json() if g["account_id"] == "acc_tx_save")
    # The goal is the base's own figure; the balance, 3000.01 euros, is 3750.0125 → 3750.01 dollars.
    assert goal["goal"] == 10000.0
    assert goal["current_balance"] == {"EUR": 3000.01, "USD": 3750.01}[base_currency.code]
    # What is left, over the four months to January, divided once: 6999.99 / 4 = 1749.9975 → 1750.00
    # in euros; 6249.99 / 4 = 1562.4975 → 1562.50 in dollars.
    assert goal["required_monthly"] == {"EUR": 1750.0, "USD": 1562.5}[base_currency.code]


@time_machine.travel(NOW, tick=False)
async def test_an_income_source_is_its_currency_totals_converted_once(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    resp = await client.get(
        "/api/v1/dashboard/income-sources",
        params={"from_date": "2026-09-01", "to_date": "2026-09-30"},
    )
    assert resp.status_code == 200, resp.text
    totals = {source["name"]: source["total"] for source in resp.json()}
    assert totals == {
        "EUR": {"Employer": 1234.56, "Tiny Dollars": 0.06},
        "USD": {"Employer": 1543.2, "Tiny Dollars": 0.07},
    }[base_currency.code]
