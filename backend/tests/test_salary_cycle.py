from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import salary_cycle


async def _account(db_session: AsyncSession) -> Account:
    account = Account(
        id="acc_salary",
        iban="NL90ABNA0123456789",
        name="Salary Account",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()
    return account


async def _salary(db_session: AsyncSession, txn_id: str, booking: date, amount: float = 2500.0) -> None:
    db_session.add(
        Transaction(
            id=txn_id,
            account_id="acc_salary",
            booking_date=booking,
            value_date=booking,
            amount=amount,
            currency="EUR",
            category_id="cat_salary",
        )
    )
    await db_session.flush()


def test_clamp_day_february() -> None:
    assert salary_cycle.clamp_day(2026, 2, 31) == date(2026, 2, 28)
    assert salary_cycle.clamp_day(2024, 2, 31) == date(2024, 2, 29)
    assert salary_cycle.clamp_day(2026, 1, 25) == date(2026, 1, 25)


@pytest.mark.asyncio
async def test_effective_anchor_fallback_without_transaction(db_session: AsyncSession) -> None:
    await _account(db_session)
    anchor = await salary_cycle.effective_anchor(
        db_session, 2026, 5, salary_day=25, window=5
    )
    assert anchor == date(2026, 5, 25)


@pytest.mark.asyncio
async def test_effective_anchor_detects_early_salary(db_session: AsyncSession) -> None:
    await _account(db_session)
    # The salary came in 3 days early.
    await _salary(db_session, "sal_early", date(2026, 5, 22))
    anchor = await salary_cycle.effective_anchor(
        db_session, 2026, 5, salary_day=25, window=5
    )
    assert anchor == date(2026, 5, 22)


@pytest.mark.asyncio
async def test_effective_anchor_detects_late_salary(db_session: AsyncSession) -> None:
    await _account(db_session)
    await _salary(db_session, "sal_late", date(2026, 5, 28))
    anchor = await salary_cycle.effective_anchor(
        db_session, 2026, 5, salary_day=25, window=5
    )
    assert anchor == date(2026, 5, 28)


@pytest.mark.asyncio
async def test_effective_anchor_ignores_outside_window(db_session: AsyncSession) -> None:
    await _account(db_session)
    # 10 days before the expected day falls outside window=5 → fallback.
    await _salary(db_session, "sal_far", date(2026, 5, 15))
    anchor = await salary_cycle.effective_anchor(
        db_session, 2026, 5, salary_day=25, window=5
    )
    assert anchor == date(2026, 5, 25)


@pytest.mark.asyncio
async def test_effective_anchor_picks_closest_then_largest(db_session: AsyncSession) -> None:
    await _account(db_session)
    # Two candidates at the same distance (±2); the largest amount wins.
    await _salary(db_session, "sal_a", date(2026, 5, 23), amount=2000.0)
    await _salary(db_session, "sal_b", date(2026, 5, 27), amount=2600.0)
    anchor = await salary_cycle.effective_anchor(
        db_session, 2026, 5, salary_day=25, window=5
    )
    assert anchor == date(2026, 5, 27)


@pytest.mark.asyncio
async def test_period_for_month_runs_to_day_before_next_anchor(db_session: AsyncSession) -> None:
    await _account(db_session)
    await _salary(db_session, "sal_may", date(2026, 5, 24))
    await _salary(db_session, "sal_jun", date(2026, 6, 26))
    period = await salary_cycle.period_for_month(
        db_session, 2026, 5, salary_day=25, window=5, today=date(2026, 7, 1)
    )
    assert period.key == "2026-05"
    assert period.from_date == date(2026, 5, 24)
    assert period.to_date == date(2026, 6, 25)


@pytest.mark.asyncio
async def test_period_for_month_caps_at_today(db_session: AsyncSession) -> None:
    await _account(db_session)
    await _salary(db_session, "sal_may", date(2026, 5, 24))
    period = await salary_cycle.period_for_month(
        db_session, 2026, 5, salary_day=25, window=5, today=date(2026, 6, 10)
    )
    assert period.from_date == date(2026, 5, 24)
    assert period.to_date == date(2026, 6, 10)


@pytest.mark.asyncio
async def test_current_period_before_salary_uses_previous_month(db_session: AsyncSession) -> None:
    await _account(db_session)
    await _salary(db_session, "sal_may", date(2026, 5, 24))
    # Today = 20 June; the June salary (expected on the 25th) has not come in → we
    # are still in May's financial month.
    period = await salary_cycle.current_period(
        db_session, salary_day=25, window=5, today=date(2026, 6, 20)
    )
    assert period.key == "2026-05"
    assert period.from_date == date(2026, 5, 24)
    assert period.to_date == date(2026, 6, 20)


@pytest.mark.asyncio
async def test_current_period_after_salary_uses_current_month(db_session: AsyncSession) -> None:
    await _account(db_session)
    await _salary(db_session, "sal_jun", date(2026, 6, 25))
    period = await salary_cycle.current_period(
        db_session, salary_day=25, window=5, today=date(2026, 6, 28)
    )
    assert period.key == "2026-06"
    assert period.from_date == date(2026, 6, 25)
    assert period.to_date == date(2026, 6, 28)


@pytest.mark.asyncio
async def test_recent_periods_newest_first_and_contiguous(db_session: AsyncSession) -> None:
    await _account(db_session)
    period_list = await salary_cycle.recent_periods(
        db_session, salary_day=25, window=5, count=3, today=date(2026, 6, 28)
    )
    assert [p.key for p in period_list] == ["2026-06", "2026-05", "2026-04"]
    # Fallback anchors (no transactions): the 25th of every month.
    assert period_list[0].from_date == date(2026, 6, 25)
    assert period_list[1].from_date == date(2026, 5, 25)
    assert period_list[1].to_date == date(2026, 6, 24)


@pytest.mark.asyncio
async def test_year_boundary(db_session: AsyncSession) -> None:
    await _account(db_session)
    period = await salary_cycle.current_period(
        db_session, salary_day=25, window=5, today=date(2026, 1, 10)
    )
    # Before 25 Jan → the financial month of December 2025.
    assert period.key == "2025-12"
    assert period.from_date == date(2025, 12, 25)


@pytest.mark.asyncio
async def test_salary_periods_endpoint_empty_when_disabled(client, db_session: AsyncSession) -> None:
    resp = await client.get("/api/v1/dashboard/salary-periods")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_detect_salary_profile_steady_day(db_session: AsyncSession) -> None:
    await _account(db_session)
    for i, month in enumerate((1, 2, 3, 4, 5)):
        await _salary(db_session, f"sal_{i}", date(2026, month, 25))
    prof = await salary_cycle.detect_salary_profile(db_session, today=date(2026, 6, 1))
    assert prof.detected is True
    assert prof.day == 25
    assert prof.months_observed == 5
    assert 2 <= (prof.window or 0) <= 7


@pytest.mark.asyncio
async def test_detect_salary_profile_needs_three_months(db_session: AsyncSession) -> None:
    await _account(db_session)
    await _salary(db_session, "s1", date(2026, 4, 25))
    await _salary(db_session, "s2", date(2026, 5, 25))
    prof = await salary_cycle.detect_salary_profile(db_session, today=date(2026, 6, 1))
    assert prof.detected is False
    assert prof.day is None
    assert prof.months_observed == 2


@pytest.mark.asyncio
async def test_detect_salary_profile_median_resists_outlier(db_session: AsyncSession) -> None:
    await _account(db_session)
    # Four months on the 20th + one holiday-pay outlier on the 5th.
    for i, month in enumerate((1, 2, 3, 4)):
        await _salary(db_session, f"reg_{i}", date(2026, month, 20))
    await _salary(db_session, "holiday", date(2026, 5, 5), amount=4000.0)
    prof = await salary_cycle.detect_salary_profile(db_session, today=date(2026, 6, 1))
    assert prof.detected is True
    assert prof.day == 20  # median ignores the single early outlier


@pytest.mark.asyncio
async def test_resolve_anchor_auto_vs_manual(db_session: AsyncSession) -> None:
    await _account(db_session)
    for i, month in enumerate((1, 2, 3, 4)):
        await _salary(db_session, f"r_{i}", date(2026, month, 20))
    auto_day, _ = await salary_cycle.resolve_anchor(
        db_session, salary_day=25, salary_detect_window=5, salary_day_auto=True, today=date(2026, 5, 1)
    )
    assert auto_day == 20  # auto uses the detected day, not the configured 25
    manual = await salary_cycle.resolve_anchor(
        db_session, salary_day=25, salary_detect_window=5, salary_day_auto=False, today=date(2026, 5, 1)
    )
    assert manual == (25, 5)  # manual pins the configured value


@pytest.mark.asyncio
async def test_resolve_anchor_falls_back_without_history(db_session: AsyncSession) -> None:
    await _account(db_session)
    # No salary history → auto falls back to the configured value.
    result = await salary_cycle.resolve_anchor(
        db_session, salary_day=28, salary_detect_window=4, salary_day_auto=True, today=date(2026, 5, 1)
    )
    assert result == (28, 4)


@pytest.mark.asyncio
async def test_salary_detection_endpoint(client, db_session: AsyncSession) -> None:
    # Dates relative to "now" so the endpoint (which uses today_local) stays in
    # the lookback window regardless of when the suite runs.
    from app.core.timezone import today_local

    await _account(db_session)
    today = today_local()
    for i in range(1, 5):
        total = today.year * 12 + (today.month - 1) - i
        await _salary(db_session, f"e_{i}", date(total // 12, total % 12 + 1, 24))
    resp = await client.get("/api/v1/dashboard/salary-detection")
    assert resp.status_code == 200
    body = resp.json()
    assert body["detected"] is True
    assert body["detected_day"] == 24
    assert body["auto"] is True
    assert body["effective_day"] == 24
