"""Tests for the derived dashboard alerts overview (F5)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.auth import AuthUser
from app.models.category import Category
from app.models.dashboard_alert_acknowledgement import DashboardAlertAcknowledgement
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.dashboard import SyncStatus
from app.schemas.money import money_number
from app.services import alerts as alerts_service
from app.services.alerts import detect_alerts
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency
from tests.test_engine import _account, _txn

# The budget tests read June as the month we are in, so they travel there: a recorded past month
# without its envelope row assigns 0, never the standing plan (#2260).
REFERENCE = date(2026, 6, 15)


def _m(base: str, text: str) -> Money:
    """An alert's money (#1850): `Money` in the base."""
    return Money(Decimal(text), base)


@pytest.fixture
async def base(db_session: AsyncSession, base_currency: BaseCurrency) -> str:
    """The base of a test that compares amounts, run with EUR and with USD (#1849): its rows are in
    it, and the dollar's quote is seeded for the paths that still convert through the euro."""
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    await db_session.commit()
    return str(base_currency)


def _acc(base: str, id_: str, iban: str) -> Account:
    account = _account(id_, iban)
    account.currency = base
    return account


def _tx(base: str, id_: str, account_id: str, amount: float, booking_date: date, **kwargs: Any) -> Transaction:
    row = _txn(id_, account_id, amount, booking_date, **kwargs)
    row.currency = base
    return row


def test_low_disk_alert(monkeypatch) -> None:
    from collections import namedtuple

    from app.services import disk_space

    usage = namedtuple("usage", "total used free")
    # Bytes, not units: the absolute floor (#1111) is 2 GiB free, so a 100-byte disk would trip it
    # whatever the share says. A 100 GiB disk keeps the share the only variable in this test.
    gib = disk_space.GIB
    # 96% used → critical (>= 95%); free shown in the message.
    monkeypatch.setattr(disk_space.shutil, "disk_usage", lambda _p: usage(100 * gib, 96 * gib, 4 * gib))
    out = alerts_service._low_disk_alerts()
    assert len(out) == 1 and out[0].kind == "low_disk" and out[0].severity == "critical"
    # 92% used → warning (>= threshold 90%, < 95%).
    monkeypatch.setattr(disk_space.shutil, "disk_usage", lambda _p: usage(100 * gib, 92 * gib, 8 * gib))
    assert alerts_service._low_disk_alerts()[0].severity == "warning"
    # Comfortable disk → no alert.
    monkeypatch.setattr(disk_space.shutil, "disk_usage", lambda _p: usage(100 * gib, 50 * gib, 50 * gib))
    assert alerts_service._low_disk_alerts() == []


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_budget_overrun_critical(db_session: AsyncSession, base: str) -> None:
    db_session.add(
        Category(id="cat_food", name="F5 Budget Boodschappen", monthly_budget=100.0)
    )
    acc = _acc(base, "acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add_all(
        [
            _tx(base, "t1", acc.id, amount=-80.0, booking_date=date(2026, 6, 3)),
            _tx(base, "t2", acc.id, amount=-45.0, booking_date=date(2026, 6, 10)),
        ]
    )
    await db_session.flush()
    from app.models.transaction import Transaction

    for tid in ("t1", "t2"):
        obj = await db_session.get(Transaction, tid)
        assert obj is not None
        obj.category_id = "cat_food"
    await db_session.flush()

    alerts = await detect_alerts(
        db_session, low_balance_threshold=0.0, reference=REFERENCE
    )

    budget = [a for a in alerts if a.kind == "budget_overrun"]
    assert len(budget) == 1
    a = budget[0]
    assert a.severity == "critical"
    assert a.category_id == "cat_food"
    assert a.amount == _m(base, "125.00")
    assert a.limit == _m(base, "100.00")
    assert round(a.pct or 0, 1) == 125.0


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_budget_warning_between_90_and_100(db_session: AsyncSession, base: str) -> None:
    db_session.add(
        Category(id="cat_fun", name="Vrije tijd", monthly_budget=100.0)
    )
    acc = _acc(base, "acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add(
        _tx(
            base,
            "t1",
            acc.id,
            amount=-95.0,
            booking_date=date(2026, 6, 5),
        )
    )
    await db_session.flush()
    from app.models.transaction import Transaction

    obj = await db_session.get(Transaction, "t1")
    assert obj is not None
    obj.category_id = "cat_fun"
    await db_session.flush()

    alerts = await detect_alerts(
        db_session, low_balance_threshold=0.0, reference=REFERENCE
    )
    budget = [a for a in alerts if a.kind == "budget_overrun"]
    assert len(budget) == 1
    assert budget[0].severity == "warning"


