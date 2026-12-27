"""#1864 — the one-step import route and the two keys routes read a CSV's dates as the file writes them.

WHAT WAS WRONG. #1831 taught the reviewed import to read a date such as 09/10/2026 in ONE order per
file: the reader's answer, then the file (a number above 12 in one place), then the installation's
country. Two other routes still read it the old way. The one-step API route
(`POST /transactions/import`) read every date day first and fell through to month first row by
row, so an American file held September and October at once; the keys routes
(`/import/keys/plan`, `/import/keys`) ran the check without the reader's answer, so a file whose
dates read both ways was matched in the country's order whatever the reader said.

WHAT HOLDS NOW. The one-step route decides the order once per file with the reviewed import's own
rule (`csv_date_reading`) and takes the reader's answer as `date_order`; both keys routes take
`date_order` and hand it to the check.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import apply_db_overrides
from app.models.account import Account
from app.models.transaction import Transaction
from scripts import _repair_backup

pytestmark = pytest.mark.asyncio

Choose = Callable[[str], None]

# An American bank's export: month first, and 09/15 says so.
_AMERICAN = "Date,Amount,Description\n09/10/2026,-12.50,Coffee\n09/15/2026,2000.00,Paycheck\n"
# A file whose dates read both ways: every number is 12 or less.
_TWO_WAY = "Date,Amount,Description\n09/10/2026,-12.50,Coffee\n09/11/2026,-3.00,Bus\n"


@pytest.fixture
def installation_in() -> Iterator[Choose]:
    def choose(code: str) -> None:
        apply_db_overrides({"INSTALLATION_COUNTRY": code})

    yield choose
    apply_db_overrides({})


async def _checking(db: AsyncSession) -> str:
    db.add(
        Account(
            id="acc_usd",
            iban="US00DOLLAR0000000001",
            name="Checking",
            balance=0.0,
            currency="USD",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
        )
    )
    await db.commit()
    return "acc_usd"


async def _stored_days(db: AsyncSession, account_id: str) -> list[date]:
    stored = await db.execute(select(Transaction.booking_date).where(Transaction.account_id == account_id))
    return sorted(stored.scalars().all())


def _csv(text: str) -> dict[str, tuple[str, bytes, str]]:
    return {"file": ("bank.csv", text.encode(), "text/csv")}


# ── The one-step route ──────────────────────────────────────────────────────────────────────────


async def test_the_one_step_route_reads_an_american_csv_month_first(
    client: AsyncClient, db_session: AsyncSession, installation_in: Choose
) -> None:
    """THE ACCEPTANCE LINE: 09/10/2026 and 09/15/2026 are 10 and 15 September, whatever the country."""
    installation_in("NL")
    account_id = await _checking(db_session)

    response = await client.post(
        "/api/v1/transactions/import", files=_csv(_AMERICAN), data={"account_id": account_id}
    )

    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 2
    assert response.json()["errors"] == []
    assert await _stored_days(db_session, account_id) == [date(2026, 9, 10), date(2026, 9, 15)]


async def test_the_one_step_route_follows_the_country_where_the_file_reads_both_ways(
    client: AsyncClient, db_session: AsyncSession, installation_in: Choose
) -> None:
    installation_in("US")
    account_id = await _checking(db_session)

    response = await client.post(
        "/api/v1/transactions/import", files=_csv(_TWO_WAY), data={"account_id": account_id}
    )

    assert response.status_code == 200, response.text
    assert await _stored_days(db_session, account_id) == [date(2026, 9, 10), date(2026, 9, 11)]


async def test_the_one_step_route_takes_the_readers_answer(
    client: AsyncClient, db_session: AsyncSession, installation_in: Choose
) -> None:
    installation_in("NL")  # the country reads it day first; the answer overrules it
    account_id = await _checking(db_session)

    refused = await client.post(
        "/api/v1/transactions/import",
        files=_csv(_TWO_WAY),
        data={"account_id": account_id, "date_order": "ymd"},
    )
    assert refused.status_code == 422

    response = await client.post(
        "/api/v1/transactions/import",
        files=_csv(_TWO_WAY),
        data={"account_id": account_id, "date_order": "mdy"},
    )
    assert response.status_code == 200, response.text
    assert await _stored_days(db_session, account_id) == [date(2026, 9, 10), date(2026, 9, 11)]


async def test_a_date_that_does_not_fit_the_files_order_is_an_error_not_turned_round(
    client: AsyncClient, db_session: AsyncSession, installation_in: Choose
) -> None:
    """09/15 says month first and 13/09 day first, so the file decides nothing and the country reads
    it month first: the row written day first is named, never read the other way round."""
    installation_in("US")
    account_id = await _checking(db_session)
    text = _AMERICAN + "13/09/2026,-1.00,Other\n"

    response = await client.post(
        "/api/v1/transactions/import", files=_csv(text), data={"account_id": account_id}
    )

    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 2
    assert [error["row"] for error in response.json()["errors"]] == [4]
    assert await _stored_days(db_session, account_id) == [date(2026, 9, 10), date(2026, 9, 15)]


# ── The keys routes ─────────────────────────────────────────────────────────────────────────────


async def _ledger_on_the_september_days(db: AsyncSession) -> str:
    """The two rows the file's lines are, read month first, without a re-import key (before #849)."""
    account_id = await _checking(db)
    for txn_id, day, amount in (("old_1", date(2026, 9, 10), -12.5), ("old_2", date(2026, 9, 11), -3.0)):
        db.add(
            Transaction(
                id=txn_id,
                account_id=account_id,
                booking_date=day,
                amount=amount,
                currency="USD",
                description="imported before the key",
            )
        )
    await db.commit()
    return account_id


