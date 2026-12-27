"""The dashboard's merchant-spike floors are the same money on every base (#2117, item 1).

The pill ignored a merchant whose usual month was under 25 or whose month so far was under 75, in
whole units of whatever the base was, so on a yen base a shop averaging ¥1,000 (about six euros)
that took ¥3,000 this month was a spike. The floors now go through the copilot's one rule,
`assistant.base_threshold`, as Insights' floors do (#1917): as written on a euro or a dollar base, a
hundred times it on a yen base. Each floor is held just under its bound and on it, on EUR, USD and
JPY; amounts are written in euro-sized units and scaled the same way.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from tests.conftest import USD_QUOTE

pytestmark = pytest.mark.asyncio

_TODAY = date(2026, 6, 20)
#: One euro-sized unit on each base, as `assistant.base_threshold` reads it from the base's quote.
_SCALE = {"EUR": 1, "USD": 1, "JPY": 100}
_QUOTE = {"USD": USD_QUOTE, "JPY": Decimal(160)}


@pytest_asyncio.fixture(params=["EUR", "USD", "JPY"])
async def base(request: pytest.FixtureRequest, db_session: AsyncSession) -> str:
    """The installation's base, its own quote seeded where it is not the euro."""
    code: str = request.param
    if code != "EUR":
        quote = _QUOTE[code]
        db_session.add_all([
            AppSetting(key="BASE_CURRENCY", value=code),
            ExchangeRate(currency=code, rate=1.0 / float(quote), quote=str(quote), source="ecb"),
        ])
        await db_session.commit()
    return code


async def _spikes(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch, base: str,
    usual: str, now: str,
) -> list[dict[str, object]]:
    """A shop at ``usual`` euro-sized units in April and in May and ``now`` in June, on a ledger
    whole since April; the merchant-spike pills the dashboard raises on 20 June."""
    monkeypatch.setattr("app.api.v1.endpoints.dashboard_trends.today_local", lambda: _TODAY)
    db.add(Account(id="acc_floor_2117", iban="NL00FLOR0000002117", name="Current", balance=0.0,
                   currency=base, is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    rows = [
        ("start", date(2026, 3, 30), "1", "Kiosk"),
        ("apr", date(2026, 4, 10), usual, "Corner Shop"),
        ("may", date(2026, 5, 10), usual, "Corner Shop"),
        ("jun", date(2026, 6, 5), now, "Corner Shop"),
    ]
    db.add_all(
        Transaction(id=f"t_floor_2117_{key}", account_id="acc_floor_2117", booking_date=day,
                    value_date=day, amount=-float(Decimal(units) * _SCALE[base]), currency=base,
                    counterparty_name=name, is_internal_transfer=False)
        for key, day, units, name in rows
    )
    await db.commit()
    resp = await client.get("/api/v1/dashboard/insights")
    assert resp.status_code == 200, resp.text
    return [i for i in resp.json() if i["type"] == "merchant_spike"]


@pytest.mark.parametrize(("usual", "spike"), [("24.99", False), ("25", True)])
async def test_a_usual_month_under_twenty_five_euro_sized_units_is_noise(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base: str,
    usual: str, spike: bool,
) -> None:
    """Four times the usual month, well over the 75 floor: only the usual month's floor decides."""
    found = await _spikes(client, db_session, monkeypatch, base, usual, "100")
    assert [i["params"]["name"] for i in found] == (["Corner Shop"] if spike else [])


@pytest.mark.parametrize(("now", "spike"), [("74.99", False), ("75", True)])
async def test_a_month_under_seventy_five_euro_sized_units_is_noise(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base: str,
    now: str, spike: bool,
) -> None:
    """A usual month of 25, and three times it or a cent under: only this month's floor decides."""
    found = await _spikes(client, db_session, monkeypatch, base, "25", now)
    assert [i["params"]["name"] for i in found] == (["Corner Shop"] if spike else [])
