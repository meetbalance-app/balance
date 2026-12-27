"""The health score reads the summary's figures without working out two whole summaries (#2696).

It called `get_summary` for the period and again for the income month and kept six of their fields:
about half of its own time on the first screen. It now reads those figures through the helpers the
summary itself is built from. Here, on a ledger in two currencies, three months of bookings and
rows the cashflow filters drop (an internal transfer, a category left out of cashflow): every money
input the score receives equals the field of `get_summary` it was read from before, exactly, over
a running month, a whole past month and a year; also with the dollar's rate missing and on a ledger
too young for a whole income month; and the score works out no summary.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import dashboard
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import financial_health

# (from, to, the income month the score reads for it, on 15 June 2026)
PERIODS = [
    (date(2026, 6, 1), date(2026, 6, 15), date(2026, 5, 1), date(2026, 5, 31)),
    (date(2026, 4, 1), date(2026, 4, 30), date(2026, 4, 1), date(2026, 4, 30)),
    (date(2025, 6, 16), date(2026, 6, 15), date(2026, 5, 1), date(2026, 5, 31)),
]


async def _ledger(db: AsyncSession, *, rate: bool = True, months: tuple[int, ...] = (3, 4, 5, 6)) -> None:
    if rate:
        db.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"))
    db.add(Category(id="cat_hs_left_out", name="Left out", is_excluded_from_cashflow=True))
    db.add_all(
        [
            Account(id="acc_hs_eur", iban="NL00HSUM0000000001", name="Summary EUR", balance=4200.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="acc_hs_usd", iban="US00HSUM0000000002", name="Summary USD", balance=800.0,
                    currency="USD", is_active=True, is_manual=False, is_own_account=True),
        ]
    )
    await db.flush()
    rows = []
    for month in months:
        rows += [
            Transaction(id=f"hs_move_{month}", account_id="acc_hs_eur", booking_date=date(2026, month, 4),
                        amount=777.0, currency="EUR", category_id="cat_income_other",
                        is_internal_transfer=True),
            Transaction(id=f"hs_out_{month}", account_id="acc_hs_eur", booking_date=date(2026, month, 5),
                        amount=444.0, currency="EUR", category_id="cat_hs_left_out",
                        is_internal_transfer=False),
            Transaction(id=f"hs_sal_{month}", account_id="acc_hs_eur", booking_date=date(2026, month, 1),
                        amount=2500.0 + month, currency="EUR", category_id="cat_salary",
                        is_internal_transfer=False),
            Transaction(id=f"hs_rent_{month}", account_id="acc_hs_eur", booking_date=date(2026, month, 2),
                        amount=-950.0, currency="EUR", category_id="cat_housing",
                        is_internal_transfer=False),
            Transaction(id=f"hs_usd_in_{month}", account_id="acc_hs_usd",
                        booking_date=date(2026, month, 3), amount=120.0, currency="USD",
                        category_id="cat_income_other", is_internal_transfer=False),
            Transaction(id=f"hs_usd_out_{month}", account_id="acc_hs_usd",
                        booking_date=date(2026, month, 9), amount=-33.3, currency="USD",
                        category_id="cat_groceries", is_internal_transfer=False),
        ]
    db.add_all(rows)
    await db.commit()


@time_machine.travel("2026-06-15 12:00:00", tick=False)
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rate", "months", "measured"),
    [(True, (3, 4, 5, 6), True), (False, (3, 4, 5, 6), False), (True, (6,), False)],
    ids=["with-a-rate", "no-dollar-rate", "too-young-for-an-income-month"],
)
async def test_the_score_gets_the_summarys_own_figures(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    rate: bool,
    months: tuple[int, ...],
    measured: bool,
) -> None:
    await _ledger(db_session, rate=rate, months=months)
    seen: list[dict[str, Any]] = []
    score = financial_health.compute_financial_health

    def capture(**kwargs: Any) -> Any:
        seen.append(kwargs)
        return score(**kwargs)

    monkeypatch.setattr(financial_health, "compute_financial_health", capture)
    summaries = 0
    summary = dashboard.get_summary

    async def counted(*args: Any, **kwargs: Any) -> Any:
        nonlocal summaries
        summaries += 1
        return await summary(*args, **kwargs)

    monkeypatch.setattr(dashboard, "get_summary", counted)

    changes = []
    for period_from, period_to, income_from, income_to in PERIODS:
        response = await client.get(
            "/api/v1/dashboard/financial-health",
            params={"from_date": str(period_from), "to_date": str(period_to)},
        )
        assert response.status_code == 200
        assert summaries == 0, "the score worked out a whole summary"
        got = seen.pop()

        whole = await summary(from_date=period_from, to_date=period_to, db=db_session)
        month = await summary(from_date=income_from, to_date=income_to, db=db_session)
        assert got["net_worth"] == whole.net_worth
        assert got["net_worth_delta_pct"] == whole.net_worth_delta_pct
        assert got["net_worth_delta_spans_time"] == (
            whole.net_worth_delta_since is not None
            and whole.net_worth_as_of is not None
            and whole.net_worth_delta_since < whole.net_worth_as_of
            and whole.net_worth_delta_since < period_from
        )
        young = months == (6,)
        assert got["observed_month_income"] == (None if young else month.total_income_month)
        assert got["monthly_recurring"].currency == whole.base_currency
        if measured:
            assert whole.net_worth is not None and got["observed_month_income"] is not None
            changes.append(whole.net_worth_delta_pct)
        elif not rate:
            assert got["net_worth"] is None, "the dollar without a rate withholds net worth"
        else:
            assert got["observed_month_income"] is None, "no whole income month was observed"
    assert not measured or any(change is not None for change in changes), "no change measured"


@pytest.mark.asyncio
async def test_a_period_the_wrong_way_round_is_still_refused(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/dashboard/financial-health",
        params={"from_date": "2026-06-10", "to_date": "2026-06-01"},
    )
    assert response.status_code == 422
