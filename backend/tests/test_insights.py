"""Tests for the deterministic insights engine (app.services.insights).

Each analyzer is exercised in isolation against a tiny seeded dataset so the discovery logic
(price creep, double charge, spending velocity) is verified independently of the copilot.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.insights import detect_insights
from tests.conftest import BaseCurrency


@pytest.fixture(autouse=True)
def _on_both_bases(base_currency: BaseCurrency) -> None:
    """Every test here runs with EUR and with USD as the base, its rows in that base (#1849)."""
    global _BASE
    _BASE = base_currency.code


_BASE = "EUR"


def _account(db: AsyncSession) -> Account:
    acc = Account(id="acc_ins", iban="NL00INS0000000001", name="Main", balance=0.0,
                  currency=_BASE, is_active=True, is_manual=False, is_own_account=True)
    db.add(acc)
    return acc


@pytest.mark.asyncio
async def test_price_creep_flags_indexed_recurring_bill(db_session: AsyncSession) -> None:
    """A mandate-backed monthly bill that stepped from €30 to €36 a year ago surfaces as a
    price_creep insight with the year-over-year percentage."""
    _account(db_session)
    # 13 monthly payments; the first six at €30, then a step up to €36.
    start = date(2025, 5, 15)
    for i in range(13):
        m = start.month + i
        y = start.year + (m - 1) // 12
        booking = date(y, (m - 1) % 12 + 1, 15)
        db_session.add(Transaction(
            id=f"vit{i}", account_id="acc_ins", booking_date=booking, value_date=booking,
            amount=(-30.00 if i < 6 else -36.00), currency=_BASE,
            counterparty_name="Vitens", sepa_mandate_ref="MND-VITENS-001",
            is_internal_transfer=False,
        ))
    await db_session.commit()

    insights = await detect_insights(db_session, reference=date(2026, 6, 1), limit=12)
    creep = [i for i in insights if i.kind == "price_creep"]
    assert len(creep) == 1
    assert creep[0].merchant == "Vitens"
    assert creep[0].evidence["old_amount"] == pytest.approx(30.0)
    assert creep[0].evidence["new_amount"] == pytest.approx(36.0)
    assert creep[0].metric == pytest.approx(20.0, abs=0.5)  # +20%
    assert creep[0].severity == "warning"  # ≥10%


@pytest.mark.asyncio
async def test_duplicate_charge_promoted_out_of_insights(db_session: AsyncSession) -> None:
    """The same merchant billed an identical amount twice within a week is a possible double charge.
    It is now promoted to an actionable ALERT (A2), so the detector still finds it but it no longer
    appears in the passive insights feed — told once, in the channel where you can act on it."""
    from app.services.insights import duplicate_charge_signals

    _account(db_session)
    for idx, day in enumerate((10, 12)):
        db_session.add(Transaction(
            id=f"dup{idx}", account_id="acc_ins", booking_date=date(2026, 6, day),
            value_date=date(2026, 6, day), amount=-40.00, currency=_BASE,
            counterparty_name="MediaMarkt", is_internal_transfer=False,
        ))
    await db_session.commit()

    signals = await duplicate_charge_signals(db_session, reference=date(2026, 6, 22))
    assert len(signals) == 1
    assert signals[0].metric == pytest.approx(40.0)
    assert signals[0].evidence["days_apart"] == 2

    insights = await detect_insights(db_session, reference=date(2026, 6, 22), limit=12)
    assert not [i for i in insights if i.kind == "duplicate_charge"]


@pytest.mark.asyncio
async def test_category_trend_flags_sustained_acceleration(db_session: AsyncSession) -> None:
    """A category spending ~€50/month earlier and ~€120/month in each recent month is a rising-trend
    insight; a single spike would not qualify (each recent month must clear the old average)."""
    _account(db_session)
    db_session.add(Category(id="cat_dining_trend", name="DiningTrend"))
    await db_session.flush()
    # 6 complete months before reference month 2026-06: 2025-12 … 2026-05, the ledger seen from
    # the 1st of the first of them (#1713).
    schedule = {
        (2025, 12): -50.0, (2026, 1): -50.0, (2026, 2): -50.0,
        (2026, 3): -120.0, (2026, 4): -120.0, (2026, 5): -120.0,
    }
    for n, ((y, m), amt) in enumerate(schedule.items()):
        db_session.add(Transaction(
            id=f"din{n}", account_id="acc_ins", booking_date=date(y, m, 1),
            value_date=date(y, m, 1), amount=amt, currency=_BASE,
            category_id="cat_dining_trend", counterparty_name="Restaurant", is_internal_transfer=False,
        ))
    await db_session.commit()

    insights = await detect_insights(db_session, reference=date(2026, 6, 15), limit=12)
    trend = [i for i in insights if i.kind == "category_trend"]
    assert len(trend) == 1
    assert trend[0].category_name == "DiningTrend"
    assert trend[0].evidence["prior_monthly"] == pytest.approx(50.0)
    assert trend[0].evidence["recent_monthly"] == pytest.approx(120.0)


@pytest.mark.asyncio
async def test_flat_recurring_bill_is_not_flagged(db_session: AsyncSession) -> None:
    """A steady, unchanged recurring bill produces no price-creep noise."""
    _account(db_session)
    start = date(2025, 5, 15)
    for i in range(13):
        m = start.month + i
        y = start.year + (m - 1) // 12
        booking = date(y, (m - 1) % 12 + 1, 15)
        db_session.add(Transaction(
            id=f"flat{i}", account_id="acc_ins", booking_date=booking, value_date=booking,
            amount=-33.00, currency=_BASE, counterparty_name="Vitens",
            sepa_mandate_ref="MND-FLAT-001", is_internal_transfer=False,
        ))
    await db_session.commit()

    insights = await detect_insights(db_session, reference=date(2026, 6, 1), limit=12)
    assert [i for i in insights if i.kind == "price_creep"] == []


# ── salary_delay: the observation reads the pay day Balance detected ─────────────────────────────
#
# #130. `dashboard_trends.get_insights` read `settings.SALARY_DAY` straight — the stored default,
# 25 — while `salary_cycle.resolve_anchor` is what turns history into the day the salary actually
# lands. Salary arriving on the 28th therefore made the observation fire three working days after
# the 25th, before anything was late.
#
# BOTH HALVES ARE HERE ON PURPOSE. A test that only asserts "no insight" passes just as well when
# the whole endpoint returns nothing, which is the vacuity this file has been bitten by before. The
# second case seeds the identical shape with the salary landing on the 25th, where the observation
# SHOULD fire, in the same harness on the same date.
def _salary_history(db: AsyncSession, *, day: int, months: int = 5) -> None:
    """Salary on `day` for the months before August 2026 — enough for the detector to commit."""
    for i in range(months):
        month = 8 - months + i  # …, 4, 5, 6, 7
        booking = date(2026, month, day)
        db.add(Transaction(
            id=f"sal{day}_{i}", account_id="acc_ins", booking_date=booking, value_date=booking,
            amount=2500.00, currency=_BASE, counterparty_name="Employer BV",
            category_id="cat_salary", is_internal_transfer=False,
        ))


@pytest.mark.asyncio
async def test_salary_delay_reads_the_detected_pay_day(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Salary lands on the 28th, the stored day is still 25, and nothing is late on the 31st."""
    from app.api.v1.endpoints import dashboard_trends

    _account(db_session)
    _salary_history(db_session, day=28)
    await db_session.commit()

    monkeypatch.setattr(dashboard_trends, "today_local", lambda: date(2026, 8, 31))
    insights = await dashboard_trends.get_insights(db=db_session)

    late = [i for i in insights if i.type == "salary_delay"]
    assert late == [], (
        "the detected pay day is the 28th, so on the 31st the salary is one working day out — "
        "reading the stored 25 makes it four and fires"
    )


@pytest.mark.asyncio
async def test_salary_delay_still_fires_when_the_pay_day_really_has_passed(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same harness, the same date, salary on the 25th: the observation must still speak."""
    from app.api.v1.endpoints import dashboard_trends

    _account(db_session)
    _salary_history(db_session, day=25)
    await db_session.commit()

    monkeypatch.setattr(dashboard_trends, "today_local", lambda: date(2026, 8, 31))
    insights = await dashboard_trends.get_insights(db=db_session)

    late = [i for i in insights if i.type == "salary_delay"]
    assert len(late) == 1, "with the pay day on the 25th and nothing received, this IS late"
    assert late[0].params["days"] >= 3


# ── #763: a claim waits for the observations it rests on ─────────────────────────────────────────


def _debits(db: AsyncSession, *, count: int, first: date, large: float) -> None:
    """`count` everyday debits of 20, one per day from `first`, the last of them `large`."""
    from datetime import timedelta

    for i in range(count):
        booking = first + timedelta(days=i)
        db.add(Transaction(
            id=f"deb{i}", account_id="acc_ins", booking_date=booking, value_date=booking,
            amount=-(large if i == count - 1 else 20.0), currency=_BASE,
            counterparty_name="ALBERT HEIJN" if i == count - 1 else "Bakker", is_internal_transfer=False,
        ))


@pytest.mark.asyncio
async def test_six_debits_have_no_normal_to_call_one_large(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three days of a new ledger: the largest of six debits was "Large debit" every time."""
    from app.api.v1.endpoints import dashboard_trends

    _account(db_session)
    _debits(db_session, count=6, first=date(2026, 8, 28), large=43.0)
    await db_session.commit()
    monkeypatch.setattr(dashboard_trends, "today_local", lambda: date(2026, 8, 31))

    insights = await dashboard_trends.get_insights(db=db_session)
    assert [i for i in insights if i.type == "large_debit"] == []


@pytest.mark.asyncio
async def test_twelve_debits_do_have_a_normal(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other half, same harness: with the floor met the large one is still called large."""
    from app.api.v1.endpoints import dashboard_trends

    _account(db_session)
    _debits(db_session, count=12, first=date(2026, 8, 20), large=400.0)
    await db_session.commit()
    monkeypatch.setattr(dashboard_trends, "today_local", lambda: date(2026, 8, 31))

    insights = await dashboard_trends.get_insights(db=db_session)
    large = [i for i in insights if i.type == "large_debit"]
    assert len(large) == 1 and large[0].params["name"] == "ALBERT HEIJN"


@pytest.mark.asyncio
async def test_no_salary_is_late_for_a_day_nobody_observed(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fresh ledger past the 25th with no salary row: in auto mode the day is the configured
    default, which the detector has not confirmed, so nothing is called late."""
    from app.api.v1.endpoints import dashboard_trends

    _account(db_session)
    _debits(db_session, count=3, first=date(2026, 8, 28), large=20.0)
    await db_session.commit()
    monkeypatch.setattr(dashboard_trends, "today_local", lambda: date(2026, 8, 31))

    insights = await dashboard_trends.get_insights(db=db_session)
    assert [i for i in insights if i.type == "salary_delay"] == []


@pytest.mark.asyncio
async def test_a_pay_day_the_reader_pinned_is_one_a_salary_can_be_late_for(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same fresh ledger, with auto detection off: the reader stated the 25th, so it speaks."""
    from app.api.v1.endpoints import dashboard_trends
    from app.core.config import get_settings

    _account(db_session)
    _debits(db_session, count=3, first=date(2026, 8, 28), large=20.0)
    await db_session.commit()
    monkeypatch.setattr(dashboard_trends, "today_local", lambda: date(2026, 8, 31))
    monkeypatch.setattr(get_settings(), "SALARY_DAY_AUTO", False)

    insights = await dashboard_trends.get_insights(db=db_session)
    late = [i for i in insights if i.type == "salary_delay"]
    assert len(late) == 1 and late[0].params["days"] >= 3
