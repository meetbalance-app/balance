"""An ICS credit-card statement through the dialog's two steps, the check and the commit (#1552).

`test_bank_importers.py` reads the statement; this follows it to the ledger. The file names no
IBAN of the card, so it links only the account that carries its ICS customer number (the owner's
decision of 25 September 2026), never one that carries the issuer's own IBAN: that IBAN is ICS's
account, never the card. And the row keeps the day of the purchase beside the
day it was booked, in the `transaction_date` column the sync already fills.
"""

from __future__ import annotations

import json
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

# The shape of `pdftotext -layout` on a real ICS statement; every name, number and amount is made up.
_ISSUER_IBAN = "NL91ABNA0417164300"
_STATEMENT = (
    "International Card Services BV                               www.icscards.nl/card\n"
    f"Postbus 12345                                                Bankrek. {_ISSUER_IBAN}\n"
    "1100 AA Diemen                                               BIC: ABNANL2A\n"
    "\n"
    "     Datum                                   ICS-klantnummer      Volgnummer      Bladnummer\n"
    "     3 september 2026                        12345678901          8               1 van 1\n"
    "     Vorig openstaand saldo                  Totaal ontvangen betalingen      Totaal nieuwe uitgaven      Nieuw openstaand saldo\n"
    "     € 150,00                     Af   € 150,00          Bij      € 12,50           Af   € 12,50          Af\n"
    "\n"
    "          Datum          Datum      Omschrijving                                       Bedrag in          Bedrag in\n"
    "          transactie     boeking                                                       vreemde valuta     euro's\n"
    "\n"
    "          21 aug.        21 aug.    GEINCASSEERD VORIG SALDO                                         150,00     Bij\n"
    "\n"
    "          Uw Card met als laatste vier cijfers 1234\n"
    "          J. JANSEN\n"
    "          20 aug.        22 aug.    BAKKERIJ DE KORENAAR       UTRECHT        NL                   12,50     Af\n"
    "      Het openstaand saldo van € 12,50 wordt omstreeks 24 september 2026 van uw tegenrekening\n"
    "      NL22INGB0001234567 met machtigingskenmerk C123456789012345 geïncasseerd.\n"
)


def _account(account_id: str, iban: str, kind: str) -> Account:
    return Account(
        id=account_id,
        iban=iban,
        name=account_id,
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        manual_account_kind=kind,
    )


@pytest.mark.asyncio
async def test_an_ics_statement_links_no_account_by_itself_and_keeps_the_purchase_date(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1552: the ABN AMRO reader claimed this file and refused it (422, no rows). Read by its own
    reader it links no account that lacks its customer number, and the commit writes the
    transaction date beside the booking."""
    # An account that carries the issuer's IBAN, as a reader might have typed it somewhere: the file
    # is not linked to it, because that IBAN is ICS's own account and not the card.
    db_session.add_all(
        [_account("acc_issuer", _ISSUER_IBAN, "checking"), _account("acc_card", "CARD12345678", "card")]
    )
    await db_session.commit()
    upload = {"file": ("2026-09.txt", _STATEMENT.encode("utf-8"), "text/plain")}

    preflight = await client.post("/api/v1/transactions/import/bank/preflight", files=upload)
    assert preflight.status_code == 200, preflight.text
    body = preflight.json()
    assert (body["bank_key"], body["bank_name"]) == ("ics_card_text", "ICS")
    assert body["account_resolution"]["detected_iban"] is None
    assert body["account_resolution"]["matched_account_id"] is None
    assert body["account_resolution"]["needs_manual_linking"] is True
    assert body["total_rows"] == 2

    commit = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={
            "target_account_id": "acc_card",
            "selected_tokens_json": json.dumps([row["import_token"] for row in body["rows"]]),
        },
        files=upload,
    )
    assert commit.status_code == 200, commit.text
    assert commit.json()["imported"] == 2

    rows = (
        await db_session.execute(select(Transaction).where(Transaction.account_id == "acc_card"))
    ).scalars().all()
    (bakery,) = [tx for tx in rows if tx.counterparty_name == "BAKKERIJ DE KORENAAR"]
    assert bakery.amount == pytest.approx(-12.50)
    assert (bakery.transaction_date, bakery.booking_date) == (date(2026, 8, 20), date(2026, 8, 22))


@pytest.mark.asyncio
async def test_an_ics_statement_links_the_card_that_carries_its_customer_number(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1552, the owner's decision of 25 September 2026: the customer number is the card account's
    identifier. A card made under it (the dialog keeps the number where an IBAN goes) is linked by
    the next statement, as an account is by a file's IBAN. The number and the issuer's IBAN go to
    the dialog, which prefills the one and proposes the other (#1553)."""
    db_session.add(_account("acc_card", "12345678901", "card"))
    await db_session.commit()
    upload = {"file": ("2026-09.txt", _STATEMENT.encode("utf-8"), "text/plain")}

    preflight = await client.post("/api/v1/transactions/import/bank/preflight", files=upload)
    assert preflight.status_code == 200, preflight.text
    resolution = preflight.json()["account_resolution"]
    assert resolution["matched_account_id"] == "acc_card"
    assert resolution["needs_manual_linking"] is False
    assert resolution["detected_iban"] is None
    assert resolution["detected_account_number"] == "12345678901"
    assert resolution["proposed_settlement_iban"] == _ISSUER_IBAN
