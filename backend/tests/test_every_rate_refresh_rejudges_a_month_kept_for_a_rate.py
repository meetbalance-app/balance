"""The manual and the crypto rate refresh judge a month kept open for want of a rate again (#2240, item 3).

Only the daily ECB refresh re-checked a stored `no_rate` stop (#2225). `POST /system/fx/refresh`
and the four-hourly crypto refresh stored the missing rate and left the stop, so Budgets kept saying
the month closes by itself while the rate was there, until the next daily refresh, start or 1st.
Both now ask the same question the daily refresh asks (`month_catch_up.kept_open_for_a_rate`) and
run the catch-up when it says yes, which closes the month after a copy.

`own_session` hands the catch-up the test database. Every figure is made up.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import main
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.transaction import Transaction
from app.services import crypto_service, database_backup, fx, month_catch_up
from app.services.budget_envelopes import PLANS_RECORDED_KEY

pytestmark = pytest.mark.asyncio

_SHOP = "cat_2240_weekly_shop"
_ENDED = "2026-04"
_NEXT_DAY = "2026-05-02 06:00:00"


async def _april_spent_in(db: AsyncSession, currency: str, amount: float) -> None:
    """April open behind a closed March, one spend in ``currency`` that has no rate yet, and the
    stop the close of the 1st kept for it."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(Account(id="acc_2240", iban="NL91SPN0000022401", name="Payment account", balance=5000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    db.add(Category(id=_SHOP, name="Weekly shop", monthly_budget=400.0, rollover_enabled=True))
    await db.flush()
    for month, status in (("2026-03", "closed"), (_ENDED, "open")):
        db.add(BudgetEnvelope(
            id=f"env_2240_{month}", month_key=month, category_id=_SHOP, opening_balance=0.0,
            budgeted_amount=400.0, spent_amount=0.0, rollover_in=0.0, rollover_out=0.0,
            closing_balance=400.0, status=status))
    db.add(Transaction(id="txn_2240", account_id="acc_2240", booking_date=date(2026, 4, 12),
                       value_date=date(2026, 4, 12), amount=amount, currency=currency, category_id=_SHOP,
                       counterparty_name="Market", is_internal_transfer=False))
    db.add(AppSetting(key=PLANS_RECORDED_KEY, value=_ENDED))
    await db.commit()
    await month_catch_up.keep_stop(db, _ENDED, "no_rate", [currency])


async def _status(db: AsyncSession) -> str | None:
    db.expire_all()
    return (await db.execute(select(BudgetEnvelope.status).where(
        BudgetEnvelope.category_id == _SHOP, BudgetEnvelope.month_key == _ENDED))).scalar_one_or_none()


def _copies(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """The catch-up's copy, a file in `tmp_path`; the names of the copies made are returned."""
    made: list[str] = []

    def copy(tag: str, database_url: str | None = None) -> Path:
        target = tmp_path / f"balance.db.{tag}.bak"
        target.write_bytes(b"an encrypted copy")
        made.append(target.name)
        return target

    monkeypatch.setattr(database_backup, "copy_database_aside", copy)
    return made


async def _assert_the_month_closed(db: AsyncSession, copies: list[str]) -> None:
    lifted = await month_catch_up.read_outcome(db)
    assert await _status(db) == "closed", "the rate that arrived closed the month"
    assert copies == ["balance.db.stuckmonths.bak"], "after a copy, as every catch-up close"
    assert lifted is not None and (lifted.stopped_at, lifted.reason) == (None, None)


async def test_the_manual_refresh_closes_the_month_its_rate_held_open(
    client: AsyncClient, db_session: AsyncSession, own_session: None,
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    await _april_spent_in(db_session, "AED", -80.0)
    copies = _copies(monkeypatch, tmp_path)

    async def refresh(db: AsyncSession) -> int:
        """The ECB refresh, standing in: a dirham rate, today's and the booking day's."""
        db.add(ExchangeRate(currency="AED", rate=0.25, quote="4.00", source="ecb"))
        db.add(ExchangeRateHistory(currency="AED", day=date(2026, 4, 12), rate=0.25, quote="4.00"))
        await db.commit()
        return 1

    monkeypatch.setattr(fx, "refresh_rates", refresh)
    with time_machine.travel(_NEXT_DAY, tick=False):
        response = await client.post("/api/v1/system/fx/refresh")

    assert response.status_code == 200, response.text
    assert response.json() == {"updated": 1}
    db_session.expire_all()
    await _assert_the_month_closed(db_session, copies)


async def test_the_crypto_refresh_closes_the_month_its_rate_held_open(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    await _april_spent_in(db_session, "BTC", -0.002)
    copies = _copies(monkeypatch, tmp_path)

    async def coingecko() -> dict[str, Decimal]:
        return {"BTC": Decimal("50000")}

    monkeypatch.setattr(crypto_service, "_fetch_coingecko_rates", coingecko)
    with time_machine.travel(_NEXT_DAY, tick=False):
        await main._scheduled_crypto_fx_refresh()

    db_session.expire_all()
    await _assert_the_month_closed(db_session, copies)


async def test_a_crypto_refresh_that_stores_nothing_leaves_the_stop(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """CoinGecko down: no rate stored, so nothing is judged again and no copy is made."""
    await _april_spent_in(db_session, "BTC", -0.002)
    copies = _copies(monkeypatch, tmp_path)

    async def offline() -> dict[str, Decimal]:
        return {}

    monkeypatch.setattr(crypto_service, "_fetch_coingecko_rates", offline)
    with time_machine.travel(_NEXT_DAY, tick=False):
        await main._scheduled_crypto_fx_refresh()

    db_session.expire_all()
    kept = await month_catch_up.read_outcome(db_session)
    assert await _status(db_session) == "open"
    assert copies == []
    assert kept is not None and kept.why_open(_ENDED) == ("no_rate", ["BTC"])
