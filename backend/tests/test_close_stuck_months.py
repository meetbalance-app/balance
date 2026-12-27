"""Closing, once, the past months a close left open before #1659.

A category archived or put aside after a month it had a row in fell off the board, the close went
through the board's rows, and that row kept its month open; no month after it could close either.
The close takes such a row now, but a month stuck before that stays stuck: the scheduled close
takes only the month that just ended and the months its recording caught up.
`scripts.close_stuck_months` closes the rest. What has to hold:

  A DRY RUN WRITES NOTHING and takes no backup. It says per month, oldest first, how many rows its
  close would take and whether it would refuse and why, and never an amount or a name.
  --APPLY BACKS UP FIRST, then closes oldest first through the scheduled close's own close and
  carry, commits each month, and stops at the first that refuses. The running month stays open.
  WITHOUT A BACKUP IT CHANGES NOTHING.
  A MONTH WHOSE PLAN IS NOT RECORDED YET is left to the scheduled close, which records it first.
  A MONTH ITS CLOSE LEAVES HALF OPEN is rolled back and never said to be closed (#2186): the sweep
  lives in `budget_envelopes` now, and stops at the first refusal with its typed reason.

Every figure here is made up.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
import time_machine
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes
from app.services.budget_envelopes import PLANS_RECORDED_KEY
from scripts import _repair_backup
from scripts import close_stuck_months as tool

pytestmark = pytest.mark.asyncio

_SHOP = "cat_stuck_weekly_shop"
_HOBBY = "cat_stuck_old_hobby"
_WEDDING = "cat_stuck_wedding"
#: Mid-May: May runs, and February to April are past.
_TODAY = "2026-05-15 12:00:00"
_PAST = ("2026-02", "2026-03", "2026-04")
_RUNNING = "2026-05"
#: One month line of the script: `  2026-02  rows its close takes:   3  closes`.
_MONTH_LINE = re.compile(r"^\s+(\d{4}-\d{2})  rows its close takes:\s+(\d+)  (.+)$")


def _row(month: str, category_id: str, budgeted: float, spent: float) -> BudgetEnvelope:
    """A stored, open envelope row."""
    return BudgetEnvelope(
        id=f"env_stuck_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=spent,
        rollover_in=0.0, rollover_out=0.0, closing_balance=budgeted - spent, status="open",
    )


async def _stuck_since_february(db: AsyncSession, *, dirham_in_march: bool = False) -> None:
    """A weekly shop of 400 with a row in every month from February to May; a hobby of 50 with a
    row in February alone -- 70 spent there, 20 short -- archived since; and a wedding with a row in
    February alone -- 100 given, 60 spent -- put aside since. Before #1659 February's close left
    both of those rows open, and every month after it stayed open behind them."""
    # The test database ships budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_stuck", iban="NL91SPN0000016591", name="Payment account",
            balance=5000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=_SHOP, name="Weekly shop", monthly_budget=400.0, rollover_enabled=True))
    db.add(
        Category(
            id=_HOBBY, name="Old hobby", monthly_budget=50.0, rollover_enabled=True,
            is_archived=True,
        )
    )
    db.add(
        Category(
            id=_WEDDING, name="Wedding", monthly_budget=0.0, rollover_enabled=True,
            is_hidden_from_budgets=True,
        )
    )
    await db.flush()
    for month in (*_PAST, _RUNNING):
        db.add(_row(month, _SHOP, 400.0, 0.0))
    db.add(_row("2026-02", _HOBBY, 50.0, 70.0))
    db.add(_row("2026-02", _WEDDING, 100.0, 60.0))
    if dirham_in_march:
        # A code the test ledger has no rate for, on a board envelope: March's close refuses.
        db.add(
            Transaction(
                id="txn_stuck_aed", account_id="acc_stuck", booking_date=date(2026, 3, 12),
                value_date=date(2026, 3, 12), amount=-80.0, currency="AED", category_id=_SHOP,
                counterparty_name="Market", is_internal_transfer=False,
            )
        )
    await db.commit()


async def _run(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, *argv: str, backup_to: Path | None
) -> tuple[int, list[str]]:
    """Run the script in mid-May on the test session with this argv: its exit code, and the backups
    it asked for."""
    import app.core.database as db_module

    asked: list[str] = []

    def _backup(_url: str, tag: str) -> Path | None:
        asked.append(tag)
        return backup_to

    class _Ctx:
        async def __aenter__(self) -> AsyncSession:
            return db

        async def __aexit__(self, *_: object) -> None:
            return None

    monkeypatch.setattr(db_module, "AsyncSessionLocal", lambda: _Ctx())
    monkeypatch.setattr(tool, "take_repair_backup", _backup)
    monkeypatch.setattr(tool.sys, "argv", ["close_stuck_months", *argv])
    with time_machine.travel(_TODAY, tick=False):
        code = await tool.main()
    return code, asked


async def _statuses(db: AsyncSession) -> dict[tuple[str, str], str]:
    rows = await db.execute(
        select(BudgetEnvelope.month_key, BudgetEnvelope.category_id, BudgetEnvelope.status)
    )
    return {(month, category_id): status for month, category_id, status in rows.all()}


async def _postings(db: AsyncSession) -> int:
    count = await db.execute(select(func.count()).select_from(BudgetEnvelopePosting))
    return int(count.scalar_one())


def _verdicts(out: str) -> list[tuple[str, int, str]]:
    """(month, rows its close takes, verdict) for every month line the script printed."""
    return [
        (match.group(1), int(match.group(2)), match.group(3))
        for line in out.splitlines()
        if (match := _MONTH_LINE.match(line))
    ]


async def test_a_dry_run_writes_nothing_and_says_what_each_close_would_do(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """February closes, the archived and the put-aside row with it; March refuses on a dirham
    spend it cannot convert; April waits behind March. Said in months, counts and words, and none
    of it kept."""
    await _stuck_since_february(db_session, dirham_in_march=True)
    before = await _statuses(db_session)

    code, asked = await _run(db_session, monkeypatch, backup_to=tmp_path / "copy.db")
    out = capsys.readouterr().out

    assert (code, asked) == (0, [])
    assert not db_session.dirty
    assert await _statuses(db_session) == before
    assert set(before.values()) == {"open"}
    assert await _postings(db_session) == 0
    verdicts = _verdicts(out)
    assert [(month, rows) for month, rows, _ in verdicts] == [
        ("2026-02", 3),
        ("2026-03", 1),
        ("2026-04", 1),
    ], "oldest first, and never the running month"
    assert verdicts[0][2] == "closes"
    assert verdicts[1][2].startswith("refuses: No rate from AED into EUR")
    assert verdicts[2][2] == "refuses: 2026-03 stays open before it"
    for private in ("Weekly shop", "Old hobby", "Wedding", "Market", "400", "80", "70", "60"):
        assert private not in out, f"{private!r} is a name or an amount"


async def test_apply_backs_up_then_closes_oldest_first_and_stops_at_the_first_refusal(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """February closes and is committed, with both rows the board does not show. March refuses, so
    it and April behind it stay open, and the run says where it stopped and why."""
    await _stuck_since_february(db_session, dirham_in_march=True)

    code, asked = await _run(db_session, monkeypatch, "--apply", backup_to=tmp_path / "copy.db")
    out = capsys.readouterr().out

    assert (code, asked) == (1, ["stuckmonths"])
    statuses = await _statuses(db_session)
    assert statuses[("2026-02", _SHOP)] == "closed"
    assert statuses[("2026-02", _HOBBY)] == "closed", "the archived row closes with its month"
    assert statuses[("2026-02", _WEDDING)] == "closed", "the put-aside row closes with its month"
    assert [statuses[(month, _SHOP)] for month in ("2026-03", "2026-04", _RUNNING)] == [
        "open",
        "open",
        "open",
    ]
    verdicts = _verdicts(out)
    assert verdicts[0][2] == "closed"
    assert verdicts[2][2] == "not closed: 2026-03 stays open before it"
    assert "stopped at 2026-03: No rate from AED into EUR" in out


async def test_apply_closes_every_past_month_with_the_scheduled_carry_and_never_the_running_one(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Nothing refuses: February, March and April close in that order -- a close refuses while an
    older month is open -- and May, which runs, stays open. The hobby's shortfall stays on its
    closed row: no March row receives a carry (#2187). A second run finds nothing to close and
    takes no backup."""
    await _stuck_since_february(db_session)

    code, asked = await _run(db_session, monkeypatch, "--apply", backup_to=tmp_path / "copy.db")

    assert (code, asked) == (0, ["stuckmonths"])
    statuses = await _statuses(db_session)
    assert [statuses[(month, _SHOP)] for month in _PAST] == ["closed", "closed", "closed"]
    assert statuses[("2026-02", _HOBBY)] == statuses[("2026-02", _WEDDING)] == "closed"
    assert statuses[(_RUNNING, _SHOP)] == "open", "the running month is not over"
    shortfall = await db_session.execute(
        select(BudgetEnvelope.rollover_out, BudgetEnvelope.closing_balance).where(
            BudgetEnvelope.month_key == "2026-02", BudgetEnvelope.category_id == _HOBBY
        )
    )
    # 50 assigned less 70 spent: an archived category gets no March row, so nothing is carried.
    carried, kept = shortfall.one()
    assert (carried, kept) == (pytest.approx(0.0), pytest.approx(-20.0, abs=MONEY_EPSILON))

    code, asked = await _run(db_session, monkeypatch, "--apply", backup_to=tmp_path / "copy.db")

    assert (code, asked) == (0, []), "nothing left to close, so nothing to back up"


