"""The digest says "1 thing to watch", not "1 thing(s) to watch" (#2168, item 5).

The deterministic digest wrote its alert count as "thing(s)" whatever the count, while the bills line
beside it already chose "1 bill" or "2 bills". The count now picks its own word. The first case was
red on the code before the change.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import copilot_digest

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(("labels", "sentence"), [
    (["Groceries over budget"], "1 thing to watch: Groceries over budget."),
    (["Groceries over budget", "Low balance"], "2 things to watch: Groceries over budget, Low balance."),
])
async def test_the_alert_count_picks_its_own_word(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, labels: list[str], sentence: str
) -> None:
    async def alerts(_db: AsyncSession) -> list[SimpleNamespace]:
        return [SimpleNamespace(label=label, kind="budget_overrun") for label in labels]

    monkeypatch.setattr("app.services.email_alerts.collect_active_alerts", alerts)

    digest = await copilot_digest.build_digest(db_session, period="week")

    assert digest.facts["alert_count"] == len(labels)
    assert sentence in digest.body
