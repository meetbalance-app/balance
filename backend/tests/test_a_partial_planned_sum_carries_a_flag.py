"""A planned sum that leaves out an unpriced charge says so (#1781, named in #1709).

`planned_amount` adds up the planned charges that have a EUR price; one with no rate is counted in
`planned_count` and listed with a null amount (#1581), and the sum is then a part. The row carried
that part with nothing to tell it from the whole, so a reader saw EUR 210 planned where EUR 210
and an unknown amount were coming. `planned_unmeasured` is that flag, as `unmeasured` is on the
Insights page's categories. Every calendar day is derived from `today_local()`.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.category import Category
from app.schemas.budget_envelope import PlannedChargeRead
from app.services import budget_planned
from app.services.recurring_expenses import RecurringExpenseGroup
from tests.recurring_stub import figures

pytestmark = pytest.mark.asyncio

_CID = "cat_bills_1781"


def _bill(label: str, amount: float | None, *, today: date) -> RecurringExpenseGroup:
    """A monthly bill on ``_CID`` due today, its last payment a month ago. ``amount`` None is one no
    rate converts, as the detector reports it: dates and count kept, figures None."""
    return RecurringExpenseGroup(
        key_kind="name", key_value=label.lower(), label=label, counterparty_iban=None,
        category_id=_CID, category_name=None, cadence="monthly", occurrences=3,
        first_date=today - timedelta(days=90), last_date=today - timedelta(days=30),
        next_expected_date=today, is_active=True, amount_trend=None, confidence=0.9,
        is_subscription=False, is_fixed_cost=True,
        unconvertible_currency="XYZ" if amount is None else None, figures=figures(amount),
    )


async def _row(client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch,
               bills: list[RecurringExpenseGroup]) -> dict:
    db.add(Category(id=_CID, name="Bills 1781", monthly_budget=300.0))
    await db.commit()

    async def detected(*_args: object, **_kwargs: object) -> list[RecurringExpenseGroup]:
        return bills

    monkeypatch.setattr(budget_planned, "detect_recurring_expenses", detected)
    today = today_local()
    board = (await client.get("/api/v1/budgets/envelopes",
                              params={"month_key": f"{today.year:04d}-{today.month:02d}"})).json()
    return next(item for item in board["items"] if item["category_id"] == _CID)


async def test_a_sum_without_an_unpriced_charge_says_it_is_partial(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Energy 210 and a streaming bill no rate converts: 210 is what has a price, not what is
    coming."""
    today = today_local()
    row = await _row(client, db_session, monkeypatch,
                     [_bill("Energy", 210.0, today=today), _bill("Streaming", None, today=today)])

    assert row["planned_count"] == 2
    assert row["planned_amount"] == pytest.approx(210.0)
    assert row["planned_unmeasured"] is True
    assert row["expected_end_of_month"] is None


async def test_a_sum_of_priced_charges_is_whole(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: Energy alone is the whole of what is coming."""
    row = await _row(client, db_session, monkeypatch, [_bill("Energy", 210.0, today=today_local())])

    assert row["planned_amount"] == pytest.approx(210.0)
    assert row["planned_unmeasured"] is False


async def test_an_unpriced_charge_is_a_null_the_schema_allows(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unpriced charge stands with a null amount (#1581), and the published schema says it may
    (#1790): it called the field a plain number, so `types.ts`, which reads the null, stood as a
    difference against it in the shape gate."""
    today = today_local()
    row = await _row(client, db_session, monkeypatch,
                     [_bill("Energy", 210.0, today=today), _bill("Streaming", None, today=today)])

    amounts = {charge["name"]: charge["amount"] for charge in row["planned_charges"]}
    assert amounts["Energy"] == pytest.approx(210.0)
    assert amounts["Streaming"] is None
    field = PlannedChargeRead.model_json_schema(mode="serialization")["properties"]["amount"]
    assert {"type": "null"} in field.get("anyOf", []), field
