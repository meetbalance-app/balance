"""What leaves Balance for another program carries its amounts as exact text (#1850, ADR-0045).

The owner's choice 2 on plan #1811 (30 September 2026): the app's API keeps JSON numbers, and what
is meant for export and for accounting sends each amount as text with exactly its currency's
decimals ("12.30", "1234", "-1.234"), so no float sits anywhere on the way.

Measured before the change, on these rows: the data export wrote every amount as a JSON number
under format version 1 (`-12.5`, `0.30000000000000004`), and both CSV exports wrote Python's text
of the float (`-12.5`, `0.30000000000000004`, `1234.0`). A CSV export of an account holding a
dinar amount (`-1.234`, three decimals) did not come back through the import: the reader refused
the cell as ambiguous ("1.234" reads as a thousand in one convention), on both import routes.

THE ROUND TRIP is the export, the account emptied, and the file imported into it again, through
the one-step route and through the dialog's review and commit: every amount comes back to the
minor unit, in its currency.
"""

from __future__ import annotations

import csv
import io
import json
from collections import Counter
from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.rule import Rule
from app.models.transaction import Transaction
from tests.conftest import BaseCurrency

pytestmark = pytest.mark.asyncio

_DATA = "/api/v1/system/export/data"
_TRANSACTIONS_CSV = "/api/v1/transactions/export"
_REPORTS_CSV = "/api/v1/dashboard/export/csv"
_ONE_STEP = "/api/v1/transactions/import"
_PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
_COMMIT = "/api/v1/transactions/import/bank/commit"

#: (id, amount as stored, currency, the text it leaves as). `0.1 + 0.2` is float noise on a whole
#: cent; the yen has no decimals and the dinar three.
_ROWS: tuple[tuple[str, float, str, str], ...] = (
    ("t_eur", -12.5, "EUR", "-12.50"),
    ("t_noise", 0.1 + 0.2, "EUR", "0.30"),
    ("t_usd", 19.99, "USD", "19.99"),
    ("t_jpy", 1234.0, "JPY", "1234"),
    ("t_kwd", -1.234, "KWD", "-1.234"),
    ("t_big", 1234567.89, "EUR", "1234567.89"),
)


async def _seed(db: AsyncSession) -> None:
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
            savings_goal=500.0,
        )
    )
    db.add(Category(id="cat_x", name="Groceries", monthly_budget=250.0))
    db.add(Rule(pattern="SHOP", match_field="description", priority=1, amount_min=10.0, is_active=True))
    db.add(
        Investment(
            id="inv_x",
            name="Fund",
            kind="etf",
            quantity=3.5,
            current_value=1500.25,
            cost_basis=1000.0,
            currency="USD",
            is_active=True,
        )
    )
    db.add(ManualAsset(id="ast_x", name="House", kind="property", current_value=350000.0, currency="EUR", is_active=True))
    await db.flush()
    for offset, (txn_id, amount, currency, _) in enumerate(_ROWS):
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


def _csv(body: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))


def _floats(node: Any, path: str = "") -> set[str]:
    """Where in a parsed JSON document a float stands, by key path."""
    if isinstance(node, dict):
        return set().union(*(_floats(value, f"{path}.{key}") for key, value in node.items()))
    if isinstance(node, list):
        return set().union(*(_floats(value, f"{path}[]") for value in node))
    return {path} if isinstance(node, float) else set()


# ── The data export ───────────────────────────────────────────────────────────────────────────


async def test_the_data_export_sends_every_amount_as_text_and_names_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    resp = await client.get(_DATA)
    assert resp.status_code == 200, resp.text
    bundle = json.loads(resp.content)

    assert bundle["meta"]["version"] == 2
    assert bundle["meta"]["base_currency"] == base_currency.code
    # A quantity is not an amount (ADR-0045, decision 7): it is the one number with decimals left.
    assert _floats(bundle) == {".investments[].quantity"}

    account = next(a for a in bundle["accounts"] if a["id"] == "acc_x")
    assert (account["balance"], account["savings_goal"]) == ("1234.50", "500.00")
    category = next(c for c in bundle["categories"] if c["id"] == "cat_x")
    assert category["monthly_budget"] == "250.00"
    rule = next(r for r in bundle["rules"] if r["pattern"] == "SHOP")
    assert (rule["amount_min"], rule["amount_max"]) == ("10.00", None)
    investment = next(i for i in bundle["investments"] if i["id"] == "inv_x")
    assert (investment["current_value"], investment["cost_basis"]) == ("1500.25", "1000.00")
    asset = next(m for m in bundle["manual_assets"] if m["id"] == "ast_x")
    assert asset["current_value"] == "350000.00"
    sent = {t["id"]: (t["amount"], t["currency"]) for t in bundle["transactions"]}
    assert sent == {txn_id: (text, currency) for txn_id, _, currency, text in _ROWS}


# ── The CSV exports ───────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("route", [_TRANSACTIONS_CSV, _REPORTS_CSV])
async def test_a_csv_export_writes_each_amount_with_its_currencys_decimals(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    await _seed(db_session)
    resp = await client.get(route)
    assert resp.status_code == 200, resp.text
    written = sorted((row["amount"], row["currency"]) for row in _csv(resp.content))
    assert written == sorted((text, currency) for _, _, currency, text in _ROWS)


async def _held(db: AsyncSession) -> Counter[tuple[int | None, str]]:
    """The account's amounts, as the whole minor units the ledger holds, with their currency."""
    db.expire_all()
    rows = await db.execute(
        select(Transaction.amount_minor, Transaction.currency).where(Transaction.account_id == "acc_x")
    )
    return Counter((minor, currency) for minor, currency in rows.all())


async def _import_one_step(client: AsyncClient, body: bytes) -> None:
    resp = await client.post(
        _ONE_STEP,
        data={"account_id": "acc_x"},
        files={"file": ("export.csv", body, "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["errors"] == []


async def _import_reviewed(client: AsyncClient, body: bytes) -> None:
    files = {"file": ("export.csv", body, "text/csv")}
    preflight = await client.post(_PREFLIGHT, data={"target_account_id": "acc_x"}, files=files)
    assert preflight.status_code == 200, preflight.text
    tokens = [row["import_token"] for row in preflight.json()["rows"]]
    commit = await client.post(
        _COMMIT,
        data={"target_account_id": "acc_x", "selected_tokens_json": json.dumps(tokens)},
        files=files,
    )
    assert commit.status_code == 200, commit.text


@pytest.mark.parametrize("route", [_TRANSACTIONS_CSV, _REPORTS_CSV])
@pytest.mark.parametrize("importer", [_import_one_step, _import_reviewed], ids=["one-step", "reviewed"])
async def test_a_csv_export_comes_back_through_the_import_without_a_difference(
    client: AsyncClient, db_session: AsyncSession, route: str, importer: Any
) -> None:
    await _seed(db_session)
    before = await _held(db_session)
    assert sum(before.values()) == len(_ROWS) and None not in {minor for minor, _ in before}

    resp = await client.get(route)
    assert resp.status_code == 200, resp.text
    await db_session.execute(delete(Transaction).where(Transaction.account_id == "acc_x"))
    await db_session.commit()

    await importer(client, resp.content)
    assert await _held(db_session) == before
