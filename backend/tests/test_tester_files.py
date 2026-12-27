"""The tester's label screen (#1563) and the anonymised export beside it (#1562).

A seeded ledger holds what a real one does: a Tikkie from a person with an IBAN, an amount and a
date written into the text; the same person's IBAN on a second row, whose counterparty is the bare
surname; a supermarket; a web shop with a legal form and a remittance line shaped like a formula;
and a row the reader filed by hand, which the sample must never hold.
"""
from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.reader_preference import ReaderPreference
from app.models.transaction import Transaction
from app.services.categorization import apply_categorization
from app.services.merchant_lookup import bulk_upsert_aliases, learn_merchant_alias
from app.services.pseudonymise import person_names, pseudonymise
from app.services.spreadsheet_text import as_text, from_text_cell
from app.services.tester_anonymise import amount_range, month_weekday, write_csv

BASE = "/api/v1/tester"
OWN_IBAN = "NL91ABNA0417164300"
FRIEND_IBAN = "NL20INGB0001234567"
MINUS = "\u2212"


async def _ledger(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_own", iban=OWN_IBAN, name="Checking", balance=100.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add_all([
        Transaction(
            id="tikkie", account_id="acc_own", booking_date=date(2026, 9, 5), amount=-12.5, currency="EUR",
            counterparty_name="J. Jansen", counterparty_iban=FRIEND_IBAN,
            description=f"Tikkie dinner 12,50 on 05-09-2026 to {FRIEND_IBAN}",
            category_id="cat_dining", categorization_source="ml",
        ),
        Transaction(
            id="again", account_id="acc_own", booking_date=date(2026, 8, 14), amount=30.0, currency="EUR",
            counterparty_name="JANSEN", counterparty_iban=FRIEND_IBAN, description="paid back",
        ),
        Transaction(
            id="shop", account_id="acc_own", booking_date=date(2026, 9, 8), amount=-37.4, currency="EUR",
            counterparty_name="Albert Heijn 1234", description="weekly shop",
            category_id="cat_groceries", categorization_source="rule",
        ),
        Transaction(
            id="webshop", account_id="acc_own", booking_date=date(2026, 9, 1), amount=-5.0, currency="EUR",
            counterparty_name="Webshop B.V.", description='=HYPERLINK("http://example.invalid")',
            category_id="cat_shopping", categorization_source="dictionary",
        ),
        Transaction(
            id="hand", account_id="acc_own", booking_date=date(2026, 9, 9), amount=-80.0, currency="EUR",
            counterparty_name="Kado Winkel", description="present", category_id="cat_shopping",
            categorization_source="manual", is_manual_override=True,
        ),
    ])
    await db.commit()


def _table(text: str) -> list[dict[str, str]]:
    """The rows under the header; the summary lines above it start with '#'."""
    lines = [row for row in csv.reader(io.StringIO(text.lstrip("\ufeff"))) if row and not row[0].startswith("#")]
    header, *body = lines
    return [dict(zip(header, row, strict=True)) for row in body]


async def _name(db: AsyncSession, category_id: str) -> str:
    return (await db.execute(select(Category.name).where(Category.id == category_id))).scalar_one()


def _no_personal_figures(text: str) -> None:
    """No full IBAN, no exact amount and no day of the month anywhere in a file."""
    compact = re.sub(r"\s+", "", text)
    assert OWN_IBAN not in compact and FRIEND_IBAN not in compact
    for exact in ("12,50", "12.50", "37,40", "37.40", "-12.5", "-37.4"):
        assert exact not in text
    assert not re.search(r"\d{4}-\d{2}-\d{2}|\d{2}-\d{2}-\d{4}", text)
    assert "jansen" not in text.lower()


