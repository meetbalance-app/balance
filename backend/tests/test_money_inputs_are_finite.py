"""A money field refuses a number that is not one, and a budget month a year that is not (#1624).

JSON `1e999` parses to infinity. It passed every `ge=0` and `gt=0` bound on the write schemas, was
stored, and read back as null: net worth, the board's totals and Ready to assign went blank until
the row was edited. `0000-01` matched the month pattern, was stored, and then broke every board
read after it, because `date(0, 1, 1)` does not exist. Both are refused at the boundary now, before
anything is written. The HTTP cases send a raw body: a client can put these literals on the wire,
and `json.loads` accepts every one of them.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.investment import Investment
from app.schemas import tester as tester_schema
from app.schemas.account import AccountUpdate
from app.schemas.budget_envelope import (
    EnvelopeAdjustRequest,
    EnvelopeAllocateRequest,
    EnvelopeMoveRequest,
)
from app.schemas.category import CategoryCreate, CategoryRead, CategoryUpdate
from app.schemas.crypto_wallet import CryptoWalletRead
from app.schemas.investment import (
    InvestmentCreate,
    InvestmentRead,
    InvestmentSnapshotCreate,
    InvestmentSnapshotRead,
    InvestmentSnapshotUpdate,
    InvestmentUpdate,
)
from app.schemas.manual_asset import (
    ManualAssetCreate,
    ManualAssetRead,
    ManualAssetUpdate,
    ManualAssetValuationCreate,
    ManualAssetValuationRead,
    ManualAssetValuationUpdate,
)
from app.schemas.money import base_context
from app.schemas.rule import RuleRead, RuleTestSample
from app.schemas.transaction import TransactionUpdate
from app.services import exact_figures
from app.services.budget_envelopes import (
    month_bounds,
    normalize_month_key,
    shift_month_key,
    suggested_allocations,
)

_JSON = {"Content-Type": "application/json"}
_STAMP = "2026-06-01T09:00:00"
_STORED = {"created_at": _STAMP, "updated_at": _STAMP}
_ENVELOPE = {"month_key": "2026-06", "category_id": "cat_groceries"}
_MOVE = {"month_key": "2026-06", "from_category_id": "cat_groceries", "to_category_id": "cat_dining"}
_INVESTMENT_MONEY = ("quantity", "current_value", "cost_basis", "expected_monthly_payout")

# (write schema, the money field, the rest of a payload that is valid without it)
_MONEY_INPUTS: list[tuple[type[BaseModel], str, dict[str, Any]]] = [
    (EnvelopeAllocateRequest, "amount", _ENVELOPE),
    (EnvelopeAdjustRequest, "amount", _ENVELOPE),
    (EnvelopeMoveRequest, "amount", _MOVE),
    *[(InvestmentCreate, field, {"name": "Fund"}) for field in _INVESTMENT_MONEY],
    *[(InvestmentUpdate, field, {}) for field in _INVESTMENT_MONEY],
    (InvestmentSnapshotCreate, "value_eur", {"snapshot_date": "2026-06-19"}),
    (InvestmentSnapshotUpdate, "value_eur", {}),
    (ManualAssetCreate, "current_value", {"name": "Home"}),
    (ManualAssetUpdate, "current_value", {}),
    (ManualAssetValuationCreate, "value", {"as_of": "2026-06-21"}),
    (ManualAssetValuationUpdate, "value", {}),
    (AccountUpdate, "savings_goal", {}),
    (CategoryCreate, "monthly_budget", {"name": "Groceries"}),
    (CategoryCreate, "target_amount", {"name": "Groceries"}),
    (CategoryUpdate, "monthly_budget", {}),
    (CategoryUpdate, "target_amount", {}),
]

# (read model, a money field it re-declares over a base it shares with a writer, the rest of a
# payload that is valid without it)
_READ_MODELS: list[tuple[type[BaseModel], str, dict[str, Any]]] = [
    *[
        (InvestmentRead, field, {"name": "Fund", "id": "inv_finite", "current_value": 0.0, **_STORED})
        for field in _INVESTMENT_MONEY
    ],
    (ManualAssetRead, "current_value", {"name": "Home", "id": "ast_finite", "is_liability": False}),
    (CategoryRead, "monthly_budget", {"name": "Groceries", "id": "cat_finite", "is_system": False, **_STORED}),
    (CategoryRead, "target_amount",
     {"name": "Groceries", "id": "cat_finite", "is_system": False, "monthly_budget": 0.0, **_STORED}),
    *[(RuleRead, field, {"pattern": "shell", "id": 1, **_STORED}) for field in ("amount_min", "amount_max")],
    (ManualAssetValuationRead, "value",
     {"id": "val_finite", "asset_id": "ast_finite", "as_of": "2026-06-21", "source": "manual", "currency": "EUR"}),
    (InvestmentSnapshotRead, "value",
     {"id": "snap_finite", "investment_id": "inv_finite", "snapshot_date": "2026-06-21", "source": "manual",
      "currency": "EUR", **_STORED}),
    (CryptoWalletRead, "balance_base",
     {"id": "cw_finite", "label": "w", "blockchain": "BTC", "address": "bc1qtest", "balance_native": 1.0,
      "last_synced_at": None, "last_error": None, "is_active": True, **_STORED}),
    (RuleTestSample, "amount", {"id": "txn_finite", "booking_date": "2026-06-21", "matched_value": "shell"}),
    (tester_schema.TesterRow, "amount",
     {"id": "txn_finite", "date": "2026-06-21", "merchant": "", "description": "", "currency": "EUR",
      "direction": "out"}),
]
#: Built by their route from a figure it read first (`exact_figures.stored`, `.read`), not from the row.
_BUILT_FROM_A_READ_FIGURE = (RuleTestSample, tester_schema.TesterRow)


def _ids(cases: list[tuple[type[BaseModel], str, dict[str, Any]]]) -> list[str]:
    return [f"{schema.__name__}.{field}" for schema, field, _ in cases]


@pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan], ids=["inf", "-inf", "nan"])
@pytest.mark.parametrize(("schema", "field", "rest"), _MONEY_INPUTS, ids=_ids(_MONEY_INPUTS))
def test_a_money_input_refuses_a_value_that_is_not_finite(
    schema: type[BaseModel], field: str, rest: dict[str, Any], value: float
) -> None:
    with pytest.raises(ValidationError) as refused:
        schema.model_validate({**rest, field: value})

    # The one error, and this one: the rest of the payload is valid, and a bound that happened to
    # catch the value (`ge=0` under -inf) is not what is under test.
    assert [error["type"] for error in refused.value.errors()] == ["finite_number"]


@pytest.mark.parametrize("value", [math.inf, math.nan], ids=["inf", "nan"])
def test_a_split_part_refuses_a_value_that_is_not_finite(value: float) -> None:
    """NaN passed the endpoint's split check untouched — every comparison with it is false — and
    was stored. A part is an `AmountNumber` now, which takes no number that is not finite (#1850)."""
    with pytest.raises(ValidationError, match="finite number"):
        TransactionUpdate.model_validate(
            {"splits": [{"category_id": "cat_groceries", "amount": value}]}
        )


@pytest.mark.parametrize(("schema", "field", "rest"), _READ_MODELS, ids=_ids(_READ_MODELS))
def test_a_read_model_still_reads_a_value_stored_before_the_bound(
    schema: type[BaseModel], field: str, rest: dict[str, Any]
) -> None:
    """The finite type is on the write side only. These read models inherit the field from a base
    they share with the writer and re-declare it, or read a stored row; were the type to reach them,
    one stored infinity would 500 the whole list instead of healing on the next update. A money
    figure is the row's twin now (#1850), which a stored infinity has none of: withheld (null), never
    a number. A sample or a tester's row takes the figure its route read: withheld too."""
    stored = exact_figures.read(math.inf, "EUR") if schema in _BUILT_FROM_A_READ_FIGURE else math.inf
    row = {**rest, "base_currency": "EUR", field: stored}
    found = getattr(schema.model_validate(row, context=base_context("EUR")), field)
    assert math.isinf(found) if field == "quantity" else found is None


@pytest.mark.asyncio
@pytest.mark.parametrize("literal", ["1e999", "-1e999"])
async def test_an_infinite_envelope_adjustment_is_refused_and_nothing_is_posted(
    client: AsyncClient, db_session: AsyncSession, literal: str
) -> None:
    response = await client.post(
        "/api/v1/budgets/envelopes/adjust",
        content=f'{{"month_key": "2026-06", "category_id": "cat_groceries", "amount": {literal}}}',
        headers=_JSON,
    )

    assert response.status_code == 422, response.text
    assert (await db_session.execute(select(BudgetEnvelopePosting))).scalars().all() == []


@pytest.mark.asyncio
async def test_an_infinite_investment_value_is_refused_and_nothing_is_stored(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    response = await client.post(
        "/api/v1/investments", content='{"name": "Fund", "current_value": 1e999}', headers=_JSON
    )

    assert response.status_code == 422, response.text
    assert (await db_session.execute(select(Investment))).scalars().all() == []


@pytest.mark.parametrize("month_key", ["0000-01", "0001-06", "1899-12", "2101-01", "9999-12"])
def test_a_month_key_outside_the_year_bound_is_refused(month_key: str) -> None:
    with pytest.raises(ValueError, match="between 1900 and 2100"):
        normalize_month_key(month_key)


@pytest.mark.parametrize("month_key", ["1900-01", "1974-02", "2100-12"])
def test_the_edges_of_the_year_bound_are_months(month_key: str) -> None:
    """1974-02 is the stray envelope month a seeded screenshot database holds; it stays readable."""
    assert normalize_month_key(month_key) == month_key


def test_the_arithmetic_around_a_month_in_the_bound_may_step_outside_it() -> None:
    """The bound is on the month a caller names. The board of January 1900 looks three months back
    for a suggestion, and the month after December 2100 is still a month to name."""
    assert shift_month_key("1900-01", -3) == "1899-10"
    assert month_bounds("1899-10") == (date(1899, 10, 1), date(1899, 11, 1))
    assert shift_month_key("2100-12", 1) == "2101-01"
    assert month_bounds("2101-01") == (date(2101, 1, 1), date(2101, 2, 1))


@pytest.mark.asyncio
async def test_the_suggestion_for_the_first_month_in_the_bound_reads_the_months_before_it(
    db_session: AsyncSession,
) -> None:
    """The board asks this for every month it draws. In January 1900 the three months it sums lie
    before the bound, and they are months to sum rather than a refusal."""
    assert await suggested_allocations(db_session, "1900-01", ["cat_groceries"], openings={}) == {}


@pytest.mark.asyncio
async def test_a_budget_month_in_year_zero_is_refused_and_the_board_still_reads(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The measured chain: the allocation was stored, its own answer raised, and every board read
    after it raised the same, because the walk anchors each category on its earliest month."""
    db_session.add(
        Account(
            id="acc_year_zero", iban="NL91ABNA0417164302", name="Year zero test account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db_session.commit()

    response = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={**_ENVELOPE, "month_key": "0000-01", "amount": 50.0},
    )

    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "month_key year must be between 1900 and 2100"
    stored = await db_session.execute(
        select(BudgetEnvelope).where(BudgetEnvelope.month_key == "0000-01")
    )
    assert stored.scalars().all() == []
    asked = await client.get("/api/v1/budgets/envelopes", params={"month_key": "0000-01"})
    assert asked.status_code == 422, asked.text
    board = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    assert board.status_code == 200, board.text
