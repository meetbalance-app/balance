"""Audit 13 (TIME-10): February a year earlier loses its leap day in the year-over-year comparison.

`GET /dashboard/summary?compare=yoy` shifts each end of the period back a year by date,
`_shift_year_back`: 1-28 February 2025 becomes 1-28 February 2024. February 2024 ran to the 29th,
so the "same month last year" the KPI compares with misses its last day -- and every period that
ends on 28 February does (a year from 1 March, a quarter ending in February).
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_engine import _account, _txn

pytestmark = pytest.mark.asyncio


async def test_february_last_year_keeps_its_leap_day(client: AsyncClient, db_session: AsyncSession) -> None:
    account = _account("acc_a13_leap", "NL91LEAP0000000013")
    db_session.add(account)
    db_session.add(_txn("tx_a13_leap_1", account.id, -100.0, date(2024, 2, 15), counterparty_name="Shop A"))
    db_session.add(_txn("tx_a13_leap_2", account.id, -50.0, date(2024, 2, 29), counterparty_name="Shop B"))
    db_session.add(_txn("tx_a13_leap_3", account.id, -80.0, date(2025, 2, 10), counterparty_name="Shop A"))
    await db_session.commit()

    response = await client.get(
        "/api/v1/dashboard/summary",
        params={"from_date": "2025-02-01", "to_date": "2025-02-28", "compare": "yoy"},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["yoy_expenses"] == pytest.approx(150.0), (
        f"February 2025 is compared with February 2024, which spent 150 (100 on the 15th, 50 on the "
        f"29th); the summary's year-over-year expenses read {body['yoy_expenses']}: 29 February 2024 is left out"
    )
