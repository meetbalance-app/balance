"""Every place a currency is entered refuses a code that does not exist (#1886).

Measured on the tree of #1881 (1 October 2026): there was no list of codes. `core/money.py` checked
the shape (`[A-Z]{3}`), so `XYZ` was taken everywhere, and the scenario events (gone with #1392)
checked only the length, so the API fuzzer stored `€€€` and the dashboard answered 500. The owner's decision of
1 October 2026: lower case is taken and stored in capitals (`eur` is `EUR`); only a code that does
not exist is a 422. So per write route: `XYZ` and `€€€` are refused with the code named, `eur` is
stored as `EUR`, and `EUR`, `USD` and `KWD` are taken. The statement imports skip a row whose file
names such a code, with a sentence that names it. A row stored before this, with a code nobody may
enter now, still reads.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import money
from app.models.account import Account
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.transaction import Transaction
from app.services.base_currency import BASE_CURRENCIES

pytestmark = pytest.mark.asyncio

REFUSED = ["XYZ", "€€€"]
TAKEN = ["EUR", "USD", "KWD"]


def _names_the_code(response: Response, code: str) -> bool:
    return code in json.dumps(response.json()["detail"], ensure_ascii=False)


# ── the list against what the app itself offers ─────────────────────────────────────────


async def test_every_country_currency_and_every_base_is_listed() -> None:
    """What the app itself offers — a country's default currency, a base — is never refused."""
    countries = json.loads(
        (Path(__file__).resolve().parents[1] / "app" / "data" / "countries.json").read_text()
    )["countries"]
    defaults = {entry["currency"] for entry in countries.values() if "currency" in entry}
    assert defaults <= money.ISO_4217
    assert BASE_CURRENCIES <= money.ISO_4217


# ── accounts ───────────────────────────────────────────────────────────────────────────────


def _account_body(currency: str, iban: str = "NL00MANU0000000001") -> dict[str, object]:
    return {"iban": iban, "name": "Savings", "balance": 10, "currency": currency}


@pytest.mark.parametrize("code", REFUSED)
async def test_an_account_in_an_unknown_currency_is_refused(client: AsyncClient, code: str) -> None:
    response = await client.post("/api/v1/accounts", json=_account_body(code))
    assert response.status_code == 422, response.text
    assert _names_the_code(response, code)


@pytest.mark.parametrize("code", TAKEN)
async def test_an_account_in_a_real_currency_is_taken(client: AsyncClient, code: str) -> None:
    response = await client.post("/api/v1/accounts", json=_account_body(code))
    assert response.status_code in (200, 201), response.text
    assert response.json()["currency"] == code


async def test_an_account_in_lower_case_is_stored_in_capitals(client: AsyncClient, db_session: AsyncSession) -> None:
    response = await client.post("/api/v1/accounts", json=_account_body("eur"))
    assert response.status_code in (200, 201), response.text
    stored = await db_session.get(Account, response.json()["id"])
    assert stored is not None and stored.currency == "EUR"


# ── manual assets ──────────────────────────────────────────────────────────────────────────


async def _asset(client: AsyncClient) -> str:
    response = await client.post("/api/v1/assets", json={"name": "House", "current_value": 1000, "currency": "EUR"})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


@pytest.mark.parametrize("code", REFUSED)
async def test_an_asset_in_an_unknown_currency_is_refused(client: AsyncClient, code: str) -> None:
    created = await client.post("/api/v1/assets", json={"name": "House", "current_value": 1000, "currency": code})
    assert created.status_code == 422, created.text
    assert _names_the_code(created, code)
    patched = await client.patch(f"/api/v1/assets/{await _asset(client)}", json={"currency": code})
    assert patched.status_code == 422, patched.text
    assert _names_the_code(patched, code)


@pytest.mark.parametrize("code", TAKEN)
async def test_an_asset_in_a_real_currency_is_taken(client: AsyncClient, code: str) -> None:
    created = await client.post("/api/v1/assets", json={"name": "House", "current_value": 1000, "currency": code})
    assert created.status_code == 201, created.text
    assert created.json()["currency"] == code
    patched = await client.patch(f"/api/v1/assets/{await _asset(client)}", json={"currency": code})
    assert patched.status_code == 200, patched.text
    assert patched.json()["currency"] == code


