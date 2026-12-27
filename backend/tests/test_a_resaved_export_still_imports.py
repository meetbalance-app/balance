"""A Balance CSV export that a comma-decimal spreadsheet saved again still imports.

Since #1850 both import routes read a file whose header is one of the CSV exports' own as the
plain decimals Balance writes ("-12.50", "-1.234"), so a dinar amount comes back through the
import. The header was all they looked at, and a spreadsheet set to a comma-decimal locale (Excel
or LibreOffice in Dutch) that saves the export again keeps the header, puts ';' between the cells
and writes "-12,50" for the amount.

Read off the code before the change: every row whose amount carried a decimal comma was refused,
as "not a plain decimal amount" on the one-step route and as "the date or the amount could not be
read" in the review, and only a whole amount, with no separator to read, came through; before
#1850 the shared rule read "-12,50". It reads it again: a file whose amounts are not all plain
decimals goes to that rule. A thousand the spreadsheet wrote as "1.234" beside them is refused
there as ambiguous, where the plain-decimal reading took it for 1.234.
"""

from __future__ import annotations

import csv
import io
import json
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.bank_importers import AMBIGUOUS_AMOUNT_MESSAGE
from app.services.export_amounts import TRANSACTIONS_CSV_HEADER

_TRANSACTIONS_CSV = "/api/v1/transactions/export"
_REPORTS_CSV = "/api/v1/dashboard/export/csv"
_ONE_STEP = "/api/v1/transactions/import"
_PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
_COMMIT = "/api/v1/transactions/import/bank/commit"

#: (id, amount as stored, currency). Each reads one way once the spreadsheet writes it with a
#: comma; a dinar's "-1,234" reads two ways under the shared rule, so it is not among them.
_ROWS: tuple[tuple[str, float, str], ...] = (
    ("t_eur", -12.5, "EUR"),
    ("t_usd", 19.99, "USD"),
    ("t_jpy", 1234.0, "JPY"),
    ("t_big", 1234567.89, "EUR"),
)

Importer = Callable[[AsyncClient, bytes], Awaitable[None]]


async def _seed_account(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_x",
            iban="NL00BANK0000000001",
            name="Checking",
            balance=1234.5,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    await db.commit()


async def _seed(db: AsyncSession) -> None:
    await _seed_account(db)
    for offset, (txn_id, amount, currency) in enumerate(_ROWS):
        db.add(
            Transaction(
                id=txn_id,
                account_id="acc_x",
                booking_date=date(2026, 6, 1 + offset),
                value_date=date(2026, 6, 1 + offset),
                amount=amount,
                currency=currency,
                description=f"Row {txn_id}",
                counterparty_name="Shop",
                is_internal_transfer=False,
            )
        )
    await db.commit()


def _resaved(body: bytes) -> bytes:
    """The export as a spreadsheet set to Dutch saves it again: ';' between the cells and a comma
    for the decimal sign. The header and every other cell stay as the export wrote them."""
    rows = list(csv.reader(io.StringIO(body.decode("utf-8-sig"))))
    amount = rows[0].index("amount")
    for row in rows[1:]:
        row[amount] = row[amount].replace(".", ",")
    out = io.StringIO()
    csv.writer(out, delimiter=";").writerows(rows)
    return out.getvalue().encode()


def _file(*amounts: str) -> bytes:
    """A transactions export as that spreadsheet saved it, one row in euros per amount."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(TRANSACTIONS_CSV_HEADER)
    for offset, amount in enumerate(amounts):
        writer.writerow([
            f"t_{offset}", f"2026-06-0{offset + 1}", amount, "EUR", "Shop", "", f"Row {offset}",
            "", "False", "False", "", "", "",
        ])
    return out.getvalue().encode()


async def _held(db: AsyncSession) -> Counter[tuple[int | None, str]]:
    """The account's amounts, as the whole minor units the ledger holds, with their currency."""
    db.expire_all()
    rows = await db.execute(
        select(Transaction.amount_minor, Transaction.currency).where(Transaction.account_id == "acc_x")
    )
    return Counter((minor, currency) for minor, currency in rows.all())


async def _import_one_step(client: AsyncClient, body: bytes) -> None:
    resp = await client.post(
        _ONE_STEP, data={"account_id": "acc_x"}, files={"file": ("export.csv", body, "text/csv")}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["errors"] == []


async def _import_reviewed(client: AsyncClient, body: bytes) -> None:
    files = {"file": ("export.csv", body, "text/csv")}
    preflight = await client.post(_PREFLIGHT, data={"target_account_id": "acc_x"}, files=files)
    assert preflight.status_code == 200, preflight.text
    assert preflight.json()["skipped_entries"] == []
    tokens = [row["import_token"] for row in preflight.json()["rows"]]
    commit = await client.post(
        _COMMIT,
        data={"target_account_id": "acc_x", "selected_tokens_json": json.dumps(tokens)},
        files=files,
    )
    assert commit.status_code == 200, commit.text


@pytest.mark.parametrize("route", [_TRANSACTIONS_CSV, _REPORTS_CSV])
@pytest.mark.parametrize("importer", [_import_one_step, _import_reviewed], ids=["one-step", "reviewed"])
async def test_an_export_saved_again_with_comma_decimals_comes_back_without_a_difference(
    client: AsyncClient, db_session: AsyncSession, route: str, importer: Importer
) -> None:
    await _seed(db_session)
    before = await _held(db_session)
    assert sum(before.values()) == len(_ROWS) and None not in {minor for minor, _ in before}

    resp = await client.get(route)
    assert resp.status_code == 200, resp.text
    body = _resaved(resp.content)
    # The file the import is handed is the spreadsheet's, not the export as Balance wrote it.
    assert b";-12,50;" in body and b"-12.50" not in body
    await db_session.execute(delete(Transaction).where(Transaction.account_id == "acc_x"))
    await db_session.commit()

    await importer(client, body)
    assert await _held(db_session) == before


async def test_a_thousand_the_spreadsheet_grouped_is_refused_by_the_one_step_route(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Beside a comma decimal, "1.234" is a thousand in the spreadsheet's writing: refused as
    ambiguous, never imported as 1.234."""
    await _seed_account(db_session)
    resp = await client.post(
        _ONE_STEP,
        data={"account_id": "acc_x"},
        files={"file": ("export.csv", _file("-12,50", "1.234"), "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["errors"] == [{"row": 3, "message": AMBIGUOUS_AMOUNT_MESSAGE}]
    assert await _held(db_session) == Counter({(-1250, "EUR"): 1})


async def test_a_thousand_the_spreadsheet_grouped_is_refused_by_the_review(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session)
    files = {"file": ("export.csv", _file("-12,50", "1.234"), "text/csv")}
    preflight = await client.post(_PREFLIGHT, data={"target_account_id": "acc_x"}, files=files)
    assert preflight.status_code == 200, preflight.text
    assert preflight.json()["skipped_entries"] == [f"row 3: {AMBIGUOUS_AMOUNT_MESSAGE}"]
    assert [row["line_number"] for row in preflight.json()["rows"]] == [2]
