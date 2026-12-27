"""Performance refactor lock-in: the two budget alert passes share one aggregation.

`detect_alerts` runs the Category⋈Transaction sum-per-category aggregation and the
`BudgetEnvelope` month load ONCE (in `_load_budget_spend`) and feeds both the overrun
and the pace scoring passes. These tests assert the dedup is behavior-preserving:

* the single query exposes BOTH bounds correctly — the whole-month total (overrun) and the
  `booking_date <= reference` run-rate cutoff (pace) — even when a category has spend booked
  both before and after the reference date within the same month;
* the emitted alerts match what the per-pass queries produced before.
"""
from __future__ import annotations

from datetime import date

import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import from_minor
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.money import money_number
from app.services import alerts as alerts_service
from app.services.alerts import _load_budget_spend, detect_alerts
from tests.test_engine import _account, _txn

# Day 15 of a 30-day month (June 2026). The budget tests travel there, so June is the month we are
# in: a recorded past month without its envelope row assigns 0, never the standing plan (#2260).
REFERENCE = date(2026, 6, 15)


async def _categorize(db_session: AsyncSession, txn_ids: list[str], category_id: str) -> None:
    for tid in txn_ids:
        obj = await db_session.get(Transaction, tid)
        assert obj is not None
        obj.category_id = category_id
    await db_session.flush()


# On the last day of June, so the charge booked after REFERENCE has happened: in the running
# month the spend window ends today (#1578).
@time_machine.travel("2026-06-30 12:00:00", tick=False)
async def test_load_budget_spend_splits_full_vs_pace_cutoff(db_session: AsyncSession) -> None:
    """The single aggregation exposes both the whole-month total and the <= reference cutoff."""
    db_session.add(Category(id="cat_split", name="Perf Split", monthly_budget=100.0))
    acc = _account("acc1", "NL00TEST0000000001")
    db_session.add(acc)
    # €40 booked before the reference, €25 booked AFTER it but still in the same month.
    db_session.add_all(
        [
            _txn("b1", acc.id, amount=-40.0, booking_date=date(2026, 6, 10)),
            _txn("b2", acc.id, amount=-25.0, booking_date=date(2026, 6, 20)),
        ]
    )
    await db_session.flush()
    await _categorize(db_session, ["b1", "b2"], "cat_split")

    rows, effective = await _load_budget_spend(db_session, REFERENCE)
    assert len(rows) == 1
    row = rows[0]
    assert row.category_id == "cat_split"
    # Whole-month total (overrun pass) includes the post-reference charge. Money in the base (#1849).
    assert row.spent_full == from_minor(6500, "EUR")
    # Run-rate cutoff (pace pass) only counts spend booked on or before the reference.
    assert row.spent_to_ref == from_minor(4000, "EUR")
    # No envelope row in June: the board's ceiling all the same, the standing 100 with nothing
    # carried in (#1578).
    assert effective == {"cat_split": from_minor(10000, "EUR")}


# On the last day of June, so the charge booked after REFERENCE has happened: in the running
# month the spend window ends today (#1578).
@time_machine.travel("2026-06-30 12:00:00", tick=False)
async def test_pace_uses_cutoff_overrun_uses_full_month(db_session: AsyncSession) -> None:
    """One query, two passes: pace reads the cutoff sum, overrun reads the whole-month sum.

    €40 by day 15 of 30 → 40% actual, 80% projected (below the 110% pace line → no pace alert).
    A post-reference €70 charge pushes the whole-month total to €110 → an overrun alert. This
    is exactly the bound difference the dedup must preserve.
    """
    db_session.add(Category(id="cat_mix", name="Perf Mix", monthly_budget=100.0))
    acc = _account("acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add_all(
        [
            _txn("m1", acc.id, amount=-40.0, booking_date=date(2026, 6, 10)),
            _txn("m2", acc.id, amount=-70.0, booking_date=date(2026, 6, 22)),
        ]
    )
    await db_session.flush()
    await _categorize(db_session, ["m1", "m2"], "cat_mix")

    alerts = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)

    overrun = [a for a in alerts if a.kind == "budget_overrun" and a.category_id == "cat_mix"]
    pace = [a for a in alerts if a.kind == "budget_pace" and a.category_id == "cat_mix"]
    assert len(overrun) == 1
    assert overrun[0].severity == "critical"  # 110% of budget
    assert money_number(overrun[0].amount) == 110.0
    # Pace projects from the cutoff (40 / 15 * 30 = 80%) → below 110% → silent.
    assert pace == []


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_pace_fires_on_the_planned_charges(db_session: AsyncSession) -> None:
    """A category below the overrun line but landing over budget still produces a pace alert.

    Since #1044 the pace is spent PLUS what is still planned this month, not a run rate: €60 by
    the 12th (60% actual, below the 90% overrun line) and a €60 debit expected on the 20th → 120%.
    """
    from tests.test_alerts import _seed_a_planned_charge

    db_session.add(Category(id="cat_pace2", name="Perf Pace", monthly_budget=100.0))
    acc = _account("acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add(_txn("p1", acc.id, amount=-60.0, booking_date=date(2026, 6, 12)))
    await db_session.flush()
    await _categorize(db_session, ["p1"], "cat_pace2")
    await _seed_a_planned_charge(
        db_session, category_id="cat_pace2", account_id=acc.id, amount=60.0, prefix="pp"
    )

    alerts = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    pace = [a for a in alerts if a.kind == "budget_pace" and a.category_id == "cat_pace2"]
    overrun = [a for a in alerts if a.kind == "budget_overrun" and a.category_id == "cat_pace2"]
    assert len(pace) == 1
    assert pace[0].severity == "warning"
    assert round(pace[0].pct or 0, 1) == 120.0
    assert overrun == []  # still below the overrun threshold


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_budget_passes_are_pure_functions(db_session: AsyncSession) -> None:
    """The scoring passes are pure over the pre-computed data (no DB access)."""
    db_session.add(Category(id="cat_pure", name="Perf Pure", monthly_budget=100.0))
    acc = _account("acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add(_txn("u1", acc.id, amount=-95.0, booking_date=date(2026, 6, 5)))
    await db_session.flush()
    await _categorize(db_session, ["u1"], "cat_pure")

    rows, effective = await _load_budget_spend(db_session, REFERENCE)

    # No session/await: these run synchronously over the loaded rows.
    overrun = alerts_service._budget_alerts(rows, effective)
    pace = alerts_service._budget_pace_alerts(rows, effective, REFERENCE)
    assert [a.kind for a in overrun] == ["budget_overrun"]
    assert overrun[0].severity == "warning"  # 95% → warning band
    # 95% actual is already >= the 90% warn line, so pace stays silent (no double-telling).
    assert pace == []


async def test_no_budget_rows_yields_no_budget_alerts(db_session: AsyncSession) -> None:
    """Empty aggregation short-circuits to no budget alerts (loader returns empty)."""
    rows, effective = await _load_budget_spend(db_session, REFERENCE)
    assert rows == []
    assert effective == {}
    assert alerts_service._budget_alerts(rows, effective) == []
    assert alerts_service._budget_pace_alerts(rows, effective, REFERENCE) == []