async def _seed_a_planned_charge(
    db_session: AsyncSession, base: str = "EUR", *, category_id: str, account_id: str, amount: float, prefix: str
) -> None:
    """Four monthly debits on the 20th (February to May 2026), so on REFERENCE (15 June) the
    detector expects the next one on the 20th — still to come, inside the month."""
    from app.models.transaction import Transaction
    from app.services.recurring_expenses import invalidate_recurring_cache

    for month in (2, 3, 4, 5):
        booked = date(2026, month, 20)
        db_session.add(
            _tx(
                base,
                f"{prefix}{month}",
                account_id,
                amount=-amount,
                booking_date=booked,
                counterparty_name=f"Vaste last {prefix}",
            )
        )
    await db_session.flush()
    for month in (2, 3, 4, 5):
        obj = await db_session.get(Transaction, f"{prefix}{month}")
        assert obj is not None
        obj.category_id = category_id
    await db_session.flush()
    invalidate_recurring_cache()


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_budget_pace_projects_the_planned_charges(db_session: AsyncSession, base: str) -> None:
    """A6 on the envelope detail's definition (#1044): spent so far PLUS what is still planned this
    month, against the budget — below the overrun line but landing at 120% → a pace warning that
    names the projected figure."""
    db_session.add(Category(id="cat_pace", name="F5 Pace Energy", monthly_budget=100.0))
    acc = _acc(base, "acc1", "NL00TEST0000000001")
    db_session.add(acc)
    # €40 spent by 12 June, and an €80 debit expected on the 20th: 40 + 80 = 120% of 100.
    db_session.add(_tx(base, "p1", acc.id, amount=-40.0, booking_date=date(2026, 6, 12)))
    await db_session.flush()
    from app.models.transaction import Transaction

    obj = await db_session.get(Transaction, "p1")
    assert obj is not None
    obj.category_id = "cat_pace"
    await db_session.flush()
    await _seed_a_planned_charge(
        db_session, base, category_id="cat_pace", account_id=acc.id, amount=80.0, prefix="pp"
    )

    alerts = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    pace = [a for a in alerts if a.kind == "budget_pace"]
    assert len(pace) == 1
    assert pace[0].severity == "warning"
    assert pace[0].category_id == "cat_pace"
    assert pace[0].amount == _m(base, "120.00")  # spent + planned, the figure the detail's third line reads
    assert round(pace[0].pct or 0) == 120  # projected % of budget
    # Below 90% actual → NOT also a budget_overrun (told once).
    assert not [a for a in alerts if a.kind == "budget_overrun" and a.category_id == "cat_pace"]


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_budget_pace_is_silent_with_nothing_planned(db_session: AsyncSession, base: str) -> None:
    """THE PRICE OF ONE DEFINITION, accepted with it (her answer of 20 September 2026): a run-rate
    that would have landed at 120% says only that something was bought — with no planned charge
    there is no projection, and no alert. Until #1044 this exact seed raised one."""
    db_session.add(Category(id="cat_pace", name="F5 Pace Groceries", monthly_budget=100.0))
    acc = _acc(base, "acc1", "NL00TEST0000000001")
    db_session.add(acc)
    # €60 spent by 12 June; on REFERENCE (15 June, day 15 of 30) the old run-rate said 120%.
    db_session.add(_tx(base, "p1", acc.id, amount=-60.0, booking_date=date(2026, 6, 12)))
    await db_session.flush()
    from app.models.transaction import Transaction

    obj = await db_session.get(Transaction, "p1")
    assert obj is not None
    obj.category_id = "cat_pace"
    await db_session.flush()

    alerts = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    assert not [a for a in alerts if a.kind == "budget_pace"]


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_budget_pace_silent_when_on_track(db_session: AsyncSession, base: str) -> None:
    """No pace alert when spent plus planned lands within budget."""
    db_session.add(Category(id="cat_ok", name="F5 Pace Leisure", monthly_budget=100.0))
    acc = _acc(base, "acc1", "NL00TEST0000000001")
    db_session.add(acc)
    # €40 by 15 June and €30 still planned → 70% → on track.
    db_session.add(_tx(base, "o1", acc.id, amount=-40.0, booking_date=date(2026, 6, 10)))
    await db_session.flush()
    from app.models.transaction import Transaction

    obj = await db_session.get(Transaction, "o1")
    assert obj is not None
    obj.category_id = "cat_ok"
    await db_session.flush()
    await _seed_a_planned_charge(
        db_session, base, category_id="cat_ok", account_id=acc.id, amount=30.0, prefix="po"
    )

    alerts = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    assert not [a for a in alerts if a.kind == "budget_pace"]


