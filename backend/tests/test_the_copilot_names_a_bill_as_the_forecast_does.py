"""The copilot names an upcoming bill by the name the forecast and Safe to spend give it (#2147, item 9).

The copilot's bills answer labelled each bill with the detector's raw label, while the forecast's
upcoming list and Safe to spend resolve it through the merchant display names
(`_resolve_merchant_display_maps`): the card said "Spotify" and the copilot "SpotifyAB" for the same
bill. The answer now resolves its names through the same map. The clock stands at noon on 10 June
2026; the first case was red on the code before the change.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import assistant

pytestmark = pytest.mark.asyncio

NOW = "2026-06-10 12:00:00"
TODAY = date(2026, 6, 10)


async def _weekly_spotify(db: AsyncSession) -> None:
    db.add(Account(id="acc_2147_names", iban="NL91ABNA0000021475", name="Payment 2147n", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all([
        Transaction(id=f"t2147_n{n}", account_id="acc_2147_names", booking_date=TODAY - timedelta(days=days),
                    value_date=TODAY - timedelta(days=days), amount=-12.99, currency="EUR",
                    counterparty_name="SpotifyAB", counterparty_iban="NL00EXTERN0000100",
                    description="Spotify Premium", is_internal_transfer=False)
        for n, days in enumerate((20, 13, 6))
    ])
    await db.commit()


@time_machine.travel(NOW, tick=False)
async def test_the_bills_answer_says_the_forecasts_name(client: AsyncClient, db_session: AsyncSession) -> None:
    await _weekly_spotify(db_session)
    forecast = (await client.get("/api/v1/dashboard/forecast")).json()
    assert {item["label"] for item in forecast["upcoming_recurring"]} == {"Spotify"}

    answer = await assistant.execute_query(
        db_session,
        AssistantQuery(intent="upcoming_bills", period_label="this_month", date_from=date(2026, 6, 1), date_to=TODAY),
        source="test",
    )

    assert [row.label for row in answer.rows] == ["Spotify"]
