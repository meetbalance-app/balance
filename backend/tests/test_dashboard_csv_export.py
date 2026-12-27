"""The dashboard transactions CSV export (`GET /dashboard/export/csv`) must return valid CSV,
not crash. It previously serialized ``txn.entry_reference`` — not a Transaction attribute — and
raised AttributeError (HTTP 500) for any export with rows. The dead column is removed; this pins
that the endpoint produces a well-formed CSV (header + one row per transaction) without a 500.
"""
from __future__ import annotations

import csv
import io
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.dashboard_reports import export_transactions_csv
from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def test_csv_export_returns_valid_csv_with_transactions(db_session: AsyncSession):
    acc = Account(
        id="acc_csv", iban="NL00CSV00000000001", name="EB account", balance=0.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )
    db_session.add(acc)
    db_session.add(
        Transaction(
            id="t_csv", account_id=acc.id, booking_date=date(2026, 6, 1),
            value_date=date(2026, 6, 1), amount=-19.95, currency="EUR",
            description="Koffie", counterparty_name="Coffee Shop",
        )
    )
    await db_session.commit()

    # Fail-before: this raised AttributeError('entry_reference') -> HTTP 500.
    resp = await export_transactions_csv(
        from_date=None, to_date=None, account_id=None, exclude_internal=False, db=db_session
    )
    assert resp.status_code == 200

    reader = csv.reader(io.StringIO(resp.body.decode("utf-8-sig")))
    rows = list(reader)
    header, data = rows[0], rows[1:]
    assert "entry_reference" not in header  # dead column removed
    assert len(data) == 1
    # The surviving columns still carry the transaction's data.
    assert data[0][header.index("amount")] == "-19.95"
    assert data[0][header.index("counterparty_name")] == "Coffee Shop"


_EXPORT = "/api/v1/dashboard/export/csv"


@pytest.mark.parametrize("param", ["from_date", "to_date"])
@pytest.mark.parametrize(
    "value", ["gisteren", "2024-13-01", "2024-01-01€", '2024-01-01"; x=y']
)
async def test_a_date_that_is_not_a_date_is_refused_with_a_422(
    client: AsyncClient, param: str, value: str
) -> None:
    """#1751: both bounds are dates, so a value that is not one is refused at the door."""
    resp = await client.get(_EXPORT, params={param: value})

    assert resp.status_code == 422, resp.text


async def test_the_file_name_is_written_from_the_parsed_dates(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A valid range still filters and still names the file after itself; the header holds only
    what the server wrote."""
    acc = Account(
        id="acc_csv_range", iban="NL00CSV00000000002", name="EB account", balance=0.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )
    db_session.add(acc)
    for tid, day in (("t_in", date(2024, 6, 1)), ("t_out", date(2025, 1, 2))):
        db_session.add(
            Transaction(
                id=tid, account_id=acc.id, booking_date=day, value_date=day, amount=-5.0,
                currency="EUR", description="Koffie", counterparty_name="Coffee Shop",
            )
        )
    await db_session.commit()

    resp = await client.get(_EXPORT, params={"from_date": "2024-01-01", "to_date": "2024-12-31"})

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-disposition"] == (
        'attachment; filename="transactions-2024-01-01-2024-12-31.csv"'
    )
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert [row[rows[0].index("booking_date")] for row in rows[1:]] == ["2024-06-01"]

    unbounded = await client.get(_EXPORT)
    assert unbounded.headers["content-disposition"] == 'attachment; filename="transactions-all-all.csv"'
