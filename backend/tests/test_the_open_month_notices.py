"""What the dashboard says about past months still open, and about the ones the catch-up closed (#2186).

2.6 ONE NOTICE, not one per month: N identical "A month never closed" rows told the reader nothing
the first did not. `amount` is the number of months, so an acknowledgement shows again when the
count grows, and the message says Balance closes them itself after a start, or names why it cannot.
It no longer says a late close "still uses today's exchange rates": that is no decision of the
reader's any more (the owner, 6 October 2026).
2.7 AFTER A RUN THAT CLOSED MONTHS, an info notice for fourteen days: how many, that a copy came
first, and that the envelopes and Ready to assign do not change.

Every figure is made up.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import time_machine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import main
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.schemas.alert import Alert
from app.services import alerts, database_backup
from app.services.alerts import _history_health_alerts
from app.services.budget_envelopes import PLANS_RECORDED_KEY
from app.services.email_alerts import collect_active_alerts

pytestmark = pytest.mark.asyncio

_SHOP = "cat_2186b_notice_shop"
# Aware: a naive string is read in the zone the session clock travels in, so a year-ahead run moved it two hours.
_TODAY = "2026-05-15 12:00:00+00:00"


async def _open_months(db: AsyncSession, *months: str) -> None:
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(Category(id=_SHOP, name="Weekly shop", monthly_budget=400.0))
    await db.flush()
    for month in months:
        db.add(
            BudgetEnvelope(
                id=f"env_2186b_notice_{month}", month_key=month, category_id=_SHOP, opening_balance=0.0,
                budgeted_amount=400.0, spent_amount=0.0, rollover_in=0.0, rollover_out=0.0,
                closing_balance=400.0, status="open",
            )
        )
    db.add(AppSetting(key=PLANS_RECORDED_KEY, value="2026-04"))
    await db.commit()


async def _stopped(db: AsyncSession, month: str, reason: str, codes: list[str]) -> None:
    """The outcome of a run that stopped at ``month``."""
    db.add(
        AppSetting(
            key="budgets.month_catch_up",
            value=json.dumps({
                "at": "2026-05-15T10:02:00", "closed": 0, "first": None, "last": None,
                "backup": None, "stopped_at": month, "reason": reason, "codes": codes,
            }),
        )
    )
    await db.commit()


def _of(kind: str, found: list[Alert]) -> list[Alert]:
    return [alert for alert in found if alert.kind == kind]


async def test_three_open_months_are_one_notice_that_counts_them(db_session: AsyncSession) -> None:
    await _open_months(db_session, "2026-02", "2026-03", "2026-04")

    with time_machine.travel(_TODAY, tick=False):
        (notice,) = _of("month_unclosed", await _history_health_alerts(db_session))

    assert (notice.id, notice.severity, notice.amount) == ("month_unclosed", "warning", 3)
    assert notice.label == "3 past month(s) never closed"
    assert notice.message is not None
    assert "today's exchange rates" not in notice.message
    assert "Balance closes them itself" in notice.message


@pytest.mark.parametrize(
    ("reason", "codes", "said"),
    [
        ("no_rate", ["AED"], "no exchange rate for AED"),
        ("no_backup", [], "no copy of the database could be made"),
        ("left_open", [], "a fault in Balance"),
        ("not_recorded", [], "its budget is recorded"),
    ],
)
async def test_the_notice_names_why_the_oldest_month_did_not_close(
    db_session: AsyncSession, reason: str, codes: list[str], said: str
) -> None:
    await _open_months(db_session, "2026-02", "2026-03")
    await _stopped(db_session, "2026-02", reason, codes)

    with time_machine.travel(_TODAY, tick=False):
        (notice,) = _of("month_unclosed", await _history_health_alerts(db_session))

    assert notice.message is not None and said in notice.message
    assert notice.message.startswith("2026-02")


async def test_an_acknowledged_notice_shows_again_when_the_count_grows(db_session: AsyncSession) -> None:
    await _open_months(db_session, "2026-02", "2026-03")
    with time_machine.travel(_TODAY, tick=False):
        two = await _history_health_alerts(db_session)
    alerts.attach_alert_fingerprints(two)
    (seen,) = _of("month_unclosed", two)
    acknowledged = {seen.id: seen.fingerprint or ""}

    with time_machine.travel(_TODAY, tick=False):
        again = await _history_health_alerts(db_session)
    assert _of("month_unclosed", alerts.filter_acknowledged_alerts(again, acknowledged)) == []

    db_session.add(
        BudgetEnvelope(
            id="env_2186b_notice_2026-04", month_key="2026-04", category_id=_SHOP, opening_balance=0.0,
            budgeted_amount=400.0, spent_amount=0.0, rollover_in=0.0, rollover_out=0.0,
            closing_balance=400.0, status="open",
        )
    )
    await db_session.commit()
    with time_machine.travel(_TODAY, tick=False):
        three = await _history_health_alerts(db_session)
    (shown,) = _of("month_unclosed", alerts.filter_acknowledged_alerts(three, acknowledged))
    assert shown.amount == 3


async def test_after_a_run_that_closed_months_the_reader_is_told_for_fourteen_days(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """2.7: present on day 13, gone on day 15, and an acknowledgement hides it."""
    await _open_months(db_session, "2026-02", "2026-03", "2026-04", "2026-05")

    def _copy(tag: str, database_url: str | None = None) -> Path:
        target = tmp_path / f"balance.db.{tag}.20260515_120000.bak"
        target.write_bytes(b"an encrypted copy")
        return target

    monkeypatch.setattr(database_backup, "copy_database_aside", _copy)
    with time_machine.travel(_TODAY, tick=False):
        await main._scheduled_close_past_months()
    db_session.expire_all()

    with time_machine.travel("2026-05-28 12:00:00", tick=False):
        day_13 = await _history_health_alerts(db_session)
    with time_machine.travel("2026-05-30 12:00:00", tick=False):
        day_15 = await _history_health_alerts(db_session)

    (told,) = _of("months_closed", day_13)
    assert (told.severity, told.amount, told.id) == ("info", 3, "months_closed:2026-05-15T12:00:00")
    assert told.label == "3 past month(s) closed"
    assert told.message is not None
    assert "2026-02 to 2026-04" in told.message and "copy" in told.message
    assert "Ready to assign do not change" in told.message
    assert _of("month_unclosed", day_13) == []
    assert _of("months_closed", day_15) == []

    alerts.attach_alert_fingerprints(day_13)
    acknowledged = {told.id: told.fingerprint or ""}
    assert _of("months_closed", alerts.filter_acknowledged_alerts(day_13, acknowledged)) == []


async def test_the_digest_carries_the_one_notice_and_not_the_info(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mail, the channels and the push carry what needs the reader: the one open-months notice,
    never the info that months were closed."""
    await _open_months(db_session, "2026-02", "2026-03", "2026-04")
    told = Alert(id="months_closed:x", kind="months_closed", severity="info", label="2 past month(s) closed", amount=2)
    real = alerts._history_health_alerts

    async def history(session: AsyncSession) -> list[Alert]:
        return [*await real(session), told]

    monkeypatch.setattr(alerts, "_history_health_alerts", history)
    with time_machine.travel(_TODAY, tick=False):
        found = await collect_active_alerts(db_session)

    assert [alert.id for alert in found if alert.kind in {"month_unclosed", "months_closed"}] == ["month_unclosed"]
