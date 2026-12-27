"""The copilot names a subscription by the name the subscriptions card gives it (#2168, item 1).

The bills answer resolved its names through the merchant display names since #2147, but the
subscription total, the biggest subscription, the savings tips, the recurring costs, the agent's
`recurring` tool and the rising-cost chip still said the detector's raw label: the card and the bills
answer said "Spotify" and the subscriptions answer "SpotifyAB" for the same charge. Every one of them
now reads the same map (`_resolve_merchant_display_maps`). The clock stands at noon on 10 June 2026;
each case was red on the code before the change.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.recurring_tab_override import RecurringTabOverride
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import assistant, assistant_agent

pytestmark = pytest.mark.asyncio

NOW = "2026-06-10 12:00:00"
TODAY = date(2026, 6, 10)
IBAN = "NL00EXTERN0002168"


async def _monthly_spotify(db: AsyncSession) -> None:
    db.add(Account(id="acc_2168_subs", iban="NL91ABNA0000021681", name="Payment 2168", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all([
        Transaction(id=f"t2168_s{n}", account_id="acc_2168_subs", booking_date=day, value_date=day,
                    amount=-12.99, currency="EUR", counterparty_name="SpotifyAB", counterparty_iban=IBAN,
                    description="Spotify Premium", is_internal_transfer=False)
        for n, day in enumerate((date(2026, 2, 5), date(2026, 3, 5), date(2026, 4, 5), date(2026, 5, 5), date(2026, 6, 5)))
    ])
    db.add(RecurringTabOverride(key_kind="iban", key_value=IBAN, tab="subscriptions"))
    await db.commit()


async def _ask(db: AsyncSession, intent: str, entity: str | None = None) -> Any:
    return await assistant.execute_query(
        db,
        AssistantQuery(intent=intent, entity=entity, period_label="this_month",
                       date_from=date(2026, 6, 1), date_to=TODAY),
        source="test",
    )


@time_machine.travel(NOW, tick=False)
async def test_the_card_names_the_charge_spotify(client: AsyncClient, db_session: AsyncSession) -> None:
    """The premise: the subscriptions card says "Spotify" for the charge the bank labels "SpotifyAB"."""
    await _monthly_spotify(db_session)

    card = (await client.get("/api/v1/dashboard/recurring")).json()

    assert [item["label"] for item in card] == ["Spotify"]


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize("intent", ["subscriptions_total", "save_tips", "recurring_cost"])
async def test_a_list_of_subscriptions_says_the_cards_name(db_session: AsyncSession, intent: str) -> None:
    await _monthly_spotify(db_session)

    answer = await _ask(db_session, intent)

    assert [row.label for row in answer.rows] == ["Spotify"]


@time_machine.travel(NOW, tick=False)
async def test_the_biggest_subscription_says_the_cards_name(db_session: AsyncSession) -> None:
    await _monthly_spotify(db_session)

    answer = await _ask(db_session, "biggest_subscription")

    assert answer.entity == "Spotify"


@time_machine.travel(NOW, tick=False)
async def test_a_named_recurring_cost_says_the_cards_name(db_session: AsyncSession) -> None:
    await _monthly_spotify(db_session)

    answer = await _ask(db_session, "recurring_cost", entity="SpotifyAB")

    assert (answer.understood, answer.entity) == (True, "Spotify")


@time_machine.travel(NOW, tick=False)
async def test_the_agents_recurring_tool_says_the_cards_name(db_session: AsyncSession) -> None:
    await _monthly_spotify(db_session)

    result = await assistant_agent._recurring_list(db_session, TODAY)

    assert [item["label"] for item in result["items"]] == ["Spotify"]
    assert result["most_expensive_subscription"]["label"] == "Spotify"


@time_machine.travel(NOW, tick=False)
async def test_the_rising_cost_chip_says_the_cards_name(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def detect(_db: AsyncSession, **_kwargs: Any) -> list[Any]:
        figures = SimpleNamespace(monthly_equivalent=Money(Decimal("14.99"), "EUR"),
                                  monthly_equivalent_year_ago=Money(Decimal("12.99"), "EUR"))
        return [SimpleNamespace(is_active=True, figures=figures, label="SpotifyAB")]

    monkeypatch.setattr(assistant, "detect_recurring_expenses", detect)

    chips = [chip for chip in await assistant.dynamic_suggestions(db_session, TODAY) if chip.intent == "recurring_rise"]

    assert [chip.params["name"] for chip in chips if chip.params] == ["Spotify"]
    # The question it sends keeps the stored label, the one the local parser finds the charge by.
    assert [chip.example for chip in chips] == ["Why is SpotifyAB costing more per year?"]
