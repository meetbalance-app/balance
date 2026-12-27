"""F1: assistant aggregations convert foreign currencies to EUR (not raw-add)."""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction

_TODAY = date(2026, 6, 20)


def _pin(monkeypatch):
    monkeypatch.setattr("app.services.assistant.today_local", lambda: _TODAY)
    monkeypatch.setattr("app.api.v1.endpoints._dashboard_helpers.today_local", lambda: _TODAY)


async def _seed_mc(db: AsyncSession) -> None:
    db.add_all([
        Account(id="acc_eur", iban="NL00EUR0000000001", name="Main", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_usd", iban="NL00USD0000000001", name="Travel", balance=200.0,
                currency="USD", is_active=True, is_manual=False, is_own_account=True),
        ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"),  # 1 USD = 0.80 EUR
        Category(id="cat_mc_groc", name="Groceries"),
    ])
    await db.flush()

    def txn(tid, acc, amount, cur, cat=None, name="Shop"):
        return Transaction(id=tid, account_id=acc, booking_date=date(2026, 6, 5),
                           value_date=date(2026, 6, 5), amount=amount, currency=cur,
                           category_id=cat, counterparty_name=name, is_internal_transfer=False)

    db.add_all([
        txn("m1", "acc_eur", -100.0, "EUR", "cat_mc_groc"),       # €100
        txn("m2", "acc_usd", -50.0, "USD", "cat_mc_groc"),        # $50 → €40
        txn("m3", "acc_eur", 1000.0, "EUR", None, "Employer"),    # €1000
        txn("m4", "acc_usd", 100.0, "USD", None, "Employer"),     # $100 → €80
    ])
    await db.commit()


async def _ask(client, q):
    r = await client.post("/api/v1/assistant/ask", json={"question": q, "locale": "en"})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.asyncio
async def test_assistant_converts_currencies_to_eur(client: AsyncClient, db_session: AsyncSession, monkeypatch):
    _pin(monkeypatch)
    await _seed_mc(db_session)

    # €100 + ($50 → €40) = €140, not the raw 150. A rate typed without its ECB quote would be
    # withheld, as on the dashboard (#1849), so the rate carries one.
    assert (await _ask(client, "How much did I spend this month?"))["value"] == pytest.approx(140.0)
    # €1000 + ($100 → €80) = €1080.
    assert (await _ask(client, "How much did I earn this month?"))["value"] == pytest.approx(1080.0)
    # Category total converts too.
    assert (await _ask(client, "How much did I spend on groceries this month?"))["value"] == pytest.approx(140.0)
    # Balances: €1000 + ($200 → €160) = €1160.
    assert (await _ask(client, "What is my balance?"))["value"] == pytest.approx(1160.0)
    # Top categories row is EUR.
    top = await _ask(client, "Where did my money go this month?")
    assert top["rows"][0]["label"] == "Groceries" and top["rows"][0]["amount"] == pytest.approx(140.0)