@pytest.mark.asyncio
async def test_the_sample_carries_no_category_and_skips_rows_filed_by_hand(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)

    resp = await client.get(f"{BASE}/sample")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert sorted(row["id"] for row in body["rows"]) == ["again", "shop", "tikkie", "webshop"]
    for row in body["rows"]:
        assert set(row) == {"id", "date", "merchant", "description", "amount", "currency", "direction", "choice"}
        assert row["choice"] is None
    # Nothing in the answer says what Balance chose: no category id or name, no source.
    raw = json.dumps(body, ensure_ascii=False)
    for category_id in ("cat_dining", "cat_groceries", "cat_shopping"):
        assert category_id not in raw
        assert await _name(db_session, category_id) not in raw
    for word in ("categor", "source", "confidence", '"ml"', '"rule"', "dictionary"):
        assert word not in raw
    shop = next(row for row in body["rows"] if row["id"] == "shop")
    assert shop["merchant"] == "Albert Heijn 1234"
    assert shop["description"] == "weekly shop"
    assert shop["date"] == "2026-09-08"
    assert shop["direction"] == "out"
    assert shop["amount"] == pytest.approx(-37.4)
    assert next(row for row in body["rows"] if row["id"] == "again")["direction"] == "in"
    assert body["answered"] == 0


