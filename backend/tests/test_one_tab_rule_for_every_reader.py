"""#1338 — a recurring payment is in the same tab for every reader.

The subscriptions card files a group by the reader's own choice first, then by the detector's
fixed-cost flag, then by its subscription flag, and what is neither is a fixed cost. The report's
recurring dataset and the copilot read the two flags alone: a payment the reader had moved to
Subscriptions stayed a fixed cost there, and a group with neither flag was in no family at all.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import from_float
from app.models.recurring_tab_override import RecurringTabOverride
from app.services.recurring_expenses import ExpenseFigures, effective_tab
from tests.test_assistant import _ask, _pin_today, _seed


def _group(key: str, *, subscription: bool, fixed: bool, monthly: float) -> SimpleNamespace:
    # The copilot reads a group's exact figures (#1849); the stub carries them as the detector does.
    month = from_float(monthly, "EUR")
    return SimpleNamespace(
        key_kind="counterparty", key_value=key, label=key, is_subscription=subscription,
        is_fixed_cost=fixed, monthly_equivalent=monthly, is_active=True,
        figures=ExpenseFigures(
            average=month, last=month, monthly_equivalent=month,
            annual_cost=from_float(monthly * 12, "EUR"), monthly_equivalent_year_ago=None,
        ),
    )


def test_the_readers_choice_then_fixed_then_subscription_then_fixed() -> None:
    moved = {("counterparty", "odido"): "subscriptions"}
    assert effective_tab(_group("odido", subscription=False, fixed=True, monthly=-30), moved) == "subscriptions"
    assert effective_tab(_group("eneco", subscription=True, fixed=True, monthly=-90), {}) == "fixed"
    assert effective_tab(_group("netflix", subscription=True, fixed=False, monthly=-15), {}) == "subscriptions"
    # Neither flag: the card files it under fixed costs, and so does every reader now.
    assert effective_tab(_group("gym", subscription=False, fixed=False, monthly=-25), {}) == "fixed"


@pytest.mark.asyncio
async def test_the_copilot_counts_the_subscription_the_reader_moved(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pin_today(monkeypatch)
    await _seed(db_session)
    groups = [
        _group("netflix", subscription=True, fixed=False, monthly=-9.99),
        _group("odido", subscription=False, fixed=True, monthly=-120.0),
    ]

    async def _detected(_s, *, reference=None, lookback_days=400, active_only=False):  # noqa: ANN001 — the detector's signature
        return groups

    monkeypatch.setattr("app.services.recurring_expenses.detect_recurring_expenses", _detected)
    db_session.add(RecurringTabOverride(key_kind="counterparty", key_value="odido", tab="subscriptions"))
    await db_session.commit()

    answer = await _ask(client, "How much do my subscriptions cost?")
    assert answer["intent"] == "subscriptions_total"
    # The card's Subscriptions tab: Netflix and the phone contract the reader moved there.
    assert answer["value"] == pytest.approx(129.99)