async def test_an_asset_in_lower_case_is_stored_in_capitals(client: AsyncClient, db_session: AsyncSession) -> None:
    created = await client.post("/api/v1/assets", json={"name": "House", "current_value": 1000, "currency": "eur"})
    assert created.status_code == 201, created.text
    patched = await client.patch(f"/api/v1/assets/{created.json()['id']}", json={"currency": "usd"})
    assert patched.status_code == 200, patched.text
    stored = await db_session.get(ManualAsset, created.json()["id"])
    assert stored is not None
    await db_session.refresh(stored)
    assert (created.json()["currency"], stored.currency) == ("EUR", "USD")


# ── investments ────────────────────────────────────────────────────────────────────────────


async def _investment(client: AsyncClient) -> str:
    response = await client.post("/api/v1/investments", json={"name": "Fund", "current_value": 1000, "currency": "EUR"})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


@pytest.mark.parametrize("code", REFUSED)
async def test_an_investment_in_an_unknown_currency_is_refused(client: AsyncClient, code: str) -> None:
    created = await client.post("/api/v1/investments", json={"name": "Fund", "current_value": 1000, "currency": code})
    assert created.status_code == 422, created.text
    assert _names_the_code(created, code)
    patched = await client.patch(f"/api/v1/investments/{await _investment(client)}", json={"currency": code})
    assert patched.status_code == 422, patched.text
    assert _names_the_code(patched, code)


@pytest.mark.parametrize("code", TAKEN)
async def test_an_investment_in_a_real_currency_is_taken(client: AsyncClient, code: str) -> None:
    created = await client.post("/api/v1/investments", json={"name": "Fund", "current_value": 1000, "currency": code})
    assert created.status_code == 201, created.text
    assert created.json()["currency"] == code
    patched = await client.patch(f"/api/v1/investments/{await _investment(client)}", json={"currency": code})
    assert patched.status_code == 200, patched.text
    assert patched.json()["currency"] == code


async def test_an_investment_in_lower_case_is_stored_in_capitals(client: AsyncClient, db_session: AsyncSession) -> None:
    created = await client.post("/api/v1/investments", json={"name": "Fund", "current_value": 1000, "currency": "eur"})
    assert created.status_code == 201, created.text
    patched = await client.patch(f"/api/v1/investments/{created.json()['id']}", json={"currency": "usd"})
    assert patched.status_code == 200, patched.text
    stored = await db_session.get(Investment, created.json()["id"])
    assert stored is not None
    await db_session.refresh(stored)
    assert (created.json()["currency"], stored.currency) == ("EUR", "USD")


# ── the base currency (Settings → Region) ──────────────────────────────────────────────────


@pytest.mark.parametrize("code", REFUSED)
async def test_a_base_that_is_no_code_is_refused_and_named(client: AsyncClient, code: str) -> None:
    response = await client.put("/api/v1/region", json={"base_currency": code})
    assert response.status_code == 422, response.text
    assert _names_the_code(response, code)
    assert "ISO 4217" in response.text


async def test_a_real_code_without_an_ecb_quote_keeps_its_own_refusal(client: AsyncClient) -> None:
    """#1851's rule stays: KWD exists, so it reaches the base's own check, which wants a quote."""
    response = await client.put("/api/v1/region", json={"base_currency": "KWD"})
    assert response.status_code == 422, response.text
    assert isinstance(response.json()["detail"], str) and "ECB" in response.json()["detail"]


@pytest.mark.usefixtures("fresh_installation")
async def test_a_base_in_lower_case_is_taken_in_capitals(client: AsyncClient) -> None:
    response = await client.put("/api/v1/region", json={"base_currency": "usd"})
    assert response.status_code == 200, response.text
    assert response.json()["base_currency"] == "USD"


# ── the statement imports ──────────────────────────────────────────────────────────────────

_PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
_COMMIT = "/api/v1/transactions/import/bank/commit"
_ONE_STEP = "/api/v1/transactions/import"
_CSV = (
    "booking_date,amount,currency,description\n"
    "2026-05-15,-12.50,XYZ,Coffee\n"
    "2026-05-16,-3.00,usd,Tea\n"
    "2026-05-17,-4.00,,Cake\n"
)
_CAMT = """<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">
  <BkToCstmrStmt>
    <Stmt>
      <Acct><Id><IBAN>NL00TEST0000000001</IBAN></Id><Ccy>EUR</Ccy></Acct>
      <Ntry>
        <NtryRef>REF-1</NtryRef>
        <Amt Ccy="XYZ">12.50</Amt>
        <CdtDbtInd>DBIT</CdtDbtInd>
        <BookgDt><Dt>2026-05-15</Dt></BookgDt>
      </Ntry>
      <Ntry>
        <NtryRef>REF-2</NtryRef>
        <Amt Ccy="usd">3.00</Amt>
        <CdtDbtInd>DBIT</CdtDbtInd>
        <BookgDt><Dt>2026-05-16</Dt></BookgDt>
      </Ntry>
    </Stmt>
  </BkToCstmrStmt>
</Document>
"""


async def _eur_account(db: AsyncSession) -> str:
    db.add(Account(id="acc_entry", iban="NL00TEST0000000001", name="Checking", balance=0.0, currency="EUR",
                   is_active=True, is_manual=True, manual_account_kind="checking"))
    await db.commit()
    return "acc_entry"


async def _stored(db: AsyncSession, account_id: str) -> list[tuple[str, float]]:
    result = await db.execute(
        select(Transaction.currency, Transaction.amount).where(Transaction.account_id == account_id)
    )
    return sorted((currency, amount) for currency, amount in result.all())


def _file(name: str, text: str) -> dict[str, tuple[str, bytes, str]]:
    return {"file": (name, text.encode("utf-8"), "text/csv")}


async def test_the_review_skips_a_row_in_an_unknown_currency_and_names_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    account_id = await _eur_account(db_session)
    preflight = await client.post(_PREFLIGHT, data={"target_account_id": account_id}, files=_file("x.csv", _CSV))
    assert preflight.status_code == 200, preflight.text
    body = preflight.json()
    assert [row["currency"] for row in body["rows"]] == ["USD", "EUR"]
    assert any("XYZ" in entry and "ISO 4217" in entry for entry in body["skipped_entries"]), body["skipped_entries"]
    tokens = [row["import_token"] for row in body["rows"]]
    commit = await client.post(
        _COMMIT,
        data={"target_account_id": account_id, "selected_tokens_json": json.dumps(tokens)},
        files=_file("x.csv", _CSV),
    )
    assert commit.status_code == 200, commit.text
    assert await _stored(db_session, account_id) == [("EUR", -4.0), ("USD", -3.0)]


async def test_the_one_step_route_refuses_the_row_and_names_the_code(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    account_id = await _eur_account(db_session)
    response = await client.post(_ONE_STEP, data={"account_id": account_id}, files=_file("x.csv", _CSV))
    assert response.status_code == 200, response.text
    errors = response.json()["errors"]
    assert [error["row"] for error in errors] == [2] and "XYZ" in errors[0]["message"], errors
    assert await _stored(db_session, account_id) == [("EUR", -4.0), ("USD", -3.0)]


async def test_a_camt_entry_in_an_unknown_currency_is_skipped_and_named(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    account_id = await _eur_account(db_session)
    response = await client.post(_ONE_STEP, data={"account_id": account_id}, files=_file("x.xml", _CAMT))
    assert response.status_code == 200, response.text
    errors = response.json()["errors"]
    assert len(errors) == 1 and "XYZ" in errors[0]["message"], errors
    assert await _stored(db_session, account_id) == [("USD", -3.0)]


# ── a row stored before this still reads ──────────────────────────────────────────────────


async def test_rows_already_in_an_unknown_currency_still_list(client: AsyncClient, db_session: AsyncSession) -> None:
    db_session.add_all([
        Account(id="acc_xyz", iban="NL00TEST0000000009", name="Old", balance=5.0, currency="XYZ", is_active=True),
        ManualAsset(id="ast_xyz", name="Old asset", kind="other_asset", current_value=5.0, currency="XYZ"),
        Investment(id="inv_xyz", name="Old fund", kind="other", current_value=5.0, currency="XYZ"),
        Transaction(id="tx_xyz", account_id="acc_xyz", booking_date=date(2026, 5, 15), amount=-1.0, currency="XYZ"),
    ])
    await db_session.commit()
    for path in ("/api/v1/accounts", "/api/v1/assets", "/api/v1/investments", "/api/v1/transactions"):
        response = await client.get(path)
        assert response.status_code == 200, (path, response.text)
        assert "XYZ" in response.text, path
