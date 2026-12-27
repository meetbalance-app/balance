"""The dashboard, Safe to spend and the envelope board name a rate that converts nothing as missing,
never also as out of date (#2150, item 4).

Each passed `fx.stale_currencies` straight to `mark_stale_fx`, while the report subtracts the held
currencies no exact figure converts (#2117). A dirham rate typed by hand ten days ago converts no
exact figure, so every figure in dirhams is withheld and the summary names AED in
`fx_estimate_currencies`, yet the same response's traces said "rate out of date", about a rate no
figure used. A stale ECB rate still marks them.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.schemas.figure_trace import FLAG_STALE_FX_RATE

pytestmark = pytest.mark.asyncio

_SURFACES = {
    "/api/v1/dashboard/summary": ["net_worth_trace", "income_trace", "expense_trace", "cashflow_trace"],
    "/api/v1/dashboard/safe-to-spend": [
        "buffer_trace", "safe_to_spend_trace", "runway_trace", "per_day_trace", "monthly_burn_trace",
    ],
    "/api/v1/budgets/envelopes": ["total_available_trace", "ready_to_assign_trace", "total_spent_trace"],
}


async def _seed(db: AsyncSession, *, stale_ecb_rate: bool) -> None:
    ten_days_ago = datetime.utcnow() - timedelta(days=10)
    db.add_all([
        Account(id="a_eur_2150", iban="NL91EURO0000021504", name="Payment", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Account(id="a_aed_2150", iban="AE00AED0000002150", name="Dubai", balance=100.0,
                currency="AED", is_active=True, is_manual=True, is_own_account=True),
        # Typed by hand, the inverse of no ECB quote, so it converts no exact figure (#1849).
        ExchangeRate(currency="AED", rate=0.9, quote=None, source="manual", updated_at=ten_days_ago),
    ])
    if stale_ecb_rate:
        db.add_all([
            Account(id="a_gbp_2150", iban="GB00GBP0000002150", name="London", balance=100.0,
                    currency="GBP", is_active=True, is_manual=True, is_own_account=True),
            # An ECB quote as the refresh writes it, as old: its figures stand, so it is stale.
            ExchangeRate(currency="GBP", rate=1.0 / 0.85, quote="0.85", source="ecb",
                         updated_at=ten_days_ago),
        ])
    await db.commit()


async def _flags(client: AsyncClient, path: str) -> dict[str, list[str]]:
    response = await client.get(path)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    traces = {name: body[name]["flags"] for name in _SURFACES[path] if body.get(name) is not None}
    # THE INSTRUMENT: the surface handed back traces the flag could have landed on.
    assert traces, f"{path} carried none of {_SURFACES[path]}"
    return traces


async def test_the_summary_names_the_dirham_missing(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session, stale_ecb_rate=False)
    body = (await client.get("/api/v1/dashboard/summary")).json()
    assert body["fx_estimate_currencies"] == ["AED"]


@pytest.mark.parametrize("path", list(_SURFACES))
async def test_a_rate_that_converts_nothing_marks_no_figure_stale(
    client: AsyncClient, db_session: AsyncSession, path: str
) -> None:
    await _seed(db_session, stale_ecb_rate=False)
    flagged = {name for name, flags in (await _flags(client, path)).items() if FLAG_STALE_FX_RATE in flags}
    assert flagged == set()


@pytest.mark.parametrize("path", list(_SURFACES))
async def test_a_stale_ecb_rate_beside_it_still_marks_them(
    client: AsyncClient, db_session: AsyncSession, path: str
) -> None:
    await _seed(db_session, stale_ecb_rate=True)
    traces = await _flags(client, path)
    assert all(FLAG_STALE_FX_RATE in flags for flags in traces.values()), traces