async def test_without_a_backup_it_changes_nothing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The copy is the repair scripts' own, taken before anything changes: when it cannot be
    taken, no month closes."""
    assert tool.take_repair_backup is _repair_backup.take_repair_backup
    await _stuck_since_february(db_session)
    before = await _statuses(db_session)

    code, asked = await _run(db_session, monkeypatch, "--apply", backup_to=None)

    assert (code, asked) == (1, ["stuckmonths"])
    assert await _statuses(db_session) == before
    assert await _postings(db_session) == 0


async def test_a_month_whose_plan_is_not_recorded_yet_is_left_to_the_scheduled_close(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The recording stands at March, so April's plan is not written yet. Closed here, April would
    get open rows from the recording afterwards; the scheduled close records it first and then
    closes it. February and March close."""
    await _stuck_since_february(db_session)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value="2026-03"))
    await db_session.commit()

    code, _asked = await _run(db_session, monkeypatch, "--apply", backup_to=tmp_path / "copy.db")
    out = capsys.readouterr().out

    assert code == 0
    statuses = await _statuses(db_session)
    assert [statuses[(month, _SHOP)] for month in _PAST] == ["closed", "closed", "open"]
    assert [month for month, _, _ in _verdicts(out)] == ["2026-02", "2026-03"]
    assert "2026-04  the scheduled close records its plan first, then closes it" in out


