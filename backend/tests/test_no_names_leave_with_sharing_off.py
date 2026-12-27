"""With sharing off, no counterparty name reaches the provider (#1350).

The setting promises "Nothing that names a shop is sent unless you asked for it". Three paths sent
names anyway: the digest's facts carried the labels of the top three alerts, and a duplicate-charge
alert is labelled with the merchant; the agent's `recurring` tool returned twelve counterparty
labels; and its `breakdown` tool is a split per merchant.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.dashboard import Alert
from app.services import assistant_agent, copilot_digest

SHOP = "Bakkerij Zonnestraal"


@pytest.mark.asyncio
async def test_the_digest_names_a_merchant_alert_by_its_kind(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    async def alerts(_db: object) -> list[Alert]:
        return [Alert(id="dup:1", kind="duplicate_charge", severity="warning", label=SHOP)]

    monkeypatch.setattr("app.services.email_alerts.collect_active_alerts", alerts)
    real = copilot_digest.get_settings()
    monkeypatch.setattr(
        copilot_digest, "get_settings",
        lambda: SimpleNamespace(**{**real.__dict__, "ASSISTANT_SHARE_TRANSACTIONS": False}),
    )
    result = await copilot_digest.build_digest(db_session, period="week")
    assert SHOP not in str(result.facts)
    assert result.facts["alerts"] == ["duplicate_charge"]
    assert result.facts["alert_count"] == 1


def test_the_recurring_list_loses_its_names() -> None:
    result = {
        "items": [{"label": SHOP, "category": "Groceries", "monthly_equivalent": 40.0}, {"label": "Streamflix", "category": None}],
        "priciest_subscription": {"label": "Streamflix", "monthly_equivalent": 12.0},
        "subscriptions_total": 12.0,
    }
    out = assistant_agent._without_counterparties(result)
    assert SHOP not in str(out) and "Streamflix" not in str(out)
    assert [item["label"] for item in out["items"]] == ["Groceries", "recurring charge 2"]
    assert out["subscriptions_total"] == 12.0


def test_the_breakdown_is_numbered_not_named() -> None:
    series = [{"label": SHOP, "value": 60.0}, {"label": "Market", "value": 40.0}]
    assert assistant_agent._breakdown_for_provider(series, share_transactions=True) == series
    hidden = assistant_agent._breakdown_for_provider(series, share_transactions=False)
    assert [s["label"] for s in hidden] == ["shop 1", "shop 2"]
    assert [s["value"] for s in hidden] == [60.0, 40.0]