@pytest.mark.asyncio
async def test_a_choice_is_kept_and_i_dont_know_is_a_choice(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(db_session)
    order = [row["id"] for row in (await client.get(f"{BASE}/sample")).json()["rows"]]

    assert (await client.put(f"{BASE}/choices/shop", json={"choice": "cat_groceries"})).status_code == 200
    saved = await client.put(f"{BASE}/choices/again", json={"choice": "dont_know"})
    assert saved.json()["answered"] == 2

    # Kept on the server: the next read is the same rows in the same order, with both choices.
    stored = await db_session.get(ReaderPreference, "tester.labels", populate_existing=True)
    assert stored is not None
    assert json.loads(stored.value)["choices"] == {"shop": "cat_groceries", "again": "dont_know"}
    again = (await client.get(f"{BASE}/sample")).json()
    assert [row["id"] for row in again["rows"]] == order
    assert {row["id"]: row["choice"] for row in again["rows"]} == {
        "shop": "cat_groceries", "again": "dont_know", "tikkie": None, "webshop": None,
    }

    # A choice is cleared with null; an unknown category and a row outside the sample are refused.
    cleared = await client.put(f"{BASE}/choices/again", json={"choice": None})
    assert cleared.json()["answered"] == 1
    assert (await client.put(f"{BASE}/choices/shop", json={"choice": "cat_nope"})).status_code == 422
    assert (await client.put(f"{BASE}/choices/hand", json={"choice": "cat_groceries"})).status_code == 404

    # A new sample starts over, and says so.
    fresh = (await client.post(f"{BASE}/sample")).json()
    assert fresh["answered"] == 0
    assert all(row["choice"] is None for row in fresh["rows"])


@pytest.mark.asyncio
async def test_the_labels_file_carries_both_choices_anonymised(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    await client.get(f"{BASE}/sample")
    await client.put(f"{BASE}/choices/tikkie", json={"choice": "cat_groceries"})
    await client.put(f"{BASE}/choices/shop", json={"choice": "dont_know"})

    resp = await client.get(f"{BASE}/labels.csv")

    assert resp.status_code == 200
    assert resp.headers["content-disposition"].startswith('attachment; filename="balance-tester-labels-')
    text = resp.text
    assert "Please read the whole file before you send it" in text
    rows = _table(text)
    assert len(rows) == 4
    tikkie = next(row for row in rows if row["description"].startswith("Tikkie"))
    assert tikkie["tester_choice"] == "cat_groceries"
    assert tikkie["tester_category"] == await _name(db_session, "cat_groceries")
    assert tikkie["balance_category_id"] == "cat_dining"
    assert tikkie["balance_category"] == await _name(db_session, "cat_dining")
    assert tikkie["balance_source"] == "ml"
    assert tikkie["counterparty"] == "PERSON"
    shop = next(row for row in rows if row["counterparty"] == "Albert Heijn 1234")
    assert shop["tester_choice"] == "dont_know"
    assert shop["tester_category"] == "I don't know"
    assert (shop["balance_category_id"], shop["balance_source"]) == ("cat_groceries", "rule")
    assert shop["amount_range"] == f"{MINUS}25 to {MINUS}50"
    _no_personal_figures(text)

    # One anonymisation for both files: the same row reads the same in the export.
    export = _table((await client.get(f"{BASE}/export.csv")).text)
    assert tikkie["description"] in {row["description"] for row in export}


@pytest.mark.asyncio
async def test_the_labels_file_carries_the_engines_answer_its_stage_why_it_waits_and_the_bank_code(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1914: the file is the second ledger's measurement of the cut (#1319). Per row the engine's own
    answer from the row's latest decision, also where the cut held it, the stage that gave it, why it
    waits, whether the reader taught it, and the bank's code; what the gate needs to measure each cut."""
    db_session.add(
        Account(
            id="acc_own", iban=OWN_IBAN, name="Checking", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await bulk_upsert_aliases(db_session, [("Harlo Brood", "cat_groceries", "harlo brood", "name")], source="curated")
    await learn_merchant_alias(db_session, "Yarrow Fenk", None, "cat_dining")

    def row(id_: str, name: str, code: str | None) -> Transaction:
        return Transaction(
            id=id_, account_id="acc_own", booking_date=date(2026, 9, 3), amount=-8.0, currency="EUR",
            counterparty_name=name, description="Betaling",
            raw_payload={"bank_transaction_code": {"description": code}} if code else None,
        )

    rows = [
        row("held", "Harlo Brood", "SEPA IDEAL TRANSFERS"),  # measured under the line: a question
        row("filed", "Harlo Brood", "POS NATIONAL"),
        row("taught", "Yarrow Fenk", "SEPA IDEAL TRANSFERS"),  # the reader's own alias: never held
        row("unknown", "Zorblat Quim", None),  # nothing answers: the fallback's question
    ]
    db_session.add_all(rows)
    await db_session.flush()
    await apply_categorization(db_session, rows)
    await db_session.commit()
    await client.get(f"{BASE}/sample")
    await client.put(f"{BASE}/choices/held", json={"choice": "cat_groceries"})

    by_text = _table((await client.get(f"{BASE}/labels.csv")).text)
    got = {
        (r["counterparty"], r["bank_code"]): (
            r["engine_category_id"], r["engine_stage"], r["held_reason"], r["reader_taught"],
            r["balance_category_id"], r["balance_source"],
        )
        for r in by_text
    }
    assert got == {
        ("Harlo Brood", "SEPA IDEAL TRANSFERS"): ("cat_groceries", "dictionary", "outside_cut", "", "cat_uncategorized", ""),
        ("Harlo Brood", "POS NATIONAL"): ("cat_groceries", "dictionary", "", "", "cat_groceries", "dictionary"),
        ("Yarrow Fenk", "SEPA IDEAL TRANSFERS"): ("cat_dining", "dictionary", "", "yes", "cat_dining", "dictionary"),
        ("Zorblat Quim", ""): ("cat_uncategorized", "fallback", "", "", "cat_uncategorized", "fallback"),
    }
    held = next(r for r in by_text if r["held_reason"])
    assert held["engine_category"] == await _name(db_session, "cat_groceries")
    assert held["tester_choice"] == "cat_groceries"


@pytest.mark.asyncio
async def test_the_export_is_anonymised_and_keeps_the_shop_and_the_category(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)

    resp = await client.get(f"{BASE}/export.csv")

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    text = resp.text
    assert "Nothing in Balance was changed" in text
    _no_personal_figures(text)
    rows = _table(text)
    assert len(rows) == 5
    for row in rows:
        assert re.fullmatch(r"\d{4}-\d{2} · (Mon|Tue|Wed|Thu|Fri|Sat|Sun)", row["month_and_weekday"])
        assert row["account"] == "ACCOUNT-01"  # the owner's own account, coded first

    tikkie = next(row for row in rows if row["description"].startswith("Tikkie"))
    again = next(row for row in rows if row["description"] == "paid back")
    # The same number is the same code, in the field and where the bank wrote it into the text.
    assert tikkie["counterparty_account"] == again["counterparty_account"] == "ACCOUNT-02"
    assert tikkie["description"] == "Tikkie dinner AMOUNT on DATE to ACCOUNT-02"
    assert tikkie["counterparty"] == "PERSON"
    assert tikkie["month_and_weekday"] == "2026-09 · Sat"
    assert tikkie["amount_range"] == f"{MINUS}10 to {MINUS}25"
    # The bare surname is a person too: pseudonymise recognised it in another row.
    assert again["counterparty"] == "PERSON"
    assert again["amount_range"] == "25 to 50"

    # The shop, the rest of the description and the category stay as they were.
    shop = next(row for row in rows if row["description"] == "weekly shop")
    assert shop["counterparty"] == "Albert Heijn 1234"
    assert shop["category"] == await _name(db_session, "cat_groceries")
    webshop = next(row for row in rows if row["counterparty"] == "Webshop B.V.")
    assert webshop["category"] == await _name(db_session, "cat_shopping")
    # A cell a spreadsheet would run as a formula is written so it cannot.
    assert webshop["description"] == "'" + '=HYPERLINK("http://example.invalid")'


@pytest.mark.asyncio
async def test_the_export_writes_nothing(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(db_session)

    assert (await client.get(f"{BASE}/export.csv")).status_code == 200

    count = (await db_session.execute(select(func.count()).select_from(ReaderPreference))).scalar_one()
    assert count == 0
    stored = (
        await db_session.execute(
            select(Transaction.counterparty_name, Transaction.description, Transaction.amount).where(
                Transaction.id == "tikkie"
            )
        )
    ).one()
    assert stored.counterparty_name == "J. Jansen"
    assert FRIEND_IBAN in stored.description
    assert stored.amount == pytest.approx(-12.5)


def test_a_range_keeps_the_sign_and_never_the_amount() -> None:
    assert amount_range(0.0) == "0 to 10"
    assert amount_range(-3.2) == f"0 to {MINUS}10"
    assert amount_range(10.0) == "10 to 25"
    assert amount_range(-37.4) == f"{MINUS}25 to {MINUS}50"
    assert amount_range(7500.0) == "5000 or more"
    assert amount_range(-7500.0) == f"{MINUS}5000 or more"
    assert month_weekday(date(2026, 9, 5)) == "2026-09 · Sat"


def test_a_legal_form_where_initials_would_stand_is_a_company_not_a_person() -> None:
    # "B.V." looks like two initials, so "Webshop B.V." read as a surname and initials (#1562).
    assert pseudonymise("Webshop B.V.", "salt") == ("Webshop B.V.", 0)
    assert person_names("Coolblue B.V.") == []
    # The mirror form of a real person is still one.
    assert person_names("Klap M.") == ["Klap M."]
    assert pseudonymise("Klap M.", "salt")[1] == 1


def test_what_the_shared_patterns_left_on_a_real_ledger_is_replaced_too() -> None:
    """Measured on the owner's DEV ledger (25 September 2026, counts only): an amount glued to the
    word after it, a date written as eight digits, and a founder's name in a company's name while
    the same name pays as a person elsewhere."""
    from app.services.tester_anonymise import Anonymiser

    anonymiser = Anonymiser(known_names=frozenset({"j. jansen"}))
    assert anonymiser.text("Parkeerautomaat 2,50e") == "Parkeerautomaat AMOUNTe"
    assert anonymiser.text("Datum: 20260915/Terminal/kassa") == "Datum: DATE/Terminal/kassa"
    # Eight digits that are no calendar date are a reference, and keep their digits.
    assert anonymiser.text("Kenmerk 12345678") == "Kenmerk 12345678"
    assert anonymiser.text("J.  Jansen B.V.") == "PERSON B.V."
    assert anonymiser.counts["people"] == 1


def test_what_the_review_found_the_text_patterns_missed() -> None:
    """A review of the file before it reached a tester (25 September 2026): an ungrouped amount, an
    account number in lower case, with a double space or split by the bar the sync joins remittance
    lines with, a spaced IBAN that ends on a whole group before the next word, a timestamp, a day
    and a month written together, and a surname that is also a month word."""
    from app.services.tester_anonymise import Anonymiser

    anonymiser = Anonymiser(known_surnames=frozenset({"may"}))
    friend = anonymiser.account(FRIEND_IBAN)
    belgian = anonymiser.account("BE68539007547034")
    assert anonymiser.text("Huur 1250,00") == "Huur AMOUNT"
    assert anonymiser.text("Huur 1250,00 EUR") == "Huur AMOUNT EUR"
    assert anonymiser.text("Bedrag 12345,67") == "Bedrag AMOUNT"
    assert anonymiser.text(f"naar {FRIEND_IBAN.lower()} huur") == f"naar {friend} huur"
    assert anonymiser.text("IBAN NL20  INGB 0001 2345 67") == f"IBAN {friend}"
    assert anonymiser.text("NL20 INGB | 0001 2345 67") == friend
    assert anonymiser.text("SEPA OVERBOEKING BE68 5390 0754 7034 REF 12") == f"SEPA OVERBOEKING {belgian} REF 12"
    assert anonymiser.text("BE68 5390 0754 7034 2026") == f"{belgian} 2026"
    assert anonymiser.text("REWE Berlin 2026-09-15T14:32:01 KFN 1") == "REWE Berlin DATE KFN 1"
    assert anonymiser.text("15SEP26 LONDON") == "DATE LONDON"
    assert anonymiser.text("Aankoop 15-SEP-2026 Londen") == "Aankoop DATE Londen"
    assert anonymiser.text("Refund 5 May 2026") == "Refund DATE"
    # A payment reference that is no valid account number keeps its digits.
    assert anonymiser.text("Kenmerk NL99 1234 5678 9012") == "Kenmerk NL99 1234 5678 9012"


def test_an_amount_grouped_by_a_space_or_an_apostrophe_is_one_amount() -> None:
    """#2144: the shared amount pattern grouped thousands only by a dot or a comma, so the file read
    "Betaling 1 AMOUNT huur", and after a currency sign "AMOUNT 234 567": the leading groups of the
    amount stood in the file. A reference written in groups of four is no amount and keeps its digits."""
    from app.services.tester_anonymise import Anonymiser

    anonymiser = Anonymiser()
    assert anonymiser.text("Betaling 1 234,56 kr huur") == "Betaling AMOUNT huur"
    assert anonymiser.text("Betaald 1 234 567,89 PLN") == "Betaald AMOUNT"
    assert anonymiser.text("Betaald € 1 234 567") == "Betaald AMOUNT"
    assert anonymiser.text("Huur 1'234.50 CHF") == "Huur AMOUNT"
    assert anonymiser.text("Huur CHF 1\N{RIGHT SINGLE QUOTATION MARK}234.50") == "Huur AMOUNT"
    assert anonymiser.text("Betaald 1\N{NARROW NO-BREAK SPACE}234,56 EUR") == "Betaald AMOUNT"
    assert anonymiser.text("Kiosk 1 200 kr") == "Kiosk AMOUNT"
    assert anonymiser.text("Betaald 12'500") == "Betaald AMOUNT"
    assert anonymiser.text("Huur 1 234 567,89", description=True) == "Huur AMOUNT"
    assert anonymiser.text("Betaling huur, 1 234,56 kr") == "Betaling huur, AMOUNT"
    assert anonymiser.counts["amounts"] == 10
    assert anonymiser.text("Kenmerk 1234 5678 9012 3456") == "Kenmerk 1234 5678 9012 3456"
    # Nor is a phone number split into an amount and a stub: it stays as the bank wrote it, as a reference does.
    assert anonymiser.text("Bel 0612 345 678") == "Bel 0612 345 678"


@pytest.mark.parametrize("description", [False, True], ids=["counterparty", "description"])
def test_an_amount_after_another_digit_run_keeps_no_group_of_its_own(description: bool) -> None:
    """#2171, item 10: where the phone-number guard steps aside on purpose (a digit run right before
    the amount), the amount pattern took only the last group and the leading ones stood in the file,
    which a tester sends off the machine. The reference before it keeps its digits, as the top of
    the file says; a reference or a phone number alone keeps its current output."""
    from app.services.tester_anonymise import Anonymiser

    def text(line: str) -> str:
        return Anonymiser().text(line, description=description)

    assert text("Factuur 2024001 1 234,56 EUR") == "Factuur 2024001 AMOUNT"
    assert text("Kosten 12,50, 1 234,56 EUR") == "Kosten AMOUNT, AMOUNT"
    assert text("Factuur 2024001 1 234 567 890 123 456 789,00 EUR") == "Factuur 2024001 AMOUNT"
    assert text("Factuur 2024001 1'234.56 CHF") == "Factuur 2024001 AMOUNT"
    shown = {False: ("Bel 0612 345 678", "Kenmerk 1234 5678 9012 3456"),
             True: ("Bel AMOUNT AMOUNT AMOUNT", "Kenmerk AMOUNT AMOUNT AMOUNT AMOUNT")}[description]
    assert (text("Bel 0612 345 678"), text("Kenmerk 1234 5678 9012 3456")) == shown


def test_a_titled_name_whose_initials_spell_a_legal_form_is_still_a_person() -> None:
    """What leaves the machine for the AI proposals (#1310) stays as careful as before: only B.V. or
    N.V. in the initials' place, with no title in front, reads as a company."""
    assert pseudonymise("Mw Klap S.A.", "salt")[1] == 1
    assert pseudonymise("Dhr. Jansen C.V.", "salt")[1] == 1
    assert pseudonymise("JANSEN S.L.", "salt")[1] == 1
    assert pseudonymise("Mw Jansen B.V.", "salt")[1] == 1
    assert pseudonymise("Coolblue B.V.", "salt") == ("Coolblue B.V.", 0)
    assert pseudonymise("Philips N.V.", "salt") == ("Philips N.V.", 0)


@pytest.mark.asyncio
async def test_rows_that_tie_on_month_weekday_and_text_do_not_keep_the_ledger_order(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Two visits to one shop on two Tuesdays of one month: newest first would give their days back."""
    db_session.add(
        Account(
            id="acc_own", iban=OWN_IBAN, name="Checking", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add_all([
        Transaction(
            id="first_tuesday", account_id="acc_own", booking_date=date(2026, 9, 1), amount=-5.0,
            currency="EUR", counterparty_name="Albert Heijn 1234", description="Betaalautomaat",
        ),
        Transaction(
            id="last_tuesday", account_id="acc_own", booking_date=date(2026, 9, 29), amount=-30.0,
            currency="EUR", counterparty_name="Albert Heijn 1234", description="Betaalautomaat",
        ),
    ])
    await db_session.commit()

    rows = _table((await client.get(f"{BASE}/export.csv")).text)

    # Sorted on the anonymised row, the 1 September visit ("0 to −10") comes before the later one.
    assert [row["amount_range"] for row in rows] == [f"0 to {MINUS}10", f"{MINUS}25 to {MINUS}50"]


@pytest.mark.asyncio
async def test_a_shop_named_after_a_known_surname_keeps_its_name(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        Account(
            id="acc_own", iban=OWN_IBAN, name="Checking", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add_all([
        Transaction(
            id="person", account_id="acc_own", booking_date=date(2026, 9, 5), amount=-12.5,
            currency="EUR", counterparty_name="J. Jansen", description="Tikkie",
        ),
        Transaction(
            id="bakery", account_id="acc_own", booking_date=date(2026, 9, 7), amount=-4.2,
            currency="EUR", counterparty_name="Bakkerij Jansen", description="brood",
        ),
    ])
    await db_session.commit()

    rows = _table((await client.get(f"{BASE}/export.csv")).text)

    assert {row["counterparty"] for row in rows} == {"PERSON", "Bakkerij Jansen"}


@pytest.mark.asyncio
async def test_the_word_before_a_particle_is_no_surname_the_export_replaces_elsewhere(
    db_session: AsyncSession,
) -> None:
    """"Huur van M. Bakker" codes "Huur" too, because "van" may stand between a surname and its
    initials (#1987). Only the name after it is a person's: "Huur oktober" keeps its word."""
    from app.services.tester_anonymise import Anonymiser

    lines = ["Tikkie van J. Jansen", "Huur van M. Bakker", "AAB RETAIL INZ TIKKIE", "Huur oktober",
             "Etentje van J Jansen", "Etentje bij Loetje", "Geld van A. Smit", "Geld opnemen"]
    db_session.add(
        Account(
            id="acc_own", iban=OWN_IBAN, name="Checking", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add_all([
        Transaction(
            id=f"row{i}", account_id="acc_own", booking_date=date(2026, 9, 5), amount=-1.0,
            currency="EUR", counterparty_name="", description=line,
        )
        for i, line in enumerate(lines)
    ])
    await db_session.commit()

    anonymiser = await Anonymiser.for_ledger(db_session)

    assert anonymiser.known_surnames == {"jansen", "bakker", "smit"}
    assert anonymiser.text("Huur van M. Bakker") == "PERSON van PERSON"
    for line in ("AAB RETAIL INZ TIKKIE", "Huur oktober", "Etentje bij Loetje", "Geld opnemen"):
        assert anonymiser.text(line) == line


@pytest.mark.parametrize(
    ("surname", "line"),
    [("müller", "Betaling Müller huur"), ("öztürk", "Betaling ÖZTÜRK huur"), ("jørgensen", "Huur Jørgensen")],
)
def test_a_known_surname_with_a_letter_outside_a_to_z_is_replaced_whole(surname: str, line: str) -> None:
    """The surnames are collected with the Unicode word split, so the text must be read with it too:
    "Müller" was read as "M" and "ller" and never matched the known "müller" (#2105)."""
    from app.services.tester_anonymise import Anonymiser

    anonymised = Anonymiser(known_surnames=frozenset({surname})).text(line)

    assert "PERSON" in anonymised and surname not in anonymised.lower(), anonymised


@pytest.mark.asyncio
async def test_a_surname_found_in_the_ledger_is_replaced_in_a_decomposed_line_too(
    db_session: AsyncSession,
) -> None:
    """The ledger's "J. Müller" makes "müller" a surname; a line that writes it decomposed (a "u" and a
    combining diaeresis) is read in its composed form and loses it as well (#2105)."""
    from app.services.tester_anonymise import Anonymiser

    db_session.add(
        Account(
            id="acc_own", iban=OWN_IBAN, name="Checking", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add(
        Transaction(
            id="person", account_id="acc_own", booking_date=date(2026, 9, 5), amount=-12.5,
            currency="EUR", counterparty_name="J. Müller", description="Tikkie",
        )
    )
    await db_session.commit()

    anonymiser = await Anonymiser.for_ledger(db_session)

    assert anonymiser.known_surnames == {"müller"}
    assert anonymiser.text("Betaling Müller huur") == "Betaling PERSON huur"
    assert anonymiser.text(unicodedata.normalize("NFD", "Betaling Müller huur")) == "Betaling PERSON huur"


@pytest.mark.asyncio
async def test_a_surname_with_a_dotted_capital_i_from_the_ledger_is_replaced_whole(
    db_session: AsyncSession,
) -> None:
    """"İnce" lowered whole is "i", a combining dot and "nce", and the split read the dot as a gap:
    the ledger gave "nce", which the whole word "İnce" read in a line never matched (#2105)."""
    from app.services.tester_anonymise import Anonymiser

    db_session.add(
        Account(
            id="acc_own", iban=OWN_IBAN, name="Checking", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add_all([
        Transaction(
            id=f"row{i}", account_id="acc_own", booking_date=date(2026, 9, 5), amount=-1.0,
            currency="EUR", counterparty_name=name, description="Tikkie",
        )
        for i, name in enumerate(["Mw A. İnce", "Hr. M. İlhan", "J. İpek"])
    ])
    await db_session.commit()

    anonymiser = await Anonymiser.for_ledger(db_session)

    assert anonymiser.text("Betaling İnce huur") == "Betaling PERSON huur"
    assert anonymiser.text("Terugbetaling İLHAN") == "Terugbetaling PERSON"
    assert anonymiser.text("Huur İpek oktober") == "Huur PERSON oktober"


@pytest.mark.asyncio
async def test_a_known_name_is_matched_casefolded_in_a_business_line(db_session: AsyncSession) -> None:
    """A business line keeps a name `pseudonymise` reads as a company's, so only the ledger's known
    full names take it out there (#2149). They were lower-cased: "İnce" lowers to "i", a combining
    dot and "nce", which no longer matched "İnce", and "Strauß" lowers to "strauß", not "strauss". Both
    sides are casefolded now, and the match is put back on the line's own letters ("ß" folds to two)."""
    from app.services.tester_anonymise import Anonymiser

    db_session.add(
        Account(
            id="acc_own", iban=OWN_IBAN, name="Checking", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add_all([
        Transaction(
            id=f"row{i}", account_id="acc_own", booking_date=date(2026, 9, 5), amount=-1.0,
            currency="EUR", counterparty_name=name, description="Tikkie",
        )
        for i, name in enumerate(["Mw A. İnce", "J. Strauß", "Ö. Yılmaz"])
    ])
    await db_session.commit()

    anonymiser = await Anonymiser.for_ledger(db_session)

    assert anonymiser.text("Mw A. İnce B.V.") == "PERSON B.V."
    assert anonymiser.text("J. STRAUSS B.V.") == "PERSON B.V."
    # The dotless "ı" casefolds to itself and "I" to "i": the case-blind match that found it stays.
    assert anonymiser.text("Ö. YILMAZ B.V.") == "PERSON B.V."
    # A letter that folds to two in front of the name, and inside it: the line keeps its own spelling.
    assert anonymiser.text("Großhandel J. STRAUSS B.V.") == "Großhandel PERSON B.V."
    assert anonymiser.text("Weiß J. Strauß B.V.") == "Weiß PERSON B.V."
    # The surname alone, in a line that is no business, the same way.
    assert anonymiser.text("Betaling STRAUSS huur") == "Betaling PERSON huur"


@pytest.mark.asyncio
async def test_a_sample_drawn_before_there_was_anything_to_sample_is_drawn_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Opened before the first sync, the page kept an empty sample for good."""
    assert (await client.get(f"{BASE}/sample")).json()["rows"] == []
    await _ledger(db_session)

    assert len((await client.get(f"{BASE}/sample")).json()["rows"]) == 4


@pytest.mark.asyncio
async def test_a_whole_amount_in_a_description_goes_as_the_proposals_take_it_out(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """"Huur mei 750" is an amount with no cents and no currency (#1971). The category proposals take
    every number left in a description line out before it leaves (#1723); the tester's files kept
    it. A number glued to its word ("2e termijn") is a word, the counterparty keeps its store
    number, and a reference longer than an amount keeps its digits, as the top of the file says."""
    from app.services.tester_anonymise import Anonymiser

    anonymiser = Anonymiser()
    assert anonymiser.text("Huur mei 750", description=True) == "Huur mei AMOUNT"
    assert anonymiser.text("2e termijn van 12, rest 1250", description=True) == "2e termijn van AMOUNT, rest AMOUNT"
    assert anonymiser.text("Kenmerk 12345678", description=True) == "Kenmerk 12345678"
    assert anonymiser.text("Albert Heijn 1234") == "Albert Heijn 1234"

    db_session.add(
        Account(
            id="acc_own", iban=OWN_IBAN, name="Checking", balance=100.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add(
        Transaction(
            id="rent", account_id="acc_own", booking_date=date(2026, 5, 1), amount=-750.0, currency="EUR",
            counterparty_name="Woonstichting 12", description="Huur mei 750", category_id="cat_housing",
        )
    )
    await db_session.commit()

    (row,) = _table((await client.get(f"{BASE}/export.csv")).text)
    assert (row["counterparty"], row["description"]) == ("Woonstichting 12", "Huur mei AMOUNT")


def test_a_tester_file_writes_a_cell_the_way_every_export_does() -> None:
    """#2115: the tester files kept a formula guard of their own that missed the apostrophes before a
    formula lead, so "'=cmd" was written unchanged and read back as "=cmd" by the import's rule."""
    values = ["'=cmd", "=cmd", "''-2", "'quoted already", "plain", "-"]
    text = write_csv([], ("value",), [{"value": value} for value in values])

    written = [row[0] for row in csv.reader(io.StringIO(text))][1:]

    assert written == [as_text(value) for value in values]
    assert written[0] == "''=cmd"
    assert [from_text_cell(cell) for cell in written] == values