@pytest.fixture
def _backup_here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The copy the write takes first, inside the test's own directory."""
    copy = tmp_path / "copy.db"
    monkeypatch.setattr(_repair_backup, "take_repair_backup", lambda _url, _tag: copy)
    return copy


async def test_the_keys_plan_reads_the_file_in_the_readers_order(
    client: AsyncClient, db_session: AsyncSession, installation_in: Choose
) -> None:
    installation_in("NL")  # read day first, the lines are 9 October and 9 November: no row is theirs
    account_id = await _ledger_on_the_september_days(db_session)

    unanswered = await client.post(
        "/api/v1/transactions/import/keys/plan", files=_csv(_TWO_WAY), data={"account_id": account_id}
    )
    assert unanswered.status_code == 200, unanswered.text
    assert unanswered.json()["rows_to_key"] == 0

    answered = await client.post(
        "/api/v1/transactions/import/keys/plan",
        files=_csv(_TWO_WAY),
        data={"account_id": account_id, "date_order": "mdy"},
    )
    assert answered.status_code == 200, answered.text
    assert (answered.json()["rows_to_key"], answered.json()["groups_refused"]) == (2, 0)

    refused = await client.post(
        "/api/v1/transactions/import/keys/plan",
        files=_csv(_TWO_WAY),
        data={"account_id": account_id, "date_order": "ymd"},
    )
    assert refused.status_code == 422


async def test_the_keys_write_reads_the_file_in_the_readers_order(
    client: AsyncClient, db_session: AsyncSession, installation_in: Choose, _backup_here: Path
) -> None:
    installation_in("NL")
    account_id = await _ledger_on_the_september_days(db_session)

    written = await client.post(
        "/api/v1/transactions/import/keys",
        files=_csv(_TWO_WAY),
        data={"account_id": account_id, "date_order": "mdy"},
    )

    assert written.status_code == 200, written.text
    assert (written.json()["written"], written.json()["backup"]) == (2, _backup_here.name)
    keys = await db_session.execute(
        select(Transaction.source_line_hash)
        .where(Transaction.account_id == account_id)
        .execution_options(populate_existing=True)
    )
    assert None not in keys.scalars().all()