async def test_duplicate_charge_alert(db_session: AsyncSession, base: str) -> None:
    """A2: an identical amount charged twice within a week → an actionable, dismissible alert."""
    acc = _acc(base, "acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add_all(
        [
            _tx(base, "d1", acc.id, amount=-40.0, booking_date=date(2026, 6, 10), counterparty_name="MediaMarkt"),
            _tx(base, "d2", acc.id, amount=-40.0, booking_date=date(2026, 6, 12), counterparty_name="MediaMarkt"),
        ]
    )
    await db_session.flush()

    alerts = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    alerts_service.attach_alert_fingerprints(alerts)
    dup = [a for a in alerts if a.kind == "duplicate_charge"]
    assert len(dup) == 1
    assert dup[0].amount == _m(base, "40.00")
    assert "MediaMarkt" in dup[0].label
    assert dup[0].fingerprint is not None  # dismissible via the acknowledge mechanism


async def test_budget_overrun_uses_envelope_effective_budget(db_session: AsyncSession, base: str) -> None:
    """The alert threshold matches the board: with €50 carried over the
    effective budget is €150, so €140 spent is a warning (93%), not the critical
    140% that the raw monthly_budget of €100 would have produced.

    The carry-over is REAL — May assigned 50 and spent nothing — because the alert reads the
    derived opening the board shows (#1020), not the stored column; the June row's own
    `opening_balance` is left at zero so a reader on the column would print 100, not 150."""
    from app.models.budget_envelope import BudgetEnvelope
    from app.models.transaction import Transaction

    db_session.add(Category(id="cat_food", name="F5 Envelope Boodschappen", monthly_budget=100.0))
    db_session.add(
        BudgetEnvelope(
            id="env_test_food_may",
            month_key="2026-05",
            category_id="cat_food",
            opening_balance=0.0,
            budgeted_amount=50.0,
            status="closed",
        )
    )
    db_session.add(
        BudgetEnvelope(
            id="env_test_food",
            month_key="2026-06",
            category_id="cat_food",
            opening_balance=0.0,
            budgeted_amount=100.0,
            status="open",
        )
    )
    acc = _acc(base, "acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add(_tx(base, "t1", acc.id, amount=-140.0, booking_date=date(2026, 6, 5)))
    await db_session.flush()
    obj = await db_session.get(Transaction, "t1")
    assert obj is not None
    obj.category_id = "cat_food"
    await db_session.flush()

    alerts = await detect_alerts(
        db_session, low_balance_threshold=0.0, reference=REFERENCE
    )
    budget = [a for a in alerts if a.kind == "budget_overrun"]
    assert len(budget) == 1
    assert budget[0].severity == "warning"
    assert budget[0].limit == _m(base, "150.00")
    assert round(budget[0].pct or 0, 1) == 93.3


@time_machine.travel("2026-06-01 12:00:00", tick=False)
async def test_budget_overrun_carries_over_before_the_month_has_a_row(
    client: AsyncClient, db_session: AsyncSession, base: str
) -> None:
    """On 1 June, before the board's GET has written June's envelope row (#1578). The stored row
    decided which categories had an envelope this month, so without one the ceiling was
    `monthly_budget` alone: 140 spent was a critical 140% of 100, while the board, once opened,
    said 150 — May's 50 carried in plus June's standing 100."""
    from app.models.budget_envelope import BudgetEnvelope
    from app.models.transaction import Transaction

    day_one = date(2026, 6, 1)
    db_session.add(Category(id="cat_food", name="F5 Day One Groceries", monthly_budget=100.0))
    db_session.add(
        BudgetEnvelope(
            id="env_day_one_food_may",
            month_key="2026-05",
            category_id="cat_food",
            opening_balance=0.0,
            budgeted_amount=50.0,
            status="closed",
        )
    )
    acc = _acc(base, "acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add(_tx(base, "t1", acc.id, amount=-140.0, booking_date=day_one))
    await db_session.flush()
    obj = await db_session.get(Transaction, "t1")
    assert obj is not None
    obj.category_id = "cat_food"
    await db_session.flush()

    overrun = await alerts_service.budget_overrun_alerts(db_session, day_one)
    assert [a.category_id for a in overrun] == ["cat_food"]
    assert overrun[0].severity == "warning"
    assert overrun[0].limit == _m(base, "150.00")

    # The board's own figure, read after the alert: June still has no row, and the GET writes none.
    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()
    row = next(item for item in board["items"] if item["category_id"] == "cat_food")
    assert money_number(overrun[0].limit) == round(row["opening_balance"] + row["budgeted_amount"], 2)


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_budget_under_90_no_alert(db_session: AsyncSession, base: str) -> None:
    db_session.add(
        Category(id="cat_fun", name="Vrije tijd", monthly_budget=100.0)
    )
    acc = _acc(base, "acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add(
        _tx(base, "t1", acc.id, amount=-50.0, booking_date=date(2026, 6, 5))
    )
    await db_session.flush()
    from app.models.transaction import Transaction

    obj = await db_session.get(Transaction, "t1")
    assert obj is not None
    obj.category_id = "cat_fun"
    await db_session.flush()

    alerts = await detect_alerts(
        db_session, low_balance_threshold=0.0, reference=REFERENCE
    )
    assert [a for a in alerts if a.kind == "budget_overrun"] == []


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_budget_overrun_alerts_matches_detect_alerts_subset(db_session: AsyncSession, base: str) -> None:
    """budget_overrun_alerts() is the TRIGGER_BUDGET-dispatch-ready subset of
    detect_alerts() -- same budget_overrun rows, no budget_pace, no other alert kinds."""
    db_session.add(Category(id="cat_food", name="F112 Budget Boodschappen", monthly_budget=100.0))
    acc = _acc(base, "acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add(_tx(base, "t1", acc.id, amount=-95.0, booking_date=date(2026, 6, 3)))
    await db_session.flush()
    from app.models.transaction import Transaction

    obj = await db_session.get(Transaction, "t1")
    assert obj is not None
    obj.category_id = "cat_food"
    await db_session.flush()

    direct = await alerts_service.budget_overrun_alerts(db_session, REFERENCE)
    via_detect = [
        a
        for a in await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
        if a.kind == "budget_overrun"
    ]

    assert len(direct) == 1
    assert direct[0].category_id == "cat_food"
    assert direct[0].severity == "warning"
    assert [a.id for a in direct] == [a.id for a in via_detect]


async def test_low_balance_alert_and_threshold_off(db_session: AsyncSession, base: str) -> None:
    checking = Account(
        id="acc_check",
        iban="NL00TEST0000000001",
        name="Betaalrekening",
        balance=12.50,
        currency=base,
        is_active=True,
    )
    savings = Account(
        id="acc_save",
        iban="NL00TEST0000000002",
        name="Spaarrekening",
        balance=5.0,
        currency=base,
        is_active=True,
        is_manual=True,
        manual_account_kind="savings",
    )
    overdrawn = Account(
        id="acc_neg",
        iban="NL00TEST0000000003",
        name="Tweede rekening",
        balance=-20.0,
        currency=base,
        is_active=True,
    )
    db_session.add_all([checking, savings, overdrawn])
    await db_session.flush()

    # Threshold off (0) → no balance alerts.
    off = await detect_alerts(
        db_session, low_balance_threshold=0.0, reference=REFERENCE
    )
    assert [a for a in off if a.kind == "low_balance"] == []

    # Threshold 50 → the current account (warning) and the overdraft (critical), not savings.
    on = await detect_alerts(
        db_session, low_balance_threshold=50.0, reference=REFERENCE
    )
    low = [a for a in on if a.kind == "low_balance"]
    ids = {a.account_id for a in low}
    assert ids == {"acc_check", "acc_neg"}
    by_id = {a.account_id: a for a in low}
    assert by_id["acc_check"].severity == "warning"
    assert by_id["acc_neg"].severity == "critical"


async def test_low_balance_auto_threshold_fires_without_config(db_session: AsyncSession, base: str) -> None:
    from app.core.timezone import today_local

    acc = Account(
        id="acc_auto",
        iban="NL00TEST0000000009",
        name="Auto rekening",
        balance=30.0,
        currency=base,
        is_active=True,
    )
    db_session.add(acc)
    today = today_local()
    # ~1200 EUR of non-internal outflow over the lookback -> weekly buffer ~100,
    # so a balance of 30 trips the auto-detected threshold even with global = 0.
    for i in range(12):
        db_session.add(_tx(base, f"t_auto_{i}", "acc_auto", -100.0, today - timedelta(days=i * 7)))
    await db_session.flush()

    alerts = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    low = [a for a in alerts if a.kind == "low_balance" and a.account_id == "acc_auto"]
    assert len(low) == 1
    assert low[0].limit is not None and money_number(low[0].limit) >= 50.0


async def test_sync_error_alerts_and_ordering(db_session: AsyncSession) -> None:
    status = SyncStatus(
        status="expired",
        days_until_expiry=0,
        last_error="Sync mislukt: timeout",
        account_errors={"acc_x": "Account-fout"},
    )

    # Add a budget warning too, so the sorting is tested.
    db_session.add(
        Category(id="cat_food", name="F5 Sync Boodschappen", monthly_budget=100.0)
    )
    acc = _account("acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add(
        _txn("t1", acc.id, amount=-95.0, booking_date=date(2026, 6, 5))
    )
    await db_session.flush()
    from app.models.transaction import Transaction

    obj = await db_session.get(Transaction, "t1")
    assert obj is not None
    obj.category_id = "cat_food"
    await db_session.flush()

    alerts = await detect_alerts(
        db_session,
        low_balance_threshold=0.0,
        sync_status=status,
        reference=REFERENCE,
    )

    kinds = [a.kind for a in alerts]
    assert "sync_error" in kinds
    # Token expiry (critical) comes first, before the budget warning.
    assert alerts[0].kind == "sync_error"
    assert alerts[0].severity == "critical"
    # Three sync alerts: token, last_error, account error.
    sync = [a for a in alerts if a.kind == "sync_error"]
    assert len(sync) == 3
    assert {a.id for a in sync} == {
        "sync:token",
        "sync:last_error",
        "sync:account:acc_x",
    }


async def test_goal_risk_alert_when_savings_pace_is_too_low(db_session: AsyncSession, base: str) -> None:
    account = Account(
        id="acc_goal_risk",
        iban="NL00TEST0000000099",
        name="Vakantiepot",
        balance=1500.0,
        currency=base,
        is_active=True,
        is_manual=True,
        manual_account_kind="savings",
        savings_goal=5000.0,
        savings_target_date=date(2026, 8, 1),
        # Kept since before the six whole months the pace averages (#1741).
        created_at=datetime(2025, 11, 1, 9, 0),
    )
    db_session.add(account)
    db_session.add(
        AccountBalanceAdjustment(
            account_id=account.id,
            old_balance=1400.0,
            new_balance=1500.0,
            delta=100.0,
            reason="manual deposit",
            created_at=datetime(2026, 5, 1, 12, 0),
        )
    )
    await db_session.commit()

    alerts = await detect_alerts(
        db_session,
        low_balance_threshold=0.0,
        reference=REFERENCE,
    )

    goal_alerts = [a for a in alerts if a.kind == "goal_risk"]
    assert len(goal_alerts) == 1
    alert = goal_alerts[0]
    assert alert.account_id == account.id
    assert alert.label == "Vakantiepot"
    assert isinstance(alert.amount, Money) and alert.amount.amount > 0
    assert isinstance(alert.limit, Money) and alert.limit.amount > alert.amount.amount
    assert alert.pct is not None and alert.pct < 100.0
    assert alert.severity in {"warning", "critical"}


async def test_goal_risk_no_alert_when_on_track(db_session: AsyncSession, base: str) -> None:
    account = Account(
        id="acc_goal_ontrack",
        iban="NL00TEST0000000098",
        name="Noodbuffer",
        balance=2200.0,
        currency=base,
        is_active=True,
        is_manual=True,
        manual_account_kind="savings",
        savings_goal=3000.0,
        savings_target_date=date(2027, 6, 1),
        # Kept since before the six whole months the pace averages (#1741).
        created_at=datetime(2025, 11, 1, 9, 0),
    )
    db_session.add(account)

    # 1200 in 6 months -> 200/mo pace; required is far below that, so on track.
    db_session.add(
        AccountBalanceAdjustment(
            account_id=account.id,
            old_balance=1000.0,
            new_balance=2200.0,
            delta=1200.0,
            reason="manual deposits",
            created_at=datetime.combine(REFERENCE - timedelta(days=20), datetime.min.time()),
        )
    )
    await db_session.commit()

    alerts = await detect_alerts(
        db_session,
        low_balance_threshold=0.0,
        reference=REFERENCE,
    )
    assert [a for a in alerts if a.kind == "goal_risk"] == []


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_filter_acknowledged_alert_same_fingerprint(
    db_session: AsyncSession, monkeypatch
) -> None:
    db_session.add(
        Category(id="cat_food", name="F5 Ack Boodschappen", monthly_budget=100.0)
    )
    acc = _account("acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add(
        _txn("t1", acc.id, amount=-95.0, booking_date=date(2026, 6, 5))
    )
    await db_session.flush()
    from app.models.transaction import Transaction

    txn = await db_session.get(Transaction, "t1")
    assert txn is not None
    txn.category_id = "cat_food"
    await db_session.flush()

    alerts = await detect_alerts(
        db_session,
        low_balance_threshold=0.0,
        reference=REFERENCE,
    )
    alerts_service.attach_alert_fingerprints(alerts)

    assert len(alerts) == 1
    fp = alerts[0].fingerprint
    assert fp is not None

    visible = alerts_service.filter_acknowledged_alerts(
        alerts,
        {alerts[0].id: fp},
    )
    assert visible == []


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_alert_ack_endpoint_hides_and_re_shows_on_change(
    client: AsyncClient,
    db_session: AsyncSession, base: str,
    monkeypatch,
) -> None:
    # The /dashboard/alerts endpoint derives its reference date from today_local();
    # pin it into the seeded month so the budget alert is evaluated for June, not the
    # real current month (which would leave the seeded data outside the window).
    monkeypatch.setattr("app.api.v1.endpoints.dashboard.today_local", lambda: REFERENCE)
    user = AuthUser(username="alerts-user", password_hash="dummy-hash")
    db_session.add(user)

    db_session.add(
        Category(id="cat_food", name="F5 Endpoint Ack", monthly_budget=100.0)
    )
    acc = _acc(base, "acc1", "NL00TEST0000000001")
    db_session.add(acc)
    db_session.add(
        _tx(base, "t1", acc.id, amount=-95.0, booking_date=date(2026, 6, 5))
    )
    await db_session.flush()
    from app.models.transaction import Transaction

    txn = await db_session.get(Transaction, "t1")
    assert txn is not None
    txn.category_id = "cat_food"
    await db_session.commit()

    first = await client.get("/api/v1/dashboard/alerts")
    assert first.status_code == 200
    alerts = first.json()
    assert len(alerts) == 1
    alert_id = alerts[0]["id"]
    fingerprint = alerts[0]["fingerprint"]
    assert fingerprint

    ack = await client.post(
        f"/api/v1/dashboard/alerts/{alert_id}/ack",
        json={"fingerprint": fingerprint},
    )
    assert ack.status_code == 204

    stored = await db_session.get(DashboardAlertAcknowledgement, (user.id, alert_id))
    assert stored is not None
    assert stored.alert_fingerprint == fingerprint

    second = await client.get("/api/v1/dashboard/alerts")
    assert second.status_code == 200
    assert second.json() == []

    txn = await db_session.get(Transaction, "t1")
    assert txn is not None
    txn.amount = -120.0
    await db_session.commit()

    third = await client.get("/api/v1/dashboard/alerts")
    assert third.status_code == 200
    reappeared = third.json()
    assert len(reappeared) == 1
    assert reappeared[0]["id"] == alert_id
    assert reappeared[0]["fingerprint"] != fingerprint


async def test_subscription_notice_alert(db_session: AsyncSession, base: str, monkeypatch) -> None:
    """A subscription with an approaching cancel-by deadline yields a notice alert."""
    from types import SimpleNamespace

    from app.models.subscription_profile import SubscriptionProfile

    # Contract ends 60 days out, 30-day notice → cancel by REFERENCE+30 (warning).
    db_session.add(
        SubscriptionProfile(
            key_kind="name",
            key_value="netflix",
            contract_end_date=REFERENCE + timedelta(days=60),
            notice_period_days=30,
            billing_cycle="monthly",
            status="active",
        )
    )
    await db_session.flush()

    async def _fake_recurring(_session, *, reference=None, lookback_days=400):  # noqa: ANN001 — a stand-in that mirrors the signature it replaces
        return [
            SimpleNamespace(
                is_subscription=True,
                key_kind="name",
                key_value="netflix",
                label="Netflix",
                figures=SimpleNamespace(annual_cost=_m(base, "215.88"), average=_m(base, "17.99")),
                is_active=True,
                next_expected_date=None,
                parts=(),
            )
        ]

    monkeypatch.setattr(
        "app.services.recurring_expenses.detect_recurring_expenses", _fake_recurring
    )

    result = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    notice = [a for a in result if a.kind == "subscription_notice"]
    assert len(notice) == 1
    assert notice[0].label == "Netflix"
    assert notice[0].amount == _m(base, "215.88") and notice[0].base_currency == base
    assert notice[0].severity == "warning"
    assert notice[0].deadline == REFERENCE + timedelta(days=30)


async def test_subscription_notice_skipped_without_contract(db_session: AsyncSession, base: str, monkeypatch) -> None:
    """No contract end / notice period → no notice alert."""
    from types import SimpleNamespace

    from app.models.subscription_profile import SubscriptionProfile

    db_session.add(SubscriptionProfile(key_kind="name", key_value="spotify", status="active"))
    await db_session.flush()

    async def _fake_recurring(_session, *, reference=None, lookback_days=400):  # noqa: ANN001 — a stand-in that mirrors the signature it replaces
        return [
            SimpleNamespace(
                is_subscription=True,
                key_kind="name",
                key_value="spotify",
                label="Spotify",
                figures=SimpleNamespace(annual_cost=_m(base, "120.00"), average=_m(base, "10.00")),
                is_active=True,
                next_expected_date=None,
                parts=(),
            )
        ]

    monkeypatch.setattr("app.services.recurring_expenses.detect_recurring_expenses", _fake_recurring)
    result = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    assert not [a for a in result if a.kind == "subscription_notice"]


# ── upcoming_bill + large_debit ────────────────────────────────────


async def test_upcoming_bill_alert_within_window(db_session: AsyncSession, base: str, monkeypatch) -> None:
    """A recurring expense due within the notice window yields an upcoming_bill alert."""
    from types import SimpleNamespace

    async def _fake_recurring(_session, *, reference=None, lookback_days=400):  # noqa: ANN001 — a stand-in that mirrors the signature it replaces
        return [
            SimpleNamespace(
                is_active=True,
                key_kind="name",
                key_value="landlord",
                label="Rent",
                figures=SimpleNamespace(average=_m(base, "1200.00"), last=_m(base, "1200.00")),
                next_expected_date=REFERENCE + timedelta(days=2),
                parts=(),
                paid_through=None,
                new_price_run=False,
                pays_a_loan=False,
            )
        ]

    monkeypatch.setattr(
        "app.services.recurring_expenses.detect_recurring_expenses", _fake_recurring
    )

    result = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    bills = [a for a in result if a.kind == "upcoming_bill"]
    assert len(bills) == 1
    assert bills[0].label == "Rent"
    assert bills[0].amount == _m(base, "1200.00")
    assert bills[0].deadline == REFERENCE + timedelta(days=2)


async def test_upcoming_bill_skipped_outside_window(db_session: AsyncSession, base: str, monkeypatch) -> None:
    from types import SimpleNamespace

    async def _fake_recurring(_session, *, reference=None, lookback_days=400):  # noqa: ANN001 — a stand-in that mirrors the signature it replaces
        return [
            SimpleNamespace(
                is_active=True,
                key_kind="name",
                key_value="landlord",
                label="Rent",
                figures=SimpleNamespace(average=_m(base, "1200.00")),
                next_expected_date=REFERENCE + timedelta(days=10),
                parts=(),
            )
        ]

    monkeypatch.setattr(
        "app.services.recurring_expenses.detect_recurring_expenses", _fake_recurring
    )

    result = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    assert not [a for a in result if a.kind == "upcoming_bill"]


async def test_upcoming_bill_skipped_when_inactive(db_session: AsyncSession, base: str, monkeypatch) -> None:
    from types import SimpleNamespace

    async def _fake_recurring(_session, *, reference=None, lookback_days=400):  # noqa: ANN001 — a stand-in that mirrors the signature it replaces
        return [
            SimpleNamespace(
                is_active=False,
                key_kind="name",
                key_value="old_gym",
                label="Old Gym",
                figures=SimpleNamespace(average=_m(base, "40.00")),
                next_expected_date=REFERENCE + timedelta(days=1),
                parts=(),
            )
        ]

    monkeypatch.setattr(
        "app.services.recurring_expenses.detect_recurring_expenses", _fake_recurring
    )

    result = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    assert not [a for a in result if a.kind == "upcoming_bill"]


@time_machine.travel("2026-06-18 12:00:00", tick=False)
async def test_the_bell_and_the_push_price_a_bill_as_the_card_does(
    client: AsyncClient, db_session: AsyncSession, base: str
) -> None:
    """#1956: one price per bill (#1578). An energy bill of 100 went up to 120 in May and is due
    again on 20 June. Safe to spend's bills set 120 aside (`projected_bill`); the bell and the push
    priced the same bill at its typical amount, the median of 100."""
    from app.services import push_notifications

    db_session.add(_acc(base, "acc_bell_price", "NL90ABNA0123456783"))
    for month, amount in ((1, -100.0), (2, -100.0), (3, -100.0), (4, -100.0), (5, -120.0)):
        db_session.add(
            _tx(base, f"t_bell_price_{month}", "acc_bell_price", amount, date(2026, month, 20),
                counterparty_name="Energie Co", counterparty_iban="NL00EXTERN0000102")
        )
    await db_session.commit()

    card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert [bill["amount"] for bill in card["bills"]] == [120.0]
    bell = [a for a in (await client.get("/api/v1/dashboard/alerts")).json() if a["kind"] == "upcoming_bill"]
    assert [a["amount"] for a in bell] == [120.0], "the bell priced the bill at its average"
    pushed = await alerts_service.upcoming_bill_alerts(db_session, date(2026, 6, 18))
    assert [push_notifications.upcoming_bill_body(a) for a in pushed] == [
        f"{pushed[0].label}: ~{push_notifications.amount_text(_m(base, '120.00'))} expected 2026-06-20"
    ]


async def test_the_bell_reads_the_readers_profile_as_the_card_does(
    db_session: AsyncSession, base: str, monkeypatch
) -> None:
    """#1956: a charge the reader keeps a profile for is priced at its last amount, also when that
    fell (`projected_bill`), as the card prices it; without a profile it stays the average."""
    from types import SimpleNamespace

    from app.models.subscription_profile import SubscriptionProfile

    db_session.add(SubscriptionProfile(key_kind="name", key_value="gym", status="active"))
    await db_session.flush()

    async def _fake_recurring(_session, *, reference=None, lookback_days=400):  # noqa: ANN001 — a stand-in that mirrors the signature it replaces
        return [
            SimpleNamespace(
                is_active=True,
                is_subscription=False,
                key_kind="name",
                key_value=key,
                label=key,
                figures=SimpleNamespace(average=_m(base, "40.00"), last=_m(base, "35.00")),
                next_expected_date=REFERENCE + timedelta(days=1),
                parts=(),
                paid_through=None,
                new_price_run=False,
                pays_a_loan=False,
            )
            for key in ("gym", "pool")
        ]

    monkeypatch.setattr("app.services.recurring_expenses.detect_recurring_expenses", _fake_recurring)
    result = await detect_alerts(db_session, low_balance_threshold=0.0, reference=REFERENCE)
    priced = {a.label: a.amount for a in result if a.kind == "upcoming_bill"}
    assert priced == {"gym": _m(base, "35.00"), "pool": _m(base, "40.00")}


async def test_detect_large_debit_transactions_finds_and_excludes(
    db_session: AsyncSession, base: str,
) -> None:
    account = _acc(base, "acc_large_debit", "NL01LARGEDEBIT0001")
    db_session.add(account)
    db_session.add_all(
        [
            _tx(base, "large_1", account.id, -600.0, REFERENCE),  # over threshold
            _tx(base, "small_1", account.id, -50.0, REFERENCE),  # under threshold
            _tx(base, "other_day", account.id, -900.0, REFERENCE - timedelta(days=1)),  # wrong day
            _tx(base, "income", account.id, 900.0, REFERENCE),  # not a debit
        ]
    )
    await db_session.flush()

    rows = await alerts_service.detect_large_debit_transactions(db_session, REFERENCE, 500.0)

    assert [r.id for r in rows] == ["large_1"]


async def test_detect_large_debit_transactions_excludes_duplicates_and_transfers(
    db_session: AsyncSession, base: str,
) -> None:
    account = _acc(base, "acc_large_debit2", "NL01LARGEDEBIT0002")
    db_session.add(account)
    survivor = _tx(base, "survivor_large", account.id, -700.0, REFERENCE)
    db_session.add(survivor)
    await db_session.flush()
    dup = _tx(base, "dup_large", account.id, -700.0, REFERENCE)
    dup.duplicate_of_id = "survivor_large"
    transfer = _tx(base, "internal_large", account.id, -800.0, REFERENCE, is_internal_transfer=True)
    db_session.add_all([dup, transfer])
    await db_session.flush()

    rows = await alerts_service.detect_large_debit_transactions(db_session, REFERENCE, 500.0)

    # Only the real survivor qualifies; the soft-merged duplicate and the internal
    # transfer are both excluded despite being over the threshold themselves.
    assert [r.id for r in rows] == ["survivor_large"]
