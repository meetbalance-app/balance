"""A statement file that names no currency is in the account's currency (#1724).

Measured before the change: another bank's CSV without a currency column, imported through the
dialog's commit onto a USD account, was stored as EUR — the reader fell back to "EUR" and the
commit took that over without looking at the account. Such a row is converted at 1.0, breaks the
balance walk and falls outside the same-booking check, which compares within one currency. The
one-step route already fell back to the account's currency. Now the preflight both dialog routes
read fills in the account's currency where the file names none; a currency the file names stays.
"""

from __future__ import annotations

import json

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
_COMMIT = "/api/v1/transactions/import/bank/commit"
_ONE_STEP = "/api/v1/transactions/import"


async def _usd_account(db: AsyncSession, account_id: str = "acc_usd") -> str:
    db.add(
        Account(
            id=account_id,
            iban="US00DOLLAR0000000001",
            name="Dollar account",
            balance=0.0,
            currency="USD",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
        )
    )
    await db.commit()
    return account_id


def _file(text: str) -> dict:
    return {"file": ("export.csv", text.encode("utf-8"), "text/csv")}


async def _commit_all(client: AsyncClient, account_id: str, text: str) -> None:
    preflight = await client.post(_PREFLIGHT, data={"target_account_id": account_id}, files=_file(text))
    assert preflight.status_code == 200, preflight.text
    tokens = [row["import_token"] for row in preflight.json()["rows"]]
    commit = await client.post(
        _COMMIT,
        data={"target_account_id": account_id, "selected_tokens_json": json.dumps(tokens)},
        files=_file(text),
    )
    assert commit.status_code == 200, commit.text
    assert commit.json()["imported"] == len(tokens)


async def _currencies(db: AsyncSession, account_id: str) -> list[str]:
    result = await db.execute(select(Transaction.currency).where(Transaction.account_id == account_id))
    return sorted(result.scalars().all())


async def test_a_csv_without_a_currency_commits_in_the_accounts_currency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1724's acceptance: one line, no currency column, through the commit route, a USD account."""
    account_id = await _usd_account(db_session)
    await _commit_all(client, account_id, "booking_date,amount,description\n2026-05-15,-12.50,Coffee\n")
    assert await _currencies(db_session, account_id) == ["USD"]


async def test_the_review_shows_the_accounts_currency_too(client: AsyncClient, db_session: AsyncSession) -> None:
    account_id = await _usd_account(db_session)
    preflight = await client.post(
        _PREFLIGHT,
        data={"target_account_id": account_id},
        files=_file("booking_date,amount,description\n2026-05-15,-12.50,Coffee\n"),
    )
    assert preflight.status_code == 200, preflight.text
    assert [row["currency"] for row in preflight.json()["rows"]] == ["USD"]


async def test_a_currency_the_file_names_stays(client: AsyncClient, db_session: AsyncSession) -> None:
    """A currency column, or an amount column headed in euros, is the file naming its currency."""
    account_id = await _usd_account(db_session)
    await _commit_all(
        client,
        account_id,
        "booking_date,amount,currency,description\n2026-05-15,-12.50,eur,Coffee\n"
        "2026-05-16,-3.00,,Tea\n",
    )
    assert await _currencies(db_session, account_id) == ["EUR", "USD"]


async def test_an_amount_headed_in_euros_names_the_currency(client: AsyncClient, db_session: AsyncSession) -> None:
    account_id = await _usd_account(db_session)
    await _commit_all(client, account_id, "Datum,Bedrag (EUR),Omschrijving\n15-05-2026,-12.50,Coffee\n")
    assert await _currencies(db_session, account_id) == ["EUR"]


async def test_without_an_account_the_review_still_says_euro(client: AsyncClient) -> None:
    """No account chosen and none named: the review shows the euro it always showed, never a blank."""
    preflight = await client.post(_PREFLIGHT, files=_file("booking_date,amount,description\n2026-05-15,-12.50,Coffee\n"))
    assert preflight.status_code == 200, preflight.text
    assert [row["currency"] for row in preflight.json()["rows"]] == ["EUR"]


async def test_the_one_step_route_takes_the_accounts_currency_as_before(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    account_id = await _usd_account(db_session)
    response = await client.post(
        _ONE_STEP,
        data={"account_id": account_id},
        files=_file("booking_date,amount,description\n2026-05-15,-12.50,Coffee\n"),
    )
    assert response.status_code == 200, response.text
    assert await _currencies(db_session, account_id) == ["USD"]
