"""What a holding COST is stored, read back and never counted (#552).

`grep -rn 'cost_basis' backend/tests/` returned one line before this file, and it set the field to
`None`. So the quantity every return figure divides by had never once been a real number in a
backend test — while the widget that divides by it computes a household's unrealised gain.

WHAT THIS FILE DOES AND DOES NOT COVER, because the issue's shape has moved and the difference
matters. The RETURN arithmetic is computed in the frontend (`investments-widget.tsx`) and is tested
there: `investments-return.test.tsx` arrived with #456 and #559 and covers six scenarios including
the one that made the issue — an asset class dividing the value of every holding by the cost of
only the priced ones. Nothing on the backend computes a return at all.

What the backend does is carry the number, and that is what is pinned here:

  · it survives a round trip through the API, in a real currency, with a real value;
  · a negative cost basis is refused on the way IN and stays readable on the way OUT, which is the
    read-model rule this repo paid for twice — a bound on a read model 500s the whole list;
  · and it never reaches a total. `current_value` is what the investments figure and net worth sum;
    a cost basis that moved either of them would be the same defect in the other direction, one
    number computed from two definitions.
"""
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.investment import Investment
from app.services.exact_figures import Conversion
from app.services.investments_trace import compute_investments_total_in_base
from app.services.net_worth import compute_net_worth_traced

#: A euro base with the dollar's quote, as `exact_figures.conversion` reads it (#1849).
_EUR = Conversion("EUR", {"EUR": Decimal(1), "USD": Decimal("1.25")}, {})


@pytest.mark.asyncio
async def test_cost_basis_round_trips_through_the_api(client: AsyncClient) -> None:
    """A real cost, in a real currency, comes back the way it went in."""
    created = await client.post(
        "/api/v1/investments",
        json={
            "name": "World ETF",
            "kind": "etf",
            "quantity": 112.0,
            "current_value": 15680.0,
            "cost_basis": 13240.0,
            "currency": "EUR",
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["cost_basis"] == pytest.approx(13240.0)

    listed = await client.get("/api/v1/investments")
    assert listed.status_code == 200, listed.text
    holding = next(h for h in listed.json() if h["name"] == "World ETF")
    assert holding["cost_basis"] == pytest.approx(13240.0)
    # The gain is the reader's arithmetic, not a stored field: the API ships the two numbers it
    # knows and nothing derived from them.
    assert "unrealized_pnl" not in holding


@pytest.mark.asyncio
async def test_a_negative_cost_basis_is_refused_on_the_way_in(client: AsyncClient) -> None:
    """`ge=0` lives on the write schema. A holding cannot have cost less than nothing."""
    response = await client.post(
        "/api/v1/investments",
        json={"name": "Impossible", "kind": "stock", "current_value": 10.0, "cost_basis": -1.0},
    )
    assert response.status_code == 422, response.text


@pytest.mark.asyncio
async def test_a_stored_negative_cost_basis_stays_readable(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """And the same bound is deliberately NOT on the read model.

    A row stored before the bound existed must stay readable, or that one row 500s the whole list
    — the failure this repo has now had on two different surfaces. The poison test covers a
    negative `current_value`; the cost basis had no such test.
    """
    db_session.add(
        Investment(
            id="inv_cost_damaged",
            name="Damaged cost",
            kind="stock",
            quantity=10.0,
            current_value=1000.0,
            cost_basis=-250.0,
            currency="EUR",
            is_active=True,
        )
    )
    await db_session.commit()

    listed = await client.get("/api/v1/investments")
    assert listed.status_code == 200, listed.text
    holding = next(h for h in listed.json() if h["id"] == "inv_cost_damaged")
    assert holding["cost_basis"] == pytest.approx(-250.0)


@pytest.mark.asyncio
async def test_cost_basis_never_moves_the_investments_total(db_session: AsyncSession) -> None:
    """The headline sums what a holding is WORTH. What it cost is a different question."""
    db_session.add_all(
        [
            Investment(
                id="inv_priced", name="Priced", kind="etf",
                current_value=10000.0, cost_basis=7500.0, currency="EUR", is_active=True,
            ),
            Investment(
                id="inv_unpriced", name="Unpriced", kind="etf",
                current_value=2500.0, cost_basis=None, currency="EUR", is_active=True,
            ),
        ]
    )
    await db_session.commit()

    total, trace = await compute_investments_total_in_base(db_session, _EUR)

    # 10000 + 2500 — and NOT 10000 + 2500 − 7500, nor 7500 + 2500.
    assert total is not None and float(total.amount) == 12500.0
    assert trace.reconciles()
    assert trace.result == float(total.amount)


@pytest.mark.asyncio
async def test_cost_basis_never_moves_net_worth(db_session: AsyncSession) -> None:
    """Net worth reads the same column, and must read it the same way."""
    db_session.add(
        Investment(
            id="inv_nw_cost", name="World ETF", kind="etf",
            current_value=10000.0, cost_basis=6000.0, currency="EUR", is_active=True,
        )
    )
    await db_session.commit()

    value, trace = await compute_net_worth_traced(db_session)

    assert value == pytest.approx(10000.0)
    assert trace.reconciles()


@pytest.mark.asyncio
async def test_a_foreign_cost_basis_is_not_folded_at_one_to_one(db_session: AsyncSession) -> None:
    """A non-EUR holding's VALUE converts; its cost is carried in its own currency and untouched.

    Pinned because the frontend converts both sides with the same rate before dividing, and a
    backend that started FX-folding one of the two would silently change what that division means.
    """
    db_session.add(
        Investment(
            id="inv_usd_cost", name="US ETF", kind="etf",
            current_value=200.0, cost_basis=150.0, currency="USD", is_active=True,
        )
    )
    await db_session.commit()

    total, _ = await compute_investments_total_in_base(db_session, _EUR)

    assert total is not None and float(total.amount) == 160.0  # 200 at 1.25 — the cost never enters
    stored = await db_session.get(Investment, "inv_usd_cost")
    assert stored is not None
    assert stored.cost_basis == pytest.approx(150.0)  # still USD, unconverted


def test_the_bound_is_on_the_write_model_and_not_on_the_read_model() -> None:
    """The asymmetry itself, asserted — because both halves are one edit from being wrong.

    Every test above passes just as well on a read model that carries `ge=0`, right up until a row
    with a negative cost basis exists; then the list endpoint 500s for every holding at once. This
    reads the two schemas directly, so the day someone tidies the bound "back" onto the read model
    the failure arrives here instead of on a dashboard.
    """
    from annotated_types import Ge

    from app.schemas.investment import InvestmentCreate, InvestmentRead

    def bounds(model: type, field: str) -> list[float]:
        return [m.ge for m in model.model_fields[field].metadata if isinstance(m, Ge)]

    assert bounds(InvestmentCreate, "cost_basis") == [0]
    assert bounds(InvestmentRead, "cost_basis") == []
    # The same asymmetry on the field beside it, which the poison test already covers on the way in.
    assert bounds(InvestmentCreate, "current_value") == [0]
    assert bounds(InvestmentRead, "current_value") == []
