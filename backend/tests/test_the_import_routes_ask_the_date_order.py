"""#1866 — where nothing decides how a CSV's dates read, the one-step route asks, and the keys screen
can ask the reader.

WHAT WAS WRONG. Since #1864 the one-step import route and the keys routes take the reader's answer
(`date_order`), but where the file does not say (every number 12 or less) and the installation's
country writes the year first, nothing decides: the one-step route then read every date day first
without a word, and the keys plan said nothing of how it had read them, so the keys screen had no
question to ask.

WHAT HOLDS NOW. The one-step route answers 422 with a sentence that names `date_order` when nothing
decides and none came; the keys plan answers how it read the dates (`date_reading`, the preview's own
shape), so the screen asks as the import preview does.

#1869 — THE KEYS WRITE ASKS TOO. Only the screen held the write back while nothing decided:
`POST /import/keys` itself still wrote keys onto the rows a day-first reading matched. It now
answers the one-step route's 422 before it copies the database or writes a key.
"""
from __future__ import annotations

from collections.abc import Iterator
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

# Every number is 12 or less: the file does not say which comes first.
_TWO_WAY = "Date,Amount,Description\n09/10/2026,-12.50,Coffee\n09/11/2026,-3.00,Bus\n"


@pytest.fixture
def year_first_installation() -> Iterator[None]:
    """Japan writes the year first, so the country says nothing of 09/10/2026 either."""
    apply_db_overrides({"INSTALLATION_COUNTRY": "JP"})
    yield
    apply_db_overrides({})


async def _checking(db: AsyncSession) -> str:
    db.add(
        Account(
            id="acc_chk",
            iban="NL00BANK0000000001",
            name="Checking",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
        )
    )
    await db.commit()
    return "acc_chk"


def _csv(text: str) -> dict[str, tuple[str, bytes, str]]:
    return {"file": ("bank.csv", text.encode(), "text/csv")}


async def test_the_one_step_route_refuses_when_nothing_decides_the_date_order(
    client: AsyncClient, db_session: AsyncSession, year_first_installation: None
) -> None:
    """THE ACCEPTANCE LINE: 422 with an explanation, and nothing stored."""
    account_id = await _checking(db_session)

    refused = await client.post(
        "/api/v1/transactions/import", files=_csv(_TWO_WAY), data={"account_id": account_id}
    )

    assert refused.status_code == 422, refused.text
    detail = refused.json()["detail"]
    assert "09/10/2026" in detail
    assert "date_order" in detail
    stored = await db_session.execute(select(Transaction.id).where(Transaction.account_id == account_id))
    assert stored.scalars().all() == []


async def test_the_one_step_route_reads_the_file_once_the_order_is_answered(
    client: AsyncClient, db_session: AsyncSession, year_first_installation: None
) -> None:
    account_id = await _checking(db_session)

    response = await client.post(
        "/api/v1/transactions/import",
        files=_csv(_TWO_WAY),
        data={"account_id": account_id, "date_order": "mdy"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 2


async def test_the_keys_plan_says_how_it_read_the_dates(
    client: AsyncClient, db_session: AsyncSession, year_first_installation: None
) -> None:
    """The keys screen asks from this, as the import preview asks from its own `date_reading`."""
    account_id = await _checking(db_session)

    unanswered = await client.post(
        "/api/v1/transactions/import/keys/plan", files=_csv(_TWO_WAY), data={"account_id": account_id}
    )
    assert unanswered.status_code == 200, unanswered.text
    assert unanswered.json()["date_reading"] == {
        "order": "dmy",
        "decided_by": "none",
        "example": "09/10/2026",
        "example_day_first": "2026-10-09",
        "example_month_first": "2026-09-10",
    }

    answered = await client.post(
        "/api/v1/transactions/import/keys/plan",
        files=_csv(_TWO_WAY),
        data={"account_id": account_id, "date_order": "mdy"},
    )
    assert answered.status_code == 200, answered.text
    assert (answered.json()["date_reading"]["order"], answered.json()["date_reading"]["decided_by"]) == (
        "mdy",
        "reader",
    )


async def _keys(db: AsyncSession, account_id: str) -> list[str | None]:
    result = await db.execute(
        select(Transaction.source_line_hash)
        .where(Transaction.account_id == account_id)
        .order_by(Transaction.id)
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


@pytest.fixture
def backups_taken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Every copy the write takes first, inside the test's own directory."""
    taken: list[Path] = []

    def take(_url: str, _tag: str) -> Path:
        taken.append(tmp_path / "copy.db")
        return taken[-1]

    monkeypatch.setattr(_repair_backup, "take_repair_backup", take)
    return taken


async def test_the_keys_write_refuses_when_nothing_decides_the_date_order(
    client: AsyncClient,
    db_session: AsyncSession,
    year_first_installation: None,
    backups_taken: list[Path],
) -> None:
    """#1869, THE ACCEPTANCE LINE: 422 as the one-step route answers, no copy taken, no key written.

    The account holds the rows the day-first reading would match (9 October and 9 November), so a
    write that still read day first would key both.
    """
    account_id = await _checking(db_session)
    for txn_id, day, amount in (("old_1", date(2026, 10, 9), -12.5), ("old_2", date(2026, 11, 9), -3.0)):
        db_session.add(
            Transaction(
                id=txn_id,
                account_id=account_id,
                booking_date=day,
                amount=amount,
                currency="EUR",
                description="imported before the key",
            )
        )
    await db_session.commit()

    refused = await client.post(
        "/api/v1/transactions/import/keys", files=_csv(_TWO_WAY), data={"account_id": account_id}
    )

    assert refused.status_code == 422, refused.text
    detail = refused.json()["detail"]
    assert "09/10/2026" in detail
    assert "date_order" in detail
    assert backups_taken == []
    assert await _keys(db_session, account_id) == [None, None]

    answered = await client.post(
        "/api/v1/transactions/import/keys",
        files=_csv(_TWO_WAY),
        data={"account_id": account_id, "date_order": "dmy"},
    )
    assert answered.status_code == 200, answered.text
    assert answered.json()["written"] == 2
    assert None not in await _keys(db_session, account_id)