async def test_a_month_its_close_leaves_half_open_is_rolled_back_and_never_said_closed(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """February's close is made to miss the wedding's row. The close refuses that itself now, so
    February is rolled back -- the shop's and the hobby's rows with it -- and said not closed, and
    March and April wait behind it."""
    await _stuck_since_february(db_session)
    real = budget_envelopes.preview_month_close

    async def preview(
        db: AsyncSession, *, month_key: str, carry_deficit: bool
    ) -> budget_envelopes.ClosePreview:
        full = await real(db, month_key=month_key, carry_deficit=carry_deficit)
        return replace(full, items=[i for i in full.items if i.category_id != _WEDDING])

    monkeypatch.setattr(budget_envelopes, "preview_month_close", preview)

    code, asked = await _run(db_session, monkeypatch, "--apply", backup_to=tmp_path / "copy.db")
    out = capsys.readouterr().out

    assert (code, asked) == (1, ["stuckmonths"])
    assert set((await _statuses(db_session)).values()) == {"open"}
    assert await _postings(db_session) == 0
    verdicts = _verdicts(out)
    assert verdicts[0] == (
        "2026-02", 2, "not closed: its close leaves 1 row(s) open that it does not reach"
    )
    assert "closed: 0 of 3" in out


async def test_the_sweep_stops_at_the_first_refusal_with_its_typed_reason(
    db_session: AsyncSession,
) -> None:
    """In the module now (#2186): February closes, March refuses `no_rate` naming the dirham, and
    April waits behind it as `older_open`. Codes only, never an amount."""
    await _stuck_since_february(db_session, dirham_in_march=True)

    with time_machine.travel(_TODAY, tick=False):
        months = await budget_envelopes.past_open_months(db_session)
        outcomes = await budget_envelopes.close_months_oldest_first(db_session, months, commit=True)

    assert months == list(_PAST)
    assert [(o.month_key, o.refusal is None, o.reason, o.currencies) for o in outcomes] == [
        ("2026-02", True, None, ()),
        ("2026-03", False, "no_rate", ("AED",)),
        ("2026-04", False, "older_open", ()),
    ]
    statuses = await _statuses(db_session)
    assert [statuses[(month, _SHOP)] for month in _PAST] == ["closed", "open", "open"]


async def test_the_sweep_leaves_a_month_whose_plan_is_not_recorded(
    db_session: AsyncSession,
) -> None:
    """April's plan is not recorded: `past_open_months` names it, and the sweep does not close it."""
    await _stuck_since_february(db_session)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value="2026-03"))
    await db_session.commit()

    with time_machine.travel(_TODAY, tick=False):
        months = await budget_envelopes.past_open_months(db_session)
        outcomes = await budget_envelopes.close_months_oldest_first(db_session, months, commit=True)

    assert months == list(_PAST)
    assert [o.month_key for o in outcomes] == ["2026-02", "2026-03"]
    statuses = await _statuses(db_session)
    assert [statuses[(month, _SHOP)] for month in _PAST] == ["closed", "closed", "open"]
