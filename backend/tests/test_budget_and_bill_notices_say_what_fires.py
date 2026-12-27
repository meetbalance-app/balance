"""The budget and upcoming-bill rows of the notification grid say what fires (#2026).

The grid said a budget notice goes out once a category "exceeds 100%" of its monthly budget, and an
upcoming-bill notice "2 days before" the bill is due. The daily budget check sends every row the
overrun pass finds, and that pass warns from 90%; the daily bill check sends a bill due today or on
any of the next three days. Here the figures are read from the sentences the grid shows and driven
through the two real daily jobs, so the copy and the code cannot part again; Dutch and the help grid
are held to the same figures.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.main as main
from app.core.money import Money
from app.core.timezone import today_local
from app.services import alerts, push_notifications, recurring_expenses
from app.services import notification_channels as nc

REPO_ROOT = Path(__file__).resolve().parents[2]
NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven"}


def _matrix(locale: str) -> dict[str, str]:
    messages = json.loads((REPO_ROOT / f"frontend/src/lib/i18n/messages/{locale}.json").read_text(encoding="utf-8"))
    return messages["settings"]["notifMatrix"]


def _shares() -> list[int]:
    """The shares of the budget the budget row names, lowest first."""
    found = sorted(int(share) for share in re.findall(r"(\d+)%", _matrix("en")["triggerBudgetOverflowDesc"]))
    assert found, "the budget row names no share"
    return found


def _bill_days() -> int:
    """The days ahead the upcoming-bill row names."""
    match = re.search(r"(\d+) days?", _matrix("en")["triggerUpcomingBillDesc"])
    assert match, "the upcoming-bill row names no days"
    return int(match.group(1))


def _help_row(event: str) -> str:
    """The event's row in the help's grid; the thresholds table further down has rows of its own."""
    text = (REPO_ROOT / "docs/help/notifications.md").read_text(encoding="utf-8")
    grid = text.split("## What it can tell you about", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in grid.splitlines() if line.startswith(f"| {event} |")]
    assert len(rows) == 1, f"the help grid has no single row for {event!r}"
    return rows[0]


async def _sent(monkeypatch: pytest.MonkeyPatch, check: Callable[[], Awaitable[None]]) -> list[tuple[str, str]]:
    """The (trigger, title) of each notice one run of a daily job hands the channels."""
    told: list[tuple[str, str]] = []

    async def _channels(
        _db: AsyncSession, *, trigger: str, title: str, body: str, url: str | None = None
    ) -> int:
        told.append((trigger, title))
        return 1

    async def _push(
        _db: AsyncSession, trigger: str, *, title: str, body: str, url: str = "/"
    ) -> tuple[int, int]:
        return 1, 1

    monkeypatch.setattr(nc, "dispatch_apprise_notification", _channels)
    monkeypatch.setattr(push_notifications, "send_push", _push)
    await check()
    return told


async def _budget_sent(monkeypatch: pytest.MonkeyPatch, spent: str) -> list[tuple[str, str]]:
    """What the daily budget check sends for one category that has spent `spent` of a 100.00 budget."""
    row = alerts._BudgetSpendRow(
        "groceries",
        "Groceries",
        Money(Decimal("100.00"), "EUR"),
        Money(Decimal(spent), "EUR"),
        Money(Decimal(spent), "EUR"),
    )

    async def _load(*_args: object) -> tuple[list[alerts._BudgetSpendRow], dict[str, Money | None]]:
        return [row], {}

    monkeypatch.setattr(alerts, "_load_budget_spend", _load)
    return await _sent(monkeypatch, main._scheduled_budget_check)


async def _bill_sent(monkeypatch: pytest.MonkeyPatch, days_ahead: int) -> list[tuple[str, str]]:
    """What the daily bill check sends for one recurring bill due `days_ahead` from today."""
    bill = SimpleNamespace(
        is_active=True,
        next_expected_date=today_local() + timedelta(days=days_ahead),
        key_kind="counterparty",
        key_value="rent",
        label="Rent",
        figures=None,
        parts=(),
    )

    async def _detect(*_args: object, **_kwargs: object) -> list[SimpleNamespace]:
        return [bill]

    monkeypatch.setattr(recurring_expenses, "detect_recurring_expenses", _detect)
    return await _sent(monkeypatch, main._scheduled_upcoming_bill_check)


async def test_the_first_budget_notice_goes_out_at_the_lowest_share_its_row_names(
    own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _shares()[0]
    # Both in one test: the job swallows its own failures, so a silence alone would prove nothing.
    under = await _budget_sent(monkeypatch, f"{first - 1}.99")
    at = await _budget_sent(monkeypatch, f"{first}.00")
    assert under == [], f"the row says {first}%, and a category under it was told {under}"
    assert at == [(nc.TRIGGER_BUDGET, "Budget")], at


async def test_the_row_names_the_second_notice_where_the_budget_is_exceeded(
    own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    shares = _shares()
    assert len(shares) == 2, f"the budget row names {shares}; two notices go out"
    assert await _budget_sent(monkeypatch, f"{shares[1] - 1}.99") == [(nc.TRIGGER_BUDGET, "Budget")]
    assert await _budget_sent(monkeypatch, f"{shares[1]}.00") == [(nc.TRIGGER_BUDGET, "Budget exceeded")]


async def test_a_bill_is_announced_on_each_day_its_row_names_and_not_before(
    own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    days = _bill_days()
    announced = [(nc.TRIGGER_UPCOMING_BILL, "Upcoming bill")]
    before = await _bill_sent(monkeypatch, days + 1)
    assert before == [], f"the row says {days} days, and a bill {days + 1} days out was announced"
    for days_ahead in range(days + 1):
        assert await _bill_sent(monkeypatch, days_ahead) == announced, days_ahead


def test_dutch_and_the_help_name_the_same_figures() -> None:
    shares, days = _shares(), _bill_days()
    nl = _matrix("nl")
    assert all(f"{share}%" in nl["triggerBudgetOverflowDesc"] for share in shares), nl["triggerBudgetOverflowDesc"]
    assert f"binnen {days} dagen" in nl["triggerUpcomingBillDesc"], nl["triggerUpcomingBillDesc"]
    budget_row = _help_row("Budget overrun")
    assert all(f"{share}%" in budget_row for share in shares), budget_row
    assert f"within {NUMBER_WORDS[days]} days" in _help_row("Upcoming bill")
