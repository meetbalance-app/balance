"""The counterparty of an MT940 or CAMT.053 entry, read from all of the entry (#1963).

WHAT WAS WRONG.
  * An MT940 bank cuts the `:86:` details of an entry into lines of 65 characters, mid-value. The
    reader matched each line on its own, so a name or an IBAN that crossed a line end came in cut
    short, or not at all.
  * Without a tag in front of it, the reader took the first word shaped like an IBAN: in an ABN AMRO
    direct debit that is the creditor's ID behind `INCASSANT:`, which then stood as the
    counterparty's account, ahead of the account behind `IBAN:`.
  * A CAMT.053 entry was read from its first `TxDtls` and that one's first `Ustrd` alone. The text in
    `AddtlTxInf` and `AddtlNtryInf`, where a card payment carries its merchant, was never read, so a
    card payment came in with no name and no description, and a party named in a later `TxDtls` of
    a batch was lost.
Without the name, or with the wrong IBAN, the same-booking check did not know the copy the bank link
brought of the same payment, and the payment counted twice.

A BATCH STAYS ONE ROW. A CAMT.053 entry holding several payments is the one movement on the account,
as the bank link delivers it: it is read as one row of the entry's amount, with every payment's text,
the party where all its payments name one and no party where they name several, and the review marks
it as a batch.

THE KEY OF THEN. The re-import key is made of the entry's own fields (MT940), or of its reference or
XML (CAMT.053), which none of this moves: a file imported before is still known. The keys below were
written down on the code before the fix.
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
from app.services import statement_formats as sf

pytestmark = pytest.mark.asyncio

ACCOUNT = "acc_1963"
SUPPLIER_IBAN = "NL44RABO0123456789"
ENERGY_IBAN = "NL20INGB0001234567"
PRINTER_IBAN = "NL02ABNA0123456789"
MUNICIPALITY_IBAN = "NL69INGB0123456789"
#: A creditor's ID whose digits happen to pass the IBAN check as well, so only the label keeps it out.
CREDITOR_ID = "NL63ZZZ341234560000"


def _slots(*fields: str) -> str:
    """ABN AMRO's free-format details: each field padded to columns of 33, as the #101 layouts."""
    return "".join(field.ljust(33 * -(-len(field) // 32)) for field in fields).rstrip()


def _lines_of_65(details: str) -> list[str]:
    """The details as the file carries them: cut every 65 characters, mid-word or not."""
    return [details[i : i + 65] for i in range(0, len(details), 65)]


#: One `:86:` per shape (details, amount, the name and IBAN the bank means). Every value is invented.
MT940_ENTRIES = {
    # ABN AMRO free format: the name crosses the first line end.
    "abn-transfer": (
        _slots(
            "SEPA OVERBOEKING", "NAAM: STICHTING VOORBEELDFONDS NEDERLAND", "OMSCHRIJVING: GIFT",
            f"IBAN: {SUPPLIER_IBAN}", "BIC: RABONL2U",
        ),
        "25,00",
        ("STICHTING VOORBEELDFONDS NEDERLAND", SUPPLIER_IBAN),
    ),
    # ABN AMRO direct debit: the creditor's ID comes first, the debited account behind `IBAN:`.
    "abn-direct-debit": (
        _slots(
            "SEPA INCASSO ALGEMEEN DOORLOPEND", f"INCASSANT: {CREDITOR_ID}", "NAAM: ENERGIEBEDRIJF VOORBEELD NV",
            "MACHTIGING: 0012345678", "OMSCHRIJVING: TERMIJN JANUARI", f"IBAN: {ENERGY_IBAN}",
        ),
        "45,00",
        ("ENERGIEBEDRIJF VOORBEELD NV", ENERGY_IBAN),
    ),
    # The same without an account: the creditor's ID is still no IBAN.
    "abn-direct-debit-no-account": (
        _slots(
            "SEPA INCASSO ALGEMEEN DOORLOPEND", f"INCASSANT: {CREDITOR_ID}", "NAAM: ENERGIEBEDRIJF VOORBEELD NV",
            "MACHTIGING: 0012345678", "OMSCHRIJVING: TERMIJN FEBRUARI",
        ),
        "46,00",
        ("ENERGIEBEDRIJF VOORBEELD NV", None),
    ),
    # The SEPA slash tags: `/NAME/` cut after its first letter, the IBAN after sixteen characters.
    "sepa-tags-direct-debit": (
        f"/TRTP/SEPA Incasso algemeen doorlopend/CSID/{CREDITOR_ID}/NAME/Energiebedrijf Voorbeeld NV"
        "/MARF/0012345678/REMI/Termijn januari 2026 klantnummer 1234567 contract 98765"
        f"/IBAN/{ENERGY_IBAN}/BIC/INGBNL2A/EREF/TERMIJN-2026-01",
        "47,00",
        ("Energiebedrijf Voorbeeld NV", ENERGY_IBAN),
    ),
    # The SEPA slash tags: the name crosses the first line end.
    "sepa-tags-ideal": (
        f"/TRTP/iDEAL/IBAN/{SUPPLIER_IBAN}/BIC/RABONL2U/NAME/Stichting Voorbeeldfonds Nederland"
        "/REMI/0050001234567890 Gift december/EREF/12-05-2026 10:21 0050001234567890",
        "10,00",
        ("Stichting Voorbeeldfonds Nederland", SUPPLIER_IBAN),
    ),
    # ABN AMRO acceptgiro: the name ends the second line and the payment reference, under a label of
    # ABN AMRO's own, opens the third.
    "abn-acceptgiro": (
        _slots(
            "SEPA ACCEPTGIROBETALING", f"IBAN: {MUNICIPALITY_IBAN}", "BIC: INGBNL2A", "NAAM: GEMEENTE VOORBEELD",
            "BETALINGSKENM.: 1234567890123456",
        ),
        "120,00",
        ("GEMEENTE VOORBEELD", MUNICIPALITY_IBAN),
    ),
    # The same label, spelt without its dot, behind the name on one line.
    "abn-acceptgiro-label-in-line": (
        _slots(
            "SEPA ACCEPTGIROBETALING", f"IBAN: {MUNICIPALITY_IBAN}", "BIC: INGBNL2A", "OMSCHRIJVING: AANSLAG 2026",
            "NAAM: GEMEENTE VOORBEELD", "BETALINGSKENM: 1234567890123457",
        ),
        "121,00",
        ("GEMEENTE VOORBEELD", MUNICIPALITY_IBAN),
    ),
    # ABN AMRO direct debit whose description names another account, ahead of the `IBAN:` label.
    "abn-direct-debit-account-in-text": (
        _slots(
            "SEPA INCASSO ALGEMEEN DOORLOPEND", f"INCASSANT: {CREDITOR_ID}", "NAAM: ENERGIEBEDRIJF VOORBEELD NV",
            "MACHTIGING: 0012345678", f"OMSCHRIJVING: TERMIJN MAART OF STORT OP {SUPPLIER_IBAN}",
            f"IBAN: {ENERGY_IBAN}",
        ),
        "48,00",
        ("ENERGIEBEDRIJF VOORBEELD NV", ENERGY_IBAN),
    ),
}
#: The entries whose name or IBAN the 65-character lines cut.
CUT_BY_THE_LINES = ["abn-transfer", "sepa-tags-direct-debit", "sepa-tags-ideal"]


def _mt940(*names: str) -> str:
    body = "".join(
        f":61:2605120512D{MT940_ENTRIES[name][1]}NTRFNONREF//REF{n:03d}\r\n"
        ":86:" + "\r\n".join(_lines_of_65(MT940_ENTRIES[name][0])) + "\r\n"
        for n, name in enumerate(names, start=1)
    )
    return (
        ":20:STARTUMS\r\n:25:NL91ABNA0417164300\r\n:28C:00001/001\r\n:60F:C260501EUR1000,00\r\n"
        f"{body}:62F:C260512EUR827,00\r\n-"
    )


# ABN AMRO's card-terminal text, in columns of 33 as its other free-format text.
CARD_TEXT = _slots("BEA, Betaalpas", "CCV*ALBERT HEIJN 1302,PAS170", "NR:1A2B3C, 12.05.26/14:03", "UTRECHT")
BAKERY_TEXT = _slots("BEA, Betaalpas", "CCV*BAKKERIJ VOORBEELD,PAS170", "NR:4D5E6F, 16.05.26/08:12", "UTRECHT")
BOOKSHOP_TEXT = _slots("BEA, Apple Pay", "BOEKHANDEL VOORBEELD,PAS170", "NR:7A8B9C, 17.05.26/15:40", "AMERSFOORT")

#: One CAMT.053 entry per shape (the entry's XML, and the name, IBAN and description the bank means).
CAMT_ENTRIES = {
    # A card payment: no related parties, no remittance; the merchant is in the additional text.
    "card": (
        '<Ntry><Amt Ccy="EUR">4.50</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts>'
        "<BookgDt><Dt>2026-05-12</Dt></BookgDt><ValDt><Dt>2026-05-12</Dt></ValDt>"
        "<AcctSvcrRef>0123456789012345</AcctSvcrRef>"
        "<BkTxCd><Domn><Cd>PMNT</Cd><Fmly><Cd>CCRD</Cd><SubFmlyCd>POSD</SubFmlyCd></Fmly></Domn></BkTxCd>"
        '<NtryDtls><TxDtls><AmtDtls><TxAmt><Amt Ccy="EUR">4.50</Amt></TxAmt></AmtDtls>'
        f"<AddtlTxInf>{CARD_TEXT}</AddtlTxInf></TxDtls></NtryDtls>"
        f"<AddtlNtryInf>{CARD_TEXT}</AddtlNtryInf></Ntry>",
        ("ALBERT HEIJN 1302", None, CARD_TEXT),
    ),
    # A remittance longer than one `Ustrd` holds, written over two.
    "two-remittance-lines": (
        '<Ntry><Amt Ccy="EUR">89.95</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts>'
        "<BookgDt><Dt>2026-05-13</Dt></BookgDt><NtryDtls><TxDtls>"
        f"<RltdPties><Cdtr><Nm>Energiebedrijf Voorbeeld NV</Nm></Cdtr><CdtrAcct><Id><IBAN>{ENERGY_IBAN}</IBAN>"
        "</Id></CdtrAcct></RltdPties><RmtInf><Ustrd>Termijn mei 2026 klantnummer 1234567</Ustrd>"
        "<Ustrd>contract 98765 leveringsadres Voorbeeldstraat 1</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>",
        (
            "Energiebedrijf Voorbeeld NV",
            ENERGY_IBAN,
            "Termijn mei 2026 klantnummer 1234567 | contract 98765 leveringsadres Voorbeeldstraat 1",
        ),
    ),
    # A batch of two invoices to one printer, the party named on the second payment only.
    "batch-one-party": (
        '<Ntry><Amt Ccy="EUR">120.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts>'
        "<BookgDt><Dt>2026-05-14</Dt></BookgDt><NtryDtls><Btch><NbOfTxs>2</NbOfTxs></Btch>"
        '<TxDtls><AmtDtls><TxAmt><Amt Ccy="EUR">70.00</Amt></TxAmt></AmtDtls>'
        "<RmtInf><Ustrd>Factuur 2026-0041</Ustrd></RmtInf></TxDtls>"
        '<TxDtls><AmtDtls><TxAmt><Amt Ccy="EUR">50.00</Amt></TxAmt></AmtDtls>'
        f"<RltdPties><Cdtr><Nm>Drukkerij Voorbeeld BV</Nm></Cdtr><CdtrAcct><Id><IBAN>{PRINTER_IBAN}</IBAN>"
        "</Id></CdtrAcct></RltdPties><RmtInf><Ustrd>Factuur 2026-0042</Ustrd></RmtInf></TxDtls>"
        "</NtryDtls></Ntry>",
        ("Drukkerij Voorbeeld BV", PRINTER_IBAN, "Factuur 2026-0041 | Factuur 2026-0042"),
    ),
    # A batch of two contributions from two members: no one of them is the party of the sum.
    "batch-two-parties": (
        '<Ntry><Amt Ccy="EUR">50.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Sts>BOOK</Sts>'
        "<BookgDt><Dt>2026-05-15</Dt></BookgDt><NtryDtls><Btch><NbOfTxs>2</NbOfTxs></Btch>"
        '<TxDtls><AmtDtls><TxAmt><Amt Ccy="EUR">25.00</Amt></TxAmt></AmtDtls>'
        f"<RltdPties><Dbtr><Nm>P. de Vries</Nm></Dbtr><DbtrAcct><Id><IBAN>{SUPPLIER_IBAN}</IBAN></Id></DbtrAcct>"
        "</RltdPties><RmtInf><Ustrd>Contributie 2026 lid 101</Ustrd></RmtInf></TxDtls>"
        '<TxDtls><AmtDtls><TxAmt><Amt Ccy="EUR">25.00</Amt></TxAmt></AmtDtls>'
        f"<RltdPties><Dbtr><Nm>K. Bakker</Nm></Dbtr><DbtrAcct><Id><IBAN>{ENERGY_IBAN}</IBAN></Id></DbtrAcct>"
        "</RltdPties><RmtInf><Ustrd>Contributie 2026 lid 102</Ustrd></RmtInf></TxDtls>"
        "</NtryDtls></Ntry>",
        (None, None, "Contributie 2026 lid 101 | Contributie 2026 lid 102"),
    ),
    # A card payment whose text stands on the entry alone, with no payment details under it.
    "card-text-on-the-entry-only": (
        '<Ntry><Amt Ccy="EUR">3.20</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts>'
        "<BookgDt><Dt>2026-05-16</Dt></BookgDt><ValDt><Dt>2026-05-16</Dt></ValDt>"
        f"<AddtlNtryInf>{BAKERY_TEXT}</AddtlNtryInf></Ntry>",
        ("BAKKERIJ VOORBEELD", None, BAKERY_TEXT),
    ),
    # A card payment whose text stands on its payment alone.
    "card-text-on-the-payment-only": (
        '<Ntry><Amt Ccy="EUR">12.75</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts>'
        "<BookgDt><Dt>2026-05-17</Dt></BookgDt><ValDt><Dt>2026-05-17</Dt></ValDt>"
        '<NtryDtls><TxDtls><AmtDtls><TxAmt><Amt Ccy="EUR">12.75</Amt></TxAmt></AmtDtls>'
        f"<AddtlTxInf>{BOOKSHOP_TEXT}</AddtlTxInf></TxDtls></NtryDtls></Ntry>",
        ("BOEKHANDEL VOORBEELD", None, BOOKSHOP_TEXT),
    ),
}


def _camt(*names: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>'
        "<Acct><Id><IBAN>NL91ABNA0417164300</IBAN></Id><Ccy>EUR</Ccy></Acct>"
        + "".join(CAMT_ENTRIES[name][0] for name in names)
        + "</Stmt></BkToCstmrStmt></Document>\n"
    )


async def _seed(db: AsyncSession) -> None:
    db.add(Account(id=ACCOUNT, name="Import Target", iban="NL91ABNA0417164300", balance=0.0, currency="EUR", is_manual=True))
    await db.commit()


# ── MT940: the details read as one text ─────────────────────────────────────────────────────


@pytest.mark.parametrize("name", CUT_BY_THE_LINES)
def test_a_counterparty_cut_by_the_65_character_lines_is_read_whole(name: str) -> None:
    details, _amount, (party, iban) = MT940_ENTRIES[name]
    lines = _lines_of_65(details)
    # The fixture cuts what it is about: the name or the IBAN stands whole on no one line.
    assert not all(any(value in line for line in lines) for value in (party, iban))

    parsed, errors = sf.parse_mt940(_mt940(name))
    assert errors == []
    assert [(row.counterparty_name, row.counterparty_iban) for row in parsed.transactions] == [(party, iban)]


@pytest.mark.parametrize("name", ["abn-direct-debit", "abn-direct-debit-no-account"])
def test_the_creditors_id_of_a_direct_debit_is_never_the_counterpartys_iban(name: str) -> None:
    parsed, errors = sf.parse_mt940(_mt940(name))
    assert errors == []
    assert [(row.counterparty_name, row.counterparty_iban) for row in parsed.transactions] == [MT940_ENTRIES[name][2]]


@pytest.mark.parametrize(
    ("name", "after_the_name"),
    [("abn-acceptgiro", "\nBETALINGSKENM.:"), ("abn-acceptgiro-label-in-line", " " * 9 + "BETALINGSKENM:")],
    ids=["opening-the-next-line", "behind-it-on-its-line"],
)
def test_a_label_of_abn_amros_own_ends_the_name_before_it(name: str, after_the_name: str) -> None:
    details, _amount, expected = MT940_ENTRIES[name]
    # The fixture puts the label where the case says: opening the line after the name, or behind it.
    assert f"NAAM: GEMEENTE VOORBEELD{after_the_name}" in "\n".join(line.strip() for line in _lines_of_65(details))

    parsed, errors = sf.parse_mt940(_mt940(name))
    assert errors == []
    assert [(row.counterparty_name, row.counterparty_iban) for row in parsed.transactions] == [expected]


def test_the_account_behind_the_iban_label_goes_before_one_the_text_names() -> None:
    details, _amount, expected = MT940_ENTRIES["abn-direct-debit-account-in-text"]
    # The text names a second account whose check digits hold, ahead of the label.
    assert details.index(SUPPLIER_IBAN) < details.index(f"IBAN: {ENERGY_IBAN}")

    parsed, errors = sf.parse_mt940(_mt940("abn-direct-debit-account-in-text"))
    assert errors == []
    assert [(row.counterparty_name, row.counterparty_iban) for row in parsed.transactions] == [expected]


def test_the_stored_details_are_the_banks_own_text() -> None:
    """The lines are joined to READ the party; the description keeps what the bank wrote."""
    parsed, _ = sf.parse_mt940(_mt940("sepa-tags-ideal"))
    assert [row.description_raw for row in parsed.transactions] == ["\n".join(_lines_of_65(MT940_ENTRIES["sepa-tags-ideal"][0]))]


# ── CAMT.053: every payment and every text of the entry ─────────────────────────────────────


@pytest.mark.parametrize("name", list(CAMT_ENTRIES))
def test_a_camt_entry_is_read_from_all_of_its_details(name: str) -> None:
    parsed, errors = sf.parse_camt053(_camt(name))
    assert errors == []
    assert [
        (row.counterparty_name, row.counterparty_iban, row.description_raw) for row in parsed.transactions
    ] == [CAMT_ENTRIES[name][1]]


@pytest.mark.parametrize("name", ["batch-one-party", "batch-two-parties"])
def test_a_batch_is_one_row_of_the_entrys_amount_marked_as_a_batch(name: str) -> None:
    parsed, _ = sf.parse_camt053(_camt(name))
    (row,) = parsed.transactions
    assert row.amount == {"batch-one-party": -120.0, "batch-two-parties": 50.0}[name]
    assert row.evidence.warnings == ["batch_entry"]


def test_an_entry_of_one_payment_is_no_batch() -> None:
    parsed, _ = sf.parse_camt053(_camt("card", "two-remittance-lines"))
    assert [row.evidence.warnings for row in parsed.transactions] == [[], []]


async def test_the_review_marks_a_batch(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)
    review = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("statement.xml", _camt("card", "batch-two-parties").encode(), "text/xml")},
        data={"target_account_id": ACCOUNT},
    )
    assert review.status_code == 200, review.text
    assert [row["warnings"] for row in review.json()["rows"]] == [[], ["batch_entry"]]


# ── The key of then ─────────────────────────────────────────────────────────────────────────

#: The re-import key of each entry on ACCOUNT, written down on the code before #1963.
KEYS_OF_THEN = {
    "abn-transfer": "fded83fa2ae782d1086a3aab1ac9484dc46d3908efa2da89ded1befcb5c4a1bf",
    "abn-direct-debit": "087d87e1c2f148d75bb5a44872a2c2c12dbbafa6b53fa960550c0c46b9eb834a",
    "abn-direct-debit-no-account": "1d160df0e1b1767bf0c1686d13825f5dde5ccc5afc4af70d6c9c42a27aae147a",
    "sepa-tags-direct-debit": "5926cea03546a7f888132d9ff96b741c177464171ca03380ba8fa4cbd1fcee25",
    "sepa-tags-ideal": "08a53a49c56c7b38f1643cbd3c40cbd38aaa8e03d9bdb771841760e0a09d327d",
    "abn-acceptgiro": "ee830e6498f931fc87635d5e5e7acf1b4fc7f237abc565ee1cfa1cbd592be881",
    "abn-acceptgiro-label-in-line": "77891913ea4c6a8b671eb8220b734a0d62e590c30ae380d9b86b738ad8b1fae5",
    "abn-direct-debit-account-in-text": "be65d77247ea8ef8e511fb8a567fed00a84557a25dafd223c5390b47ead28167",
    "card": "cadfb9d0e29e4d7da940ede255f735d9ba647b6d4041735af7669ab01b1ffa42",
    "two-remittance-lines": "c2685c9dcaab56056bb53df9f30f1f781cb07fe3d7061c5211df08e9f555be9b",
    "batch-one-party": "3765b1567559a116d8105e6eb724c87f069c40e2b1d69acf1928d829a73c4a44",
    "batch-two-parties": "83bfee44fb35b41540e44c0d396f4ff7a9473bb35abb4041e1864d2a1a2a9c5d",
    "card-text-on-the-entry-only": "34909eb8d2b91d7d5dc1a724ac3986eea70ae0745f20667fd1e48b2d4b864908",
    "card-text-on-the-payment-only": "97acb110b2d883edcb678c7206e9ffc5aed97d4f9274165768ebf91a93a7b99f",
}


def test_every_entry_keeps_the_key_it_was_imported_under() -> None:
    mt940, _ = sf.parse_mt940(_mt940(*MT940_ENTRIES))
    camt, _ = sf.parse_camt053(_camt(*CAMT_ENTRIES))
    rows = sf.statement_rows_to_transactions(mt940.transactions, ACCOUNT) + sf.statement_rows_to_transactions(
        camt.transactions, ACCOUNT
    )
    assert dict(zip(KEYS_OF_THEN, (row.source_line_hash for row in rows), strict=True)) == KEYS_OF_THEN


# ── The money half: the copy the bank link brought is the same booking ──────────────────────

#: (the file, its name, what the bank link delivered for the same payment: day, amount, name, IBAN).
SYNCED_COPIES = {
    "abn-direct-debit": (
        lambda: _mt940("abn-direct-debit"), "statement.sta",
        (date(2026, 5, 12), -45.0, "Energiebedrijf Voorbeeld", ENERGY_IBAN),
    ),
    "sepa-tags-direct-debit": (
        lambda: _mt940("sepa-tags-direct-debit"), "statement.sta",
        (date(2026, 5, 12), -47.0, "Energiebedrijf Voorbeeld", ENERGY_IBAN),
    ),
    "card": (
        lambda: _camt("card"), "statement.xml",
        (date(2026, 5, 12), -4.5, "ALBERT HEIJN 1302", None),
    ),
}


@pytest.mark.parametrize("route", ["dialog", "one-step"])
@pytest.mark.parametrize("name", list(SYNCED_COPIES))
async def test_the_copy_the_bank_link_brought_is_known_as_the_same_booking(
    client: AsyncClient, db_session: AsyncSession, name: str, route: str
) -> None:
    make_file, file_name, (day, amount, party, iban) = SYNCED_COPIES[name]
    await _seed(db_session)
    db_session.add(
        Transaction(
            id="eb_synced", account_id=ACCOUNT, booking_date=day, amount=amount, currency="EUR",
            counterparty_name=party, counterparty_iban=iban,
        )
    )
    await db_session.commit()
    payload = make_file().encode()

    if route == "dialog":
        review = await client.post(
            "/api/v1/transactions/import/bank/preflight",
            files={"file": (file_name, payload, "text/plain")},
            data={"target_account_id": ACCOUNT},
        )
        assert review.status_code == 200, review.text
        rows = review.json()["rows"]
        assert [row["potential_duplicate"] for row in rows] == [True]
        done = await client.post(
            "/api/v1/transactions/import/bank/commit",
            files={"file": (file_name, payload, "text/plain")},
            data={"target_account_id": ACCOUNT, "selected_tokens_json": json.dumps([rows[0]["import_token"]])},
        )
    else:
        done = await client.post(
            "/api/v1/transactions/import", files={"file": (file_name, payload, "text/plain")}, data={"account_id": ACCOUNT}
        )
    assert done.status_code == 200, done.text
    assert done.json()["marked_duplicate"] == 1
    visible = select(Transaction.id).where(Transaction.duplicate_of_id.is_(None))
    assert (await db_session.execute(visible)).scalars().all() == ["eb_synced"]
