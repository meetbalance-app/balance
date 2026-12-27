"""The routine close of the 1st keeps why it refused, and a rate that arrives lifts the stop (#2225, item 3).

Only the catch-up close wrote the stored outcome the Budgets line and the dashboard read
(`month_catch_up`). When the close of the 1st refused the month that just ended -- a spend in a
code without a rate -- and no older month was open, it only logged, and Budgets said Balance
closes the month by itself. The other way round: once the rate came, a stored `no_rate` stop
stayed until the next start or the next 1st. Now the routine close keeps its refusal as the
catch-up keeps its stop, and a daily rate refresh that brings rates while a `no_rate` stop is
kept runs the catch-up, which closes the month or keeps the stop it still meets.

`own_session` hands the jobs the test database. Every figure is made up.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import pytest
import time_machine
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app import main
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.transaction import Transaction
from app.services import database_backup, fx, month_catch_up
from app.services.budget_envelopes import PLANS_RECORDED_KEY

pytestmark = pytest.mark.asyncio

_SHOP = "cat_2225_weekly_shop"
_ENDED = "2026-04"
#: The 1st: April has just ended, and March was closed on the 1st before.
_FIRST = "2026-05-01 00:30:00"
_NEXT_DAY = "2026-05-02 06:00:00"
#: Dirham per euro; a code the test ledger has no rate for until the refresh brings one.
_AED_QUOTE = "4.00"


async def _april_spent_dirham(db: AsyncSession) -> None:
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(Account(id="acc_2225", iban="NL00TEST0000002225", name="Payment account", balance=5000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    db.add(Category(id=_SHOP, name="Weekly shop", monthly_budget=400.0, rollover_enabled=True))
    await db.flush()
    for month, status in (("2026-03", "closed"), (_ENDED, "open")):
        db.add(BudgetEnvelope(
            id=f"env_2225_{month}", month_key=month, category_id=_SHOP, opening_balance=0.0,
            budgeted_amount=400.0, spent_amount=0.0, rollover_in=0.0, rollover_out=0.0,
            closing_balance=400.0, status=status))
    db.add(Transaction(id="txn_2225_aed", account_id="acc_2225", booking_date=date(2026, 4, 12),
                       value_date=date(2026, 4, 12), amount=-80.0, currency="AED", category_id=_SHOP,
                       counterparty_name="Market", is_internal_transfer=False))
    db.add(AppSetting(key=PLANS_RECORDED_KEY, value=_ENDED))
    await db.commit()


async def _status(db: AsyncSession, month: str) -> str | None:
    db.expire_all()
    return (await db.execute(select(BudgetEnvelope.status).where(
        BudgetEnvelope.category_id == _SHOP, BudgetEnvelope.month_key == month))).scalar_one_or_none()


def _the_refresh_brings_the_dirham(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """The ECB refresh, standing in: it stores a dirham rate, today's and the booking day's. The
    catch-up's copy is a file in `tmp_path`; the names of the copies made are returned."""
    copies: list[str] = []

    async def refresh(db: AsyncSession) -> int:
        db.add(ExchangeRate(currency="AED", rate=1 / float(_AED_QUOTE), quote=_AED_QUOTE, source="ecb"))
        db.add(ExchangeRateHistory(currency="AED", day=date(2026, 4, 12), rate=1 / float(_AED_QUOTE),
                                   quote=_AED_QUOTE))
        await db.commit()
        return 1

    def copy(tag: str, database_url: str | None = None) -> Path:
        target = tmp_path / f"balance.db.{tag}.bak"
        target.write_bytes(b"an encrypted copy")
        copies.append(target.name)
        return target

    monkeypatch.setattr(fx, "refresh_rates", refresh)
    monkeypatch.setattr(database_backup, "copy_database_aside", copy)
    return copies


async def test_the_firsts_refusal_is_kept_and_the_rate_that_arrives_closes_the_month(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    await _april_spent_dirham(db_session)
    copies = _the_refresh_brings_the_dirham(monkeypatch, tmp_path)

    with time_machine.travel(_FIRST, tick=False):
        await main._scheduled_envelope_close()
    db_session.expire_all()
    refused = await month_catch_up.read_outcome(db_session)

    assert await _status(db_session, _ENDED) == "open"
    assert refused is not None, "the routine close kept no outcome"
    assert refused.why_open(_ENDED) == ("no_rate", ["AED"])

    with time_machine.travel(_NEXT_DAY, tick=False):
        await main._scheduled_fx_refresh()
    db_session.expire_all()
    lifted = await month_catch_up.read_outcome(db_session)

    assert await _status(db_session, _ENDED) == "closed", "the rate that arrived closed the month"
    assert copies == ["balance.db.stuckmonths.bak"], "after a copy, as every catch-up close"
    assert lifted is not None and (lifted.stopped_at, lifted.reason) == (None, None)


async def test_a_refresh_that_brings_no_rate_the_month_needs_keeps_the_stop(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    await _april_spent_dirham(db_session)
    copies = _the_refresh_brings_the_dirham(monkeypatch, tmp_path)

    async def another_code(db: AsyncSession) -> int:
        db.add(ExchangeRate(currency="USD", rate=0.9, quote="1.11", source="ecb"))
        await db.commit()
        return 1

    monkeypatch.setattr(fx, "refresh_rates", another_code)
    with time_machine.travel(_FIRST, tick=False):
        await main._scheduled_envelope_close()
    with time_machine.travel(_NEXT_DAY, tick=False):
        await main._scheduled_fx_refresh()
    db_session.expire_all()
    kept = await month_catch_up.read_outcome(db_session)

    assert await _status(db_session, _ENDED) == "open"
    assert copies == [], "nothing would close, so no copy"
    assert kept is not None and kept.why_open(_ENDED) == ("no_rate", ["AED"])


async def test_a_refusal_that_cannot_be_kept_leaves_the_job_non_fatal(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The start calls the close bare, so keeping the refusal may not raise out of it: a locked
    database while the stop is written is logged, and the start goes on."""
    await _april_spent_dirham(db_session)

    async def locked(*_args: object) -> None:
        raise OperationalError("UPDATE app_settings", {}, Exception("database is locked"))

    monkeypatch.setattr(month_catch_up, "keep_stop", locked)
    with time_machine.travel(_FIRST, tick=False), caplog.at_level(logging.ERROR, logger=main.logger.name):
        await main._scheduled_envelope_close()

    assert await _status(db_session, _ENDED) == "open"
    assert "Keeping the close's refusal failed." in caplog.messages
