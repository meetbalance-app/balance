"""Each part of a merged bill is shown by its display name (#2117, item 8).

A bill paid to one counterparty on days of its own is one group with `parts` (#2006), and the
upcoming lists name each part (`recurring_expenses.bills_due`). Safe to spend and the forecast
resolved the display names of the GROUPS' labels only, so a part whose label differs from its
group's was shown as the bank wrote it ("SPORTCLUB OOST AMSTERDAM NLD") where the curated name
("Sportclub Oost") belongs, and the subscriptions card could not attach it to its group. Both lists
now resolve the parts' labels too.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.merchant import Merchant, MerchantAlias
from app.services import recurring_expenses
from app.services.recurring_expenses import RecurringExpenseGroup
from tests.recurring_stub import figures

pytestmark = pytest.mark.asyncio

_NOW = "2026-08-03 12:00:00"
_TODAY = date(2026, 8, 3)
_CURATED = "Sportclub Oost"
_RAW = "SPORTCLUB OOST AMSTERDAM NLD"


def _part(label: str, due: date, amount: float) -> RecurringExpenseGroup:
    return RecurringExpenseGroup(
        key_kind="iban", key_value="NL00SPRT0002117000", label=label,
        counterparty_iban="NL00SPRT0002117000", category_id=None, category_name=None,
        cadence="monthly", occurrences=4, first_date=due - timedelta(days=120),
        last_date=due - timedelta(days=31), next_expected_date=due, is_active=True,
        amount_trend=None, confidence=0.9, is_subscription=True, is_fixed_cost=False,
        figures=figures(amount), account_id="acc_parts_2117",
    )


async def _seed(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """A merged bill: its group and first part under the curated name, its second part under the
    bank's raw label, which the merchant list knows as the curated name."""
    db.add(Account(id="acc_parts_2117", iban="NL91PAYM0002117000", name="Payment account",
                   balance=3000.0, currency="EUR", is_active=True, is_manual=False,
                   is_own_account=True))
    merchant = Merchant(clean_name=_CURATED, category_id="cat_fixed_costs", source="test")
    db.add(merchant)
    await db.flush()
    db.add(MerchantAlias(merchant_id=merchant.id, category_id="cat_fixed_costs",
                         search_string="sportclub oost", alias_type="name", source="test"))
    await db.commit()
    first, second = _part(_CURATED, date(2026, 8, 10), 20.0), _part(_RAW, date(2026, 8, 20), 15.0)
    group = _part(_CURATED, date(2026, 8, 10), 35.0)
    group.parts = (first, second)

    async def detect(_db: AsyncSession, **_kwargs: Any) -> list[RecurringExpenseGroup]:
        return [group]

    monkeypatch.setattr(recurring_expenses, "detect_recurring_expenses", detect)


@time_machine.travel(_NOW, tick=False)
async def test_safe_to_spend_names_each_part_by_its_display_name(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(db_session, monkeypatch)
    body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert [(b["label"], b["expected_date"]) for b in body["bills"]] == [
        (_CURATED, "2026-08-10"), (_CURATED, "2026-08-20"),
    ]


@time_machine.travel(_NOW, tick=False)
async def test_the_forecast_names_each_part_by_its_display_name(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(db_session, monkeypatch)
    body = (await client.get("/api/v1/dashboard/forecast")).json()
    assert [(u["label"], u["expected_date"]) for u in body["upcoming_recurring"]] == [
        (_CURATED, "2026-08-10"), (_CURATED, "2026-08-20"),
    ]
