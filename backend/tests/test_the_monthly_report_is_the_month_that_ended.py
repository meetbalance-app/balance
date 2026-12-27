"""The monthly report on the 1st is the month that ended, against the one before it (#1627).

The scheduler sends it at 08:30 on the 1st, and it read "this month so far": one morning of the new
month, set against the whole of the last one. Rent booked that morning became the month's spending,
"down 45%" on the month before, and a morning with nothing booked yet sent no report at all.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timezone import local_tz
from app.models.account import Account
from app.models.notification_channel import NotificationChannel
from app.models.transaction import Transaction
from app.services import assistant, copilot_digest
from app.services import notification_channels as nc

pytestmark = pytest.mark.asyncio

# When the scheduler runs it: the 1st at 08:30, Europe/Amsterdam (`monthly_report` in `main.py`).
_THE_FIRST = datetime(2026, 10, 1, 8, 30, tzinfo=local_tz())


async def _ledger(db: AsyncSession, *, rent_on_the_first: bool) -> None:
    """August spends 2,000; September spends 2,200 and takes in 3,000; October's rent is optional."""
    db.add(Account(id="acc_1627", iban="NL00RPRT000001627", name="Current", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    rows = [
        (date(2026, 8, 1), -1200.0, "cat_fixed_costs"),
        (date(2026, 8, 12), -800.0, "cat_groceries"),
        (date(2026, 9, 1), -1200.0, "cat_fixed_costs"),
        (date(2026, 9, 10), -400.0, "cat_groceries"),
        (date(2026, 9, 20), -600.0, "cat_groceries"),
        (date(2026, 9, 25), 3000.0, "cat_salary"),
    ]
    if rent_on_the_first:
        rows.append((date(2026, 10, 1), -1200.0, "cat_fixed_costs"))
    db.add_all(
        Transaction(id=f"t1627_{n}", account_id="acc_1627", booking_date=day, value_date=day,
                    amount=amount, currency="EUR", category_id=category)
        for n, (day, amount, category) in enumerate(rows)
    )
    await db.flush()


async def _dispatch(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> tuple[int, list[dict[str, str]]]:
    """Run the monthly dispatch the scheduler runs, and catch what it hands the channels.

    A channel lists the report, because a digest no channel wants is not built (#2070)."""
    db.add(NotificationChannel(name="Mail", target_encrypted="x", triggers="monthly_report"))
    await db.flush()
    sent: list[dict[str, str]] = []

    async def _capture(
        _db: AsyncSession, *, trigger: str, title: str, body: str, url: str | None = None
    ) -> int:
        sent.append({"trigger": trigger, "title": title, "body": body})
        return 1

    monkeypatch.setattr(nc, "dispatch_apprise_notification", _capture)
    count = await copilot_digest.dispatch_digest(
        db, period="month", trigger=nc.TRIGGER_MONTHLY_REPORT
    )
    return count, sent


@time_machine.travel(_THE_FIRST, tick=False)
async def test_the_report_is_september_and_leaves_the_rent_of_1_october_out(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The morning of 1 October holds the rent. The report is September against August: 3,000 in,
    2,200 out, up 10% - not 1,200 out over one morning, set against all of September."""
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: None)
    await _ledger(db_session, rent_on_the_first=True)

    digest = await copilot_digest.build_digest(db_session, period="month", closed=True)
    count, sent = await _dispatch(db_session, monkeypatch)

    assert (digest.facts["from"], digest.facts["to"]) == ("2026-09-01", "2026-09-30")
    assert digest.facts["income"] == pytest.approx(3000.0)
    assert digest.facts["expenses"] == pytest.approx(2200.0)
    assert digest.facts["prev_expenses"] == pytest.approx(2000.0)
    assert digest.facts["expense_change_pct"] == pytest.approx(10.0)
    assert count == 1
    assert sent[0]["trigger"] == nc.TRIGGER_MONTHLY_REPORT
    assert sent[0]["title"] == "Last month: net +€800"
    assert "you brought in €3,000 and spent €2,200" in sent[0]["body"]
    assert "Spending is up 10% versus the previous month." in sent[0]["body"]


@time_machine.travel(_THE_FIRST, tick=False)
async def test_the_report_goes_out_while_the_first_holds_no_booking(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing booked yet on 1 October: September still happened, and the report says so. It used
    to find nothing in the morning and send nothing."""
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: None)
    await _ledger(db_session, rent_on_the_first=False)

    count, sent = await _dispatch(db_session, monkeypatch)

    assert count == 1
    assert [message["title"] for message in sent] == ["Last month: net +€800"]


@time_machine.travel(_THE_FIRST, tick=False)
async def test_on_the_salary_cycle_the_report_is_still_the_calendar_month(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner's decision of 4 October (#1979): the report is the calendar month, as the board
    and the copilot's "last month" are, with the salary cycle on too. Paid on the 25th, it was the
    salary period from 25 August to 24 September, which held no salary at all."""
    settings = get_settings()
    monkeypatch.setattr(settings, "SALARY_CYCLE_ENABLED", True)
    monkeypatch.setattr(settings, "SALARY_DAY_AUTO", False)
    monkeypatch.setattr(settings, "SALARY_DAY", 25)
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: None)
    await _ledger(db_session, rent_on_the_first=True)

    digest = await copilot_digest.build_digest(db_session, period="month", closed=True)
    count, sent = await _dispatch(db_session, monkeypatch)

    last_month = assistant.period_for_label("last_month", _THE_FIRST.date())
    assert (digest.facts["from"], digest.facts["to"]) == tuple(day.isoformat() for day in last_month)
    assert (digest.facts["from"], digest.facts["to"]) == ("2026-09-01", "2026-09-30")
    assert digest.facts["income"] == pytest.approx(3000.0)
    assert digest.facts["expenses"] == pytest.approx(2200.0)
    assert digest.facts["prev_expenses"] == pytest.approx(2000.0)
    assert count == 1
    assert sent[0]["title"] == "Last month: net +€800"
