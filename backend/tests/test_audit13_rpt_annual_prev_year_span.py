"""Audit 13 (RPT): the annual report's previous-year figures cover a different span than this year's.

`/dashboard/annual` sums the report year up to today (`elapsed_year_end`, #904) but sums the year
before it in full, and the phone's Reports screen (`mobile-reports.tsx`, `netDelta`) prints
`(total_net - prev_year_net) / |prev_year_net|` as a red or green pill under the year's net. The
screen opens on the running month, so it asks for the running year: every day but 31 December it
compares part of a year with a whole one.

The ledger: a household that earns 3,000.00 on the 1st and spends 2,000.00 on the 2nd of every
month, in 2025 and in 2026 alike; today is 15 March 2026. The same household, the same habit: the
comparison should be zero.
"""

from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


def _row(txn_id: str, day: date, amount: float) -> Transaction:
    return Transaction(
        id=txn_id, account_id="acc_annual_span", booking_date=day, amount=amount, currency="EUR",
        counterparty_name="Employer" if amount > 0 else "Shop",
    )


@time_machine.travel("2026-03-15 12:00:00", tick=False)
async def test_this_years_net_is_compared_with_the_same_span_of_last_year(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_annual_span", iban="NL00SPAN0000000001", name="Current",
                           balance=0.0, currency="EUR", is_active=True, is_manual=False))
    await db_session.flush()
    rows: list[Transaction] = []
    for year, months in ((2025, range(1, 13)), (2026, range(1, 4))):
        for month in months:
            rows.append(_row(f"t_in_{year}_{month}", date(year, month, 1), 3000.0))
            rows.append(_row(f"t_out_{year}_{month}", date(year, month, 2), -2000.0))
    db_session.add_all(rows)
    await db_session.commit()

    report = (await client.get("/api/v1/dashboard/annual", params={"year": 2026})).json()
    total_net = float(report["total_net"])
    prev_net = float(report["prev_year_net"])
    assert total_net == pytest.approx(3000.0), report
    # What the phone prints in the pill beside the year's net (mobile-reports.tsx, `netDelta`).
    pill = (total_net - prev_net) / abs(prev_net) * 100
    assert pill == pytest.approx(0.0, abs=0.01), (
        f"the phone's Reports screen shows the year's net {total_net:.2f} with a red pill of "
        f"{pill:.0f}% against last year, for a household that saved 1,000.00 every month in both "
        f"years: prev_year_net is all of 2025 ({prev_net:.2f}) while total_net is 2026 up to "
        "15 March; the same span of 2025 (1 January - 15 March) netted 3000.00"
    )


@time_machine.travel("2026-03-15 12:00:00", tick=False)
async def test_a_finished_year_is_compared_with_the_whole_year_before(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_annual_span", iban="NL00SPAN0000000001", name="Current",
                           balance=0.0, currency="EUR", is_active=True, is_manual=False))
    await db_session.flush()
    db_session.add_all([
        _row("t_2024_jan", date(2024, 1, 5), 100.0),
        _row("t_2024_dec", date(2024, 12, 20), 50.0),
        _row("t_2025_jun", date(2025, 6, 5), 70.0),
    ])
    await db_session.commit()

    report = (await client.get("/api/v1/dashboard/annual", params={"year": 2025})).json()
    assert float(report["prev_year_net"]) == pytest.approx(150.0), report


@time_machine.travel("2028-02-29 12:00:00", tick=False)
async def test_a_leap_day_is_compared_with_the_28th_of_february(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_annual_span", iban="NL00SPAN0000000001", name="Current",
                           balance=0.0, currency="EUR", is_active=True, is_manual=False))
    await db_session.flush()
    db_session.add_all([
        _row("t_2027_feb28", date(2027, 2, 28), 40.0),
        _row("t_2027_mar1", date(2027, 3, 1), 900.0),
        _row("t_2028_feb", date(2028, 2, 10), 40.0),
    ])
    await db_session.commit()

    report = (await client.get("/api/v1/dashboard/annual", params={"year": 2028})).json()
    assert float(report["prev_year_net"]) == pytest.approx(40.0), report
