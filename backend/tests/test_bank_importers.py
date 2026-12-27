from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services import receipt_ocr
from app.services.bank_importers import (
    UNKNOWN_DIRECTION_MESSAGE,
    AbnAmroTextParser,
    AmbiguousAmount,
    BankImporterFactory,
    BankStatementTransaction,
    GenericCsvParser,
    IcsCardTextParser,
    IngCsvParser,
    StatementTotals,
    generic_csv_columns,
    parse_statement_amount_exact,
)
from tests.test_transactions_import import _post_csv, _seed_account, _seed_account_with_iban

_ING_CSV = (
    '"Datum","Naam / Omschrijving","Rekening","Tegenrekening","Code","Af Bij","Bedrag (EUR)","Mutatiesoort","Mededelingen"\n'
    '"20230328","Shop 4721 Centraal L2 NLD","NL20INGB0001234567","","BA","Af","109,90","Betaalautomaat","Pasvolgnr: 900 Apple Pay"\n'
    '"20230301","WERKGEVER BV","NL20INGB0001234567","NL00BANK0123456789","OV","Bij","2.500,00","Overschrijving","Omschrijving: Salaris maart"\n'
)


def test_ing_csv_parser_matches_and_signs() -> None:
    assert IngCsvParser.matches(_ING_CSV) is True
    assert AbnAmroTextParser.matches(_ING_CSV) is False  # the ABN PDF parser must not claim it

    parsed = BankImporterFactory().parse_text(_ING_CSV)
    assert parsed.bank_key == "ing_csv"
    assert parsed.account_iban == "NL20INGB0001234567"  # own account from the `Rekening` column
    assert len(parsed.transactions) == 2

    debit, credit = parsed.transactions
    # "Af" -> negative, "Bij" -> positive; the amount column is an unsigned magnitude.
    assert debit.amount == Decimal("-109.90")
    assert credit.amount == pytest.approx(2500.00)
    assert debit.booking_date == date(2023, 3, 28)
    assert debit.counterparty_name == "Shop 4721 Centraal L2 NLD"
    assert credit.counterparty_name == "WERKGEVER BV"
    assert credit.counterparty_iban == "NL00BANK0123456789"
    assert "Salaris" in credit.description_raw


def test_ing_csv_with_abn_amro_counterparty_is_not_misrouted() -> None:
    # A large ING CSV often mentions "ABN AMRO" in a counterparty/description. The greedy ABN
    # parser used to claim it (then fail with "No ABN AMRO rows"); it must route to ING instead.
    ing_csv = (
        '"Datum","Naam / Omschrijving","Rekening","Tegenrekening","Code","Af Bij","Bedrag (EUR)","Mutatiesoort","Mededelingen"\n'
        '"20230328","ABN AMRO Bank N.V.","NL20INGB0001234567","NL00ABNA0123456789","IC","Af","12,50","Incasso","Naam: ABN AMRO Bank NV"\n'
        '"20230301","WERKGEVER BV","NL20INGB0001234567","NL00BANK0123456789","OV","Bij","2.500,00","Overschrijving","Salaris"\n'
    )
    assert IngCsvParser.matches(ing_csv) is True
    assert AbnAmroTextParser.matches(ing_csv) is False  # must decline despite the ABN mention

    parsed = BankImporterFactory().parse_text(ing_csv)
    assert parsed.bank_key == "ing_csv"
    assert len(parsed.transactions) == 2
    assert parsed.transactions[0].amount == pytest.approx(-12.50)


def test_ing_csv_parser_official_semicolon_and_foreign_currency() -> None:
    # Official spec layout: semicolon delimiter, extra `Saldo`/`Tag` columns, NL thousands separator.
    semi_eur = (
        '"Datum";"Naam / Omschrijving";"Rekening";"Tegenrekening";"Code";"Af Bij";"Bedrag (EUR)";"Mutatiesoort";"Mededelingen";"Saldo na mutatie";"Tag"\n'
        '"20160531";"MW GA Pieterse";"NL20INGB0001234567";"NL71INGB0009876543";"GT";"Af";"283,90";"Internetbankieren";"Naam: Mw G A Pieterse";"730,29";"#t4"\n'
        '"20160531";"P. Post";"NL20INGB0001234567";"NL69INGB0123456789";"GT";"Bij";"1.014,19";"Internetbankieren";"Naam: P. Post";"1014,19";"#t3"\n'
    )
    parsed = BankImporterFactory().parse_text(semi_eur)
    assert IngCsvParser.matches(semi_eur) is True
    assert parsed.account_iban == "NL20INGB0001234567"
    assert [t.amount for t in parsed.transactions] == [Decimal("-283.90"), Decimal("1014.19")]
    assert all(t.currency == "EUR" for t in parsed.transactions)

    # Foreign-currency account: name column is "Naam", amount already signed, currency in "Valuta".
    foreign = (
        '"Datum";"Naam";"Rekening";"Tegenrekening";"Code";"Af Bij";"Bedrag";"Valuta";"Mutatiesoort";"Betalingskenmerk";"Mededelingen";"Saldo na mutatie";"Tag"\n'
        '"20160531";"US Postal Service";"NL07INGB0020000001";"GB00NWBK00000012345678";"TRF";"Af";"-90,00";"USD";"Overboeking";"";"BETREFT TRANSACTIE";"1114,19";"#t"\n'
    )
    fparsed = BankImporterFactory().parse_text(foreign)
    assert fparsed.account_iban == "NL07INGB0020000001"
    (txn,) = fparsed.transactions
    assert txn.amount == pytest.approx(-90.00)
    assert txn.currency == "USD"
    assert txn.counterparty_name == "US Postal Service"


_ABN_PDF_OCR_SPLIT_SAMPLE = """\
ABN AMRO Rekeningafschrift
Datum afschrift 29-04-2022
Sort rekening (in EUR) PRIVEREKENING MET ROOD STAAN
 1.00,0
(29-04)
29-04 SEPA periodiek overb. 41 29-04-2022 100A0000000001S0P
IBAN: NL02ABNA0123456789
BIC: ABNANL2A
Naam: Vaste Lasten
Omschrijving: Vaste lasten Jan
 12,50
(29-04)
29-04 SEPA iDEAL 94 29-04-2022 0000AA00AAAAA0A
IBAN: NL20INGB0001234567
BIC: INGBNL2A
Naam: ING Bank NV Betaalverzoek
"""


_ABN_INLINE_TEXT_SAMPLE = """\
ABN AMRO Rekeningoverzicht
IBAN: NL12ABNA0123456789
01-05-2026 BEA Coffee Company 12,34 AF
02-05-2026 Salary May 2500,00 BIJ
"""


_ABN_REAL_PDF_TEXT_SAMPLE = """\
Rekeningafschrift
X ABN-AMRO
BIC ABNANL2A
Datum afschrift 29-04-2022
Boekdatum
Omschrijving
Bedrag af (debet)
Bedrag bij (credit)
(Rentedatum)
29-04
SEPA Periodieke overb.
1.000,00
(29-04)
IBAN: NL02ABNA0123456789
BIC: ABNANL2A
Naam: Vaste Lasten
Omschrijving: Vaste Lasten Jan
29-04
SEPA Periodieke overb.
300,00
(29-04)
IBAN: NL91ABNA0417164300
BIC: ABNANL2A
Naam: Boodschappen
Omschrijving: Huishoudgeld Jan
"""


def test_abn_parser_detects_rows_for_ocr_split_layout() -> None:
    parser = AbnAmroTextParser()
    parsed = parser.parse(_ABN_PDF_OCR_SPLIT_SAMPLE)

    assert parsed.bank_name == "ABN AMRO"
    assert len(parsed.transactions) == 2

    first = parsed.transactions[0]
    assert first.booking_date == date(2022, 4, 29)
    # " 1.00,0" is read as printed, by the rule every import shares: 100, where this reader used
    # to guess at a zero OCR dropped (#1576).
    assert first.amount == pytest.approx(-100.0)
    assert first.description_raw == "Vaste lasten Jan", "the payment's own text (#1543)"

    second = parsed.transactions[1]
    assert second.booking_date == date(2022, 4, 29)
    assert second.amount == pytest.approx(-12.50)
    assert second.description_raw == "ING Bank NV Betaalverzoek", "no Omschrijving: the Naam (#1543)"


def test_abn_parser_detects_abn_keyword_with_common_ocr_typos() -> None:
    parser = AbnAmroTextParser()
    assert parser.matches("ABNMRO Reknigafschrift BIC: ABNL2A")


def test_abn_parser_keeps_plain_text_rows_compatible() -> None:
    parser = AbnAmroTextParser()
    parsed = parser.parse(_ABN_INLINE_TEXT_SAMPLE)

    assert len(parsed.transactions) == 2
    assert parsed.transactions[0].amount == Decimal("-12.34")
    assert parsed.transactions[1].amount == pytest.approx(2500.0)


def test_abn_parser_handles_real_pdf_text_layer_layout() -> None:
    parser = AbnAmroTextParser()
    parsed = parser.parse(_ABN_REAL_PDF_TEXT_SAMPLE)

    assert len(parsed.transactions) == 2
    assert parsed.transactions[0].booking_date == date(2022, 4, 29)
    assert parsed.transactions[0].amount == pytest.approx(-1000.0)
    assert parsed.transactions[0].description_raw == "Vaste Lasten Jan"

    assert parsed.transactions[1].booking_date == date(2022, 4, 29)
    assert parsed.transactions[1].amount == pytest.approx(-300.0)
    assert parsed.transactions[1].description_raw == "Huishoudgeld Jan"


# ── Evidence / confidence tests ──────────────────────────────────────────────


def test_evidence_populated_on_inline_row() -> None:
    """Inline date+amount row should have evidence with source_lines and high confidence."""
    parser = AbnAmroTextParser()
    parsed = parser.parse(_ABN_INLINE_TEXT_SAMPLE)

    assert len(parsed.transactions) == 2
    ev = parsed.transactions[0].evidence
    assert ev.source_lines  # at least one line tracked
    assert ev.raw_line_excerpt != ""
    assert ev.parse_strategy == "text-layer"
    assert 0.0 < ev.confidence <= 1.0


def test_evidence_high_confidence_for_explicit_sign() -> None:
    """Transaction with explicit AF/BIJ sign marker should have sign_confidence=1.0."""
    parser = AbnAmroTextParser()
    parsed = parser.parse(_ABN_INLINE_TEXT_SAMPLE)

    # Both rows in the inline sample have explicit AF/BIJ markers.
    for tx in parsed.transactions:
        assert tx.evidence.field_confidence.sign == pytest.approx(1.0)
        assert "sign_inferred_from_description" not in tx.evidence.warnings


def test_evidence_a_year_from_the_header_is_read_not_guessed() -> None:
    """OCR split layout prints DD-MM; the year is the header's, so it costs nothing (#1457)."""
    parser = AbnAmroTextParser()
    parsed = parser.parse(_ABN_PDF_OCR_SPLIT_SAMPLE)

    assert len(parsed.transactions) == 2
    for tx in parsed.transactions:
        assert tx.booking_date.year == 2022, "the year of the Datum afschrift line"
        assert tx.evidence.field_confidence.booking_date == pytest.approx(1.0)
        assert "date_year_guessed" not in tx.evidence.warnings


# WHAT `pdftotext -layout` MAKES OF AN ABN AMRO STATEMENT (#1457), the text the dialog reads from a
# PDF: the booking date as day and month, the amount on the date's own line, the credit column
# found from the column header, whose labels stand apart as columns do (#1619). The year is printed
# once, in the header, or not at all.
_ABN_LAYOUT_ROWS = """\
Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)
31-03 SEPA Overboeking      500,00
15-03 BEA Supermarkt        45,00
02-03 SEPA Overboeking Salaris             2.500,00
"""


def test_a_pdf_with_the_year_in_its_header_reads_at_full_certainty() -> None:
    """#1457: every PDF row read 99 % and carried a year warning, for a year the header states."""
    parsed = AbnAmroTextParser().parse(
        "Rekeningafschrift\nX ABN-AMRO\nDatum afschrift 31-03-2026\n" + _ABN_LAYOUT_ROWS
    )

    assert [tx.booking_date for tx in parsed.transactions] == [
        date(2026, 3, 31),
        date(2026, 3, 15),
        date(2026, 3, 2),
    ]
    assert [tx.amount for tx in parsed.transactions] == [
        pytest.approx(-500.0),
        pytest.approx(-45.0),
        pytest.approx(2500.0),
    ]
    for tx in parsed.transactions:
        assert tx.evidence.confidence == pytest.approx(1.0)
        assert tx.evidence.warnings == []


def test_a_pdf_without_a_year_assumes_the_current_one_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1457: no year anywhere, so the year is the current one: a deduction that shows, a warning."""
    monkeypatch.setattr("app.services.bank_importers.today_local", lambda: date(2026, 9, 24))
    parsed = AbnAmroTextParser().parse("Rekeningafschrift\nX ABN-AMRO\n" + _ABN_LAYOUT_ROWS)

    assert [tx.booking_date for tx in parsed.transactions] == [
        date(2026, 3, 31),
        date(2026, 3, 15),
        date(2026, 3, 2),
    ]
    for tx in parsed.transactions:
        assert tx.evidence.warnings == ["date_year_guessed"]
        assert tx.evidence.field_confidence.booking_date == pytest.approx(0.5)
        assert tx.evidence.confidence == pytest.approx(0.875)


def test_a_year_found_elsewhere_in_the_text_is_still_an_assumption() -> None:
    """#1457: only the header states the statement year. A loose "20xx" elsewhere is used, and the
    row says it was assumed, because nothing ties that number to this statement."""
    parsed = AbnAmroTextParser().parse(
        "Rekeningafschrift\nX ABN-AMRO\nRekeningoverzicht 2025\n" + _ABN_LAYOUT_ROWS
    )

    assert [tx.booking_date.year for tx in parsed.transactions] == [2025, 2025, 2025]
    for tx in parsed.transactions:
        assert tx.evidence.warnings == ["date_year_guessed"]
        assert tx.evidence.confidence == pytest.approx(0.875)


# WHAT `pdftotext -layout` MAKES OF A REAL ABN AMRO STATEMENT (#1542). The header is a table: the
# labels on one line, their values on the line under it, the statement date in the columns of
# "Datum afschrift" (starting two columns to its left, as on 16 of the 17 pages measured). Every
# page repeats it, and not one page of the measured statement prints the date beside its label,
# the only form the tests above use. A card payment carries its own moment, "dd.mm.yy/hh.mm", in
# its details. The labels are the statement's; the values are made up.
_ABN_TWO_LINE_HEADER = (
    "Rekeningafschrift\n"
    "X ABN-AMRO\n"
    "Soort rekening            Rekeningnummer      Datum afschrift     Blad     Volgnr\n"
    "PRIVEREKENING             12.34.56.789      29-04-2022            1        7\n"
)
_ABN_TWO_LINE_ROWS = (
    "Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)\n"
    "29-04 SEPA Overboeking      500,00\n"
    "IBAN: NL02ABNA0123456789\n"
    "Naam: Vaste Lasten\n"
    "28-04 BEA, Betaalpas        12,34\n"
    "(28-04) Bakkerij,PAS123\n"
    "NR:AB12CD 28.04.22/14.32\n"
)


@pytest.mark.parametrize(
    "header",
    [_ABN_TWO_LINE_HEADER, "Rekeningafschrift\nX ABN-AMRO\nDatum afschrift 29-04-2022\n"],
    ids=["labels-over-values", "label-and-date-on-one-line"],
)
def test_the_header_year_is_read_under_its_label_as_well_as_beside_it(header: str) -> None:
    """#1542: the year was read only beside its label, where the measured statement never prints
    it, so every one of its 89 rows read 88 % and said the year was missing."""
    parser = AbnAmroTextParser()
    assert parser._extract_statement_year(header + _ABN_TWO_LINE_ROWS) == (2022, 4, True)

    parsed = parser.parse(header + _ABN_TWO_LINE_ROWS)
    assert [tx.booking_date for tx in parsed.transactions] == [date(2022, 4, 29), date(2022, 4, 28)]
    for tx in parsed.transactions:
        assert tx.evidence.field_confidence.booking_date == pytest.approx(1.0)
        assert "date_year_guessed" not in tx.evidence.warnings


def test_the_header_date_is_the_one_under_its_own_label() -> None:
    """#1542: the line under the labels holds every label's value, and only the date in the columns
    of "Datum afschrift" is the statement's. A January statement is not dated by the December date
    under the label beside it."""
    header = (
        "Rekeningafschrift\n"
        "X ABN-AMRO\n"
        "Datum vorig afschrift     Datum afschrift\n"
        "31-12-2021                31-01-2022\n"
    )
    assert AbnAmroTextParser()._extract_statement_year(header) == (2022, 1, True)


@pytest.mark.parametrize(
    ("header", "warnings"),
    [
        (
            "Rekeningafschrift\nX ABN-AMRO\nRekeningoverzicht 2022\n",
            ["date_year_from_card_payment"],
        ),
        (_ABN_TWO_LINE_HEADER.replace("29-04-2022", "03-01-2022"), []),
    ],
    ids=["a-year-but-no-header-date", "the-header-date"],
)
def test_a_card_payment_dates_its_row_where_the_rollback_cannot(
    header: str, warnings: list[str]
) -> None:
    """#1542: a January statement that opens on a December row, the year 2022 found in its text
    but no header date. No month rose reading down, so the rollback kept 2022; the card payment
    says 31.12.21, and it wins, saying so. A header dated 3 January 2022 puts the row in 2021 by
    itself (#1575), and the stamp agrees without a word."""
    rows = (
        "Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)\n"
        "31-12 BEA, Betaalpas        12,34\n"
        "(31-12) Bakkerij,PAS123\n"
        "NR:AB12CD 31.12.21/14.32\n"
    )
    (card,) = AbnAmroTextParser().parse(header + rows).transactions

    assert card.booking_date == date(2021, 12, 31)
    assert card.evidence.warnings == warnings


def test_a_january_statement_that_opens_on_a_december_row_dates_it_a_year_earlier() -> None:
    """#1575: the rollback needs a row above to see the month rise, and the first row has none, so
    a transfer of 31 December on a statement of 3 January 2022 was booked on 31 December 2022, a
    year after its own statement, at full certainty. The ICS reader's rule dates it: a month after
    the header's month is the year before."""
    header = _ABN_TWO_LINE_HEADER.replace("29-04-2022", "03-01-2022")
    rows = (
        "Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)\n"
        "31-12 SEPA Overboeking      500,00\n"
        "(31-12)         IBAN: NL02ABNA0123456789\n"
        "                Naam: Vaste Lasten\n"
    )
    (row,) = AbnAmroTextParser().parse(header + rows).transactions

    assert row.booking_date == date(2021, 12, 31)
    assert row.amount == pytest.approx(-500.0)
    assert "date_year_guessed" not in row.evidence.warnings
    assert row.evidence.field_confidence.booking_date == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("rows", "booked"),
    [
        (
            "31-12 SEPA Overboeking      500,00\n"
            "(31-12)         Naam: Vaste Lasten\n"
            "02-01 SEPA Overboeking      40,00\n"
            "(02-01)         Naam: J. Jansen\n",
            [date(2021, 12, 31), date(2022, 1, 2)],
        ),
        (
            "02-01 SEPA Overboeking      40,00\n"
            "(02-01)         Naam: J. Jansen\n"
            "31-12 SEPA Overboeking      500,00\n"
            "(31-12)         Naam: Vaste Lasten\n"
            "28-12 SEPA Overboeking      25,00\n"
            "(28-12)         Naam: Bakkerij\n",
            [date(2022, 1, 2), date(2021, 12, 31), date(2021, 12, 28)],
        ),
    ],
    ids=["oldest-first", "newest-first"],
)
def test_the_header_month_dates_every_row_in_either_order(rows: str, booked: list[date]) -> None:
    """#1575: with the header's month, each row's year follows from its own month, whichever way
    the rows run. Oldest first, no month rose reading down and December stayed in 2022; newest
    first, a rollback on top of the header's rule would move the second December row back a year
    more."""
    header = _ABN_TWO_LINE_HEADER.replace("29-04-2022", "03-01-2022")
    parsed = AbnAmroTextParser().parse(
        header + "Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)\n" + rows
    )

    assert [tx.booking_date for tx in parsed.transactions] == booked


def test_a_payment_on_new_years_eve_booked_in_january_stays_in_january() -> None:
    """#1542: paid on 31.12.21, booked on 3 January. The booking follows the payment, so the stamp
    puts it in 2022, the year nearest the payment, not in the stamp's own 2021."""
    header = _ABN_TWO_LINE_HEADER.replace("29-04-2022", "04-01-2022")
    rows = (
        "Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)\n"
        "03-01 BEA, Betaalpas        12,34\n"
        "(31-12) Bakkerij,PAS123\n"
        "NR:AB12CD 31.12.21/23.58\n"
    )
    (card,) = AbnAmroTextParser().parse(header + rows).transactions

    assert card.booking_date == date(2022, 1, 3)
    assert card.evidence.warnings == []


def test_without_a_header_year_a_card_payment_still_states_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1542: a year that is truly guessed (no header, no card payment) keeps its deduction and its
    warning; the row whose card payment names the year is read at full certainty."""
    monkeypatch.setattr("app.services.bank_importers.today_local", lambda: date(2022, 9, 24))
    plain, card = AbnAmroTextParser().parse(
        "Rekeningafschrift\nX ABN-AMRO\n" + _ABN_TWO_LINE_ROWS
    ).transactions

    assert plain.booking_date == date(2022, 4, 29)
    assert plain.evidence.warnings == ["date_year_guessed"]
    assert plain.evidence.field_confidence.booking_date == pytest.approx(0.5)
    assert card.booking_date == date(2022, 4, 28)
    assert card.evidence.warnings == []
    assert card.evidence.field_confidence.booking_date == pytest.approx(1.0)


# THE DETAILS AS `pdftotext -layout` PRINTS THEM (#1543), under the header of #1542. The first
# detail line opens with the interest date and the others stand in its column. Each field is one
# string cut every 32 characters: inside a word ("Webwin" / "kel"), or on a space, which then ends
# the first line of "Omschrijving:" or opens its third. The labels and the layout are the
# statement's; the values are made up.
_ABN_DETAIL_ROWS = (
    "Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)\n"
    "30-04 SEPA iDEAL            25,00\n"
    "(30-04)         IBAN: DE89370400440532013000\n"
    "                BIC: COBADEFFXXX\n"
    "                Naam: Stichting Voorbeeld Webwin\n"
    "                kel Nederland\n"
    "                Omschrijving: Bestelling 471123\n"
    "                twee lampen en een snoer voor de\n"
    "                 gang\n"
    "                Kenmerk: 30-04-2022 12:34 000001\n"
    "                2345678901\n"
    "29-04 SEPA Overboeking      40,00\n"
    "(29-04)         IBAN: BE68539007547034\n"
    "                BIC: GKCCBEBB\n"
    "                Naam: J. Jansen\n"
    "28-04 BEA, Betaalpas        12,34\n"
    "(28-04)         Bakkerij De Korenaar,PAS123\n"
    "                NR:AB12CD 28.04.22/14.32\n"
    "                UTRECHT\n"
    "27-04 ABN AMRO Bank N.V.     4,95\n"
    "(27-04)         BetaalGemak                4,95\n"
    "26-04 Renteafsluiting per 31.03   0,12\n"
    "(26-04)         Debetrente                 0,12\n"
)


def _detail_rows() -> list[BankStatementTransaction]:
    return AbnAmroTextParser().parse(_ABN_TWO_LINE_HEADER + _ABN_DETAIL_ROWS).transactions


@pytest.mark.parametrize(
    ("row", "description"),
    [
        (0, "Bestelling 471123 twee lampen en een snoer voor de gang"),
        (1, "J. Jansen"),
        (2, "Bakkerij De Korenaar"),
        (3, "ABN AMRO Bank N.V."),
        (4, "Renteafsluiting per 31.03"),
    ],
    ids=["omschrijving-over-three-lines", "naam", "card-payment-shop", "bank-costs", "interest"],
)
def test_the_description_is_the_payments_own_text(row: int, description: str) -> None:
    """#1543: every row's description was the kind of booking ("SEPA iDEAL", "BEA, Betaalpas"), and
    what a payment was for reached no row. The owner's order: "Omschrijving:" up to the next label,
    else "Naam:", else the first line under the booking without its interest date and card number,
    else the booking line, which is what the bank's cost and interest lines get: their first line
    carries an amount."""
    assert _detail_rows()[row].description_raw == description


def test_no_description_carries_an_amount() -> None:
    """#1543: never a source with an amount in it; one that has one gives way to the next."""
    for tx in _detail_rows():
        assert not re.search(r"\d,\d{2}", tx.description_raw)

    text = _ABN_TWO_LINE_HEADER + (
        "Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)\n"
        "29-04 SEPA Overboeking      40,00\n"
        "(29-04)         IBAN: BE68539007547034\n"
        "                Naam: J. Jansen\n"
        "                Omschrijving: Terug 12,50 lunch\n"
    )
    (tx,) = AbnAmroTextParser().parse(text).transactions
    assert tx.description_raw == "J. Jansen"


def test_a_booking_of_the_bank_itself_has_the_bank_as_its_counterparty() -> None:
    """#1543: the card payment's pattern read any first line that opened with "(dd-mm)", so the
    bank's cost line was the counterparty, amount and all ("BetaalGemak 4,95"). It reads a card
    payment only now, and a booking of the bank's own has the bank."""
    _ideal, _transfer, card, costs, interest = _detail_rows()
    assert costs.counterparty_name == "ABN AMRO Bank N.V."
    assert interest.counterparty_name == "ABN AMRO Bank N.V."
    assert card.counterparty_name == "Bakkerij De Korenaar", "a card payment keeps its shop"


def test_a_name_over_two_lines_is_whole() -> None:
    """#1543: the name was read to the end of the "Naam:" line and lost its second. The line is
    cut inside a word, so the two join without a space."""
    assert _detail_rows()[0].counterparty_name == "Stichting Voorbeeld Webwinkel Nederland"


@pytest.mark.parametrize(
    ("printed", "read"),
    [
        ("IBAN: DE89370400440532013000", "DE89370400440532013000"),
        ("IBAN: BE68539007547034", "BE68539007547034"),
        # 27 characters: the line is full at 32, and the last one runs onto the next.
        ("IBAN: FR1420041010050500013M0260\n                6", "FR1420041010050500013M02606"),
        ("IBAN: DE88370400440532013000", None),
    ],
    ids=["de", "be", "fr-over-two-lines", "check-digits-wrong"],
)
def test_an_iban_of_any_country_is_read_where_its_check_digits_hold(
    printed: str, read: str | None
) -> None:
    """#1543: only a Dutch IBAN was read, and a payment service's account is as often German,
    Belgian, Luxembourgish or Irish. One whose check digits do not hold is not an IBAN."""
    text = _ABN_TWO_LINE_HEADER + (
        "Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)\n"
        "29-04 SEPA Overboeking      40,00\n"
        f"(29-04)         {printed}\n"
        "                Naam: J. Jansen\n"
    )
    (tx,) = AbnAmroTextParser().parse(text).transactions
    assert tx.counterparty_iban == read


def test_the_description_score_still_reads_the_booking_line() -> None:
    """#1543: the new description is not what the score reads. "J. Jansen" is no kind of booking
    and would score 0.8; the booking line, "SEPA Overboeking", is one and scores 1.0."""
    transfer = _detail_rows()[1]
    assert transfer.evidence.field_confidence.description == pytest.approx(1.0)
    assert transfer.evidence.confidence == pytest.approx(1.0)


def test_a_cash_withdrawal_keeps_its_booking_line_as_its_description() -> None:
    """#1543 left a cash withdrawal open (the measured statement has none). Its first line is where
    the machine stood, not a shop, and the "GEA" of its booking line is what files it as cash
    (`merchant_lookup.is_cash_withdrawal`): "SCHIPHOL" read as a shop went to travel."""
    text = _ABN_TWO_LINE_HEADER + (
        "Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)\n"
        "29-04 GEA, Betaalpas        50,00\n"
        "(29-04)         SCHIPHOL PLAZA,PAS123\n"
        "                NR:AB12CD 29.04.22/09.15\n"
    )
    (tx,) = AbnAmroTextParser().parse(text).transactions
    assert tx.description_raw == "GEA, Betaalpas"
    assert tx.counterparty_name == "SCHIPHOL PLAZA"


# THE STATEMENT'S OWN TOTALS AS `pdftotext -layout` PRINTS THEM (#1544), on the first page under
# the header of #1542: the four labels on one line and the amounts under them, each amount starting
# in its label's first column (the owner's statement: 4 of 4). The labels and the columns are the
# statement's; the values are made up. The rows below move 512,34 out and 1.000,00 in.
_ABN_TOTALS_HEADER = (
    "Vorig saldo                   Nieuw saldo          Totaal afgeschreven              Totaal bijgeschreven\n"
    "1.000,00                      1.487,66             512,34                           1.000,00\n"
)
_ABN_TOTALS_ROWS = (
    "Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)\n"
    "29-04 SEPA Overboeking      500,00\n"
    "(29-04)         IBAN: NL02ABNA0123456789\n"
    "                Naam: Vaste Lasten\n"
    "28-04 BEA, Betaalpas        12,34\n"
    "(28-04)         Bakkerij,PAS123\n"
    "                NR:AB12CD 28.04.22/14.32\n"
    "25-04 SEPA Overboeking                        1.000,00\n"
    "(25-04)         IBAN: NL02ABNA0123456789\n"
    "                Naam: Werkgever\n"
)


def test_the_statement_totals_are_read_under_their_labels() -> None:
    """#1544: the previous and new balance and the totals out and in, as the header prints them:
    labels over amounts, each amount in its label's columns."""
    totals = AbnAmroTextParser().parse(
        _ABN_TWO_LINE_HEADER + _ABN_TOTALS_HEADER + _ABN_TOTALS_ROWS
    ).totals
    assert totals is not None
    assert (totals.opening, totals.closing) == (Decimal("1000.0"), Decimal("1487.66"))
    assert (totals.stated_out, totals.stated_in) == (Decimal("512.34"), Decimal("1000.0"))


def test_rows_that_add_up_to_the_stated_totals_pass_the_check() -> None:
    """#1544: the check on the whole file that takes the place of a score on every row. The rows
    move 512,34 out and 1.000,00 in, and 1.000,00 + 1.000,00 - 512,34 is the new balance."""
    totals = AbnAmroTextParser().parse(
        _ABN_TWO_LINE_HEADER + _ABN_TOTALS_HEADER + _ABN_TOTALS_ROWS
    ).totals
    assert totals is not None
    assert (totals.read_out, totals.read_in) == (Decimal("512.34"), Decimal("1000.0"))
    assert totals.misses == []
    assert totals.adds_up


def test_a_row_the_reader_missed_shows_in_the_totals_and_by_how_much() -> None:
    """#1544: rows that do not add up to the stated totals say which figure they miss and by how
    much. Here the 1.000,00 coming in was not read: the total in and the new balance are both
    1.000,00 short, and the total out still holds."""
    rows = _ABN_TOTALS_ROWS.split("25-04 ")[0]
    totals = AbnAmroTextParser().parse(_ABN_TWO_LINE_HEADER + _ABN_TOTALS_HEADER + rows).totals
    assert totals is not None and not totals.adds_up
    assert [(m.figure, m.statement, m.rows, m.difference) for m in totals.misses] == [
        ("in", Decimal("1000.0"), Decimal("0.0"), Decimal("1000.0")),
        ("closing", Decimal("1487.66"), Decimal("487.66"), Decimal("1000.0")),
    ]


@pytest.mark.parametrize(
    ("stated_out", "holds"),
    [(Decimal("0.30"), True), (Decimal("0.304"), True), (Decimal("0.31"), False)],
    ids=["the-same-figure-is-no-difference", "under-half-a-cent-is-none", "a-cent-is-one"],
)
def test_the_totals_compare_within_half_a_cent(stated_out: Decimal, holds: bool) -> None:
    """#1544, ADR-0003: the sums are exact since #1852, and still compared within MONEY_EPSILON
    until ADR-0003's tolerance is retired: under half a cent is no difference, a cent is one."""
    totals = StatementTotals(
        stated_out=stated_out,
        stated_in=Decimal("0"),
        read_out=sum((-amount for amount in (Decimal("-0.10"), Decimal("-0.20"))), Decimal("0")),
        read_in=Decimal("0"),
        opening=Decimal("1.0"),
        closing=Decimal("0.7"),
    )
    assert [m.figure for m in totals.misses] == ([] if holds else ["out"])
    assert totals.adds_up is holds


def test_a_statement_that_does_not_state_all_four_totals_has_no_check() -> None:
    """#1544: no stated totals, no check; and a check on three of the four would say more than it
    knows, so a header the reader could not read whole gives none either."""
    parser = AbnAmroTextParser()
    assert parser.parse(_ABN_TWO_LINE_HEADER + _ABN_TOTALS_ROWS).totals is None

    three = _ABN_TOTALS_HEADER.replace("1.000,00\n", "\n", 1)
    assert parser.parse(_ABN_TWO_LINE_HEADER + three + _ABN_TOTALS_ROWS).totals is None


def test_a_booking_line_of_no_known_kind_is_a_field_to_check() -> None:
    """#1544: a booking line the parser does not know as a kind of booking cost the description
    score 0.2 and carried no code, so the dialog, which names a field to check in words, had no
    word for it. It carries one now; a known kind carries none."""
    text = _ABN_TWO_LINE_HEADER + (
        "Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)\n"
        "29-04 SEPA Overboeking      40,00\n"
        "28-04 Correctie             12,34\n"
    )
    known, unknown = AbnAmroTextParser().parse(text).transactions
    assert known.evidence.warnings == []
    assert unknown.evidence.warnings == ["description_kind_unknown"]
    assert unknown.evidence.field_confidence.description == pytest.approx(0.8)


def test_evidence_multiline_warning_for_split_layout() -> None:
    """Multi-line transactions (date / description / amount on separate lines) get multiline warning."""
    parser = AbnAmroTextParser()
    parsed = parser.parse(_ABN_PDF_OCR_SPLIT_SAMPLE)

    for tx in parsed.transactions:
        assert "multiline_transaction" in tx.evidence.warnings
        assert len(tx.evidence.source_lines) > 1


def test_evidence_confidence_within_bounds() -> None:
    """Overall confidence must be in [0, 1] for all parsed transactions."""
    parser = AbnAmroTextParser()
    for sample in (_ABN_PDF_OCR_SPLIT_SAMPLE, _ABN_INLINE_TEXT_SAMPLE, _ABN_REAL_PDF_TEXT_SAMPLE):
        parsed = parser.parse(sample)
        for tx in parsed.transactions:
            assert 0.0 < tx.evidence.confidence <= 1.0, f"Out of range: {tx.evidence.confidence}"


def test_evidence_field_confidence_all_populated() -> None:
    """All four field confidences must be populated."""
    parser = AbnAmroTextParser()
    parsed = parser.parse(_ABN_REAL_PDF_TEXT_SAMPLE)
    for tx in parsed.transactions:
        fc = tx.evidence.field_confidence
        assert 0.0 < fc.booking_date <= 1.0
        assert 0.0 < fc.amount <= 1.0
        assert 0.0 < fc.sign <= 1.0
        assert 0.0 < fc.description <= 1.0


# January 2024 statement with two December 2023 transactions at the bottom.
# The parser must roll back the inferred year when the month increases while
# reading downward (newest-first ordering).
_ABN_YEAR_ROLLBACK_SAMPLE = """\
Rekeningafschrift
X ABN-AMRO
BIC ABNANL2A
Datum afschrift 31-01-2024
Boekdatum
Omschrijving
Bedrag af (debet)
Bedrag bij (credit)
(Rentedatum)
31-01
SEPA Periodieke overb.
500,00
(31-01)
15-01
BEA Supermarkt
45,00
(15-01)
28-12
SEPA Overboeking
200,00
(28-12)
27-12
BEA Benzinestation
60,00
(27-12)
"""


def test_year_rollback_december_at_bottom_of_january_statement() -> None:
    """Transactions dated December at the bottom of a January statement must get
    year N-1, not year N — the parser detects the month increase (Jan→Dec) and
    rolls back the inferred year by one."""
    parser = AbnAmroTextParser()
    parsed = parser.parse(_ABN_YEAR_ROLLBACK_SAMPLE)

    assert len(parsed.transactions) == 4

    dates = [tx.booking_date for tx in parsed.transactions]
    # January rows → 2024
    assert dates[0] == date(2024, 1, 31)
    assert dates[1] == date(2024, 1, 15)
    # December rows → 2023  (year rollback)
    assert dates[2] == date(2023, 12, 28), f"Expected 2023-12-28, got {dates[2]}"
    assert dates[3] == date(2023, 12, 27), f"Expected 2023-12-27, got {dates[3]}"


# THE RAW LINE TRAVELS WITH THE ROW (#794): the import keys re-import detection on the source as it
# came from the file, so every parser must hand it over untouched.


def test_abn_parser_carries_the_whole_block_as_the_source_line() -> None:
    parsed = AbnAmroTextParser().parse(_ABN_REAL_PDF_TEXT_SAMPLE)
    first = parsed.transactions[0]
    assert first.raw_line.startswith("29-04")
    assert "Naam: Vaste Lasten" in first.raw_line, "the details are in it, not just the start line"
    assert "Huishoudgeld" not in first.raw_line, "and only this block's details"


def test_ing_csv_parser_carries_every_cell_as_the_source_line() -> None:
    parsed = IngCsvParser().parse(_ING_CSV)
    raw = parsed.transactions[0].raw_line
    for cell in ("20230328", "Shop 4721 Centraal L2 NLD", "NL20INGB0001234567", "Pasvolgnr: 900 Apple Pay"):
        assert cell in raw


def test_an_ing_row_that_cannot_be_read_is_counted_not_dropped() -> None:
    """#1383: a row with no amount, or a date that is not YYYYMMDD, vanished without a word, so the
    dialog counted one transaction fewer than the file had and said nothing about it."""
    text = _ING_CSV + (
        '"20230315","Zonder bedrag","NL20INGB0001234567","","BA","Af","","Betaalautomaat",""\n'
        '"15-03-2023","Verkeerde datum","NL20INGB0001234567","","BA","Af","5,00","Betaalautomaat",""\n'
    )
    parsed = BankImporterFactory().parse_text(text)
    assert len(parsed.transactions) == 2
    assert parsed.skipped == [
        "row 4: the date or the amount is missing",
        "row 5: the date or the amount could not be read",
    ]


# WHAT `pdftotext -layout` MAKES OF AN ICS CREDIT-CARD STATEMENT (#1552), its shape measured on two
# real ones: the header's labels over their values, the four totals each with "Af" or "Bij", two
# dates per row, a head per card with the holder under it, the rate on the line under a
# foreign-currency row, and the current account in the sentence about the direct debit. The
# labels are the statement's; every name, number and amount is made up.
def _ics_statement(statement_date: str, totals: str, rows: str) -> str:
    return (
        "International Card Services BV                                   www.icscards.nl/card\n"
        "Postbus 12345                                                    Bankrek. NL91ABNA0417164300\n"
        "1100 AA Diemen                                                   BIC: ABNANL2A\n"
        "Telefoon 020 - 1 234 567                                         ICS identificatienummer bij incasso:\n"
        "Kvk Amsterdam nr. 12.345.678                                     NL11ZZZ123456780000\n"
        "\n"
        "     Datum                                   ICS-klantnummer      Volgnummer      Bladnummer\n"
        f"     {statement_date:<40}12345678901          8               1 van 1\n"
        "     Vorig openstaand saldo                  Totaal ontvangen betalingen      Totaal nieuwe uitgaven      Nieuw openstaand saldo\n"
        f"     {totals}\n"
        "\n"
        "          Datum          Datum      Omschrijving                                       Bedrag in          Bedrag in\n"
        "          transactie     boeking                                                       vreemde valuta     euro's\n"
        "\n"
        f"{rows}"
        "      Uw betalingen aan International Card Services BV zijn bijgewerkt tot 2 september 2026.\n"
        "      Het openstaand saldo van € 133,00 wordt omstreeks 24 september 2026 van uw tegenrekening\n"
        "      NL22INGB0001234567 met machtigingskenmerk C123456789012345 geïncasseerd.\n"
    )


_ICS_BAKERY_ROW = (
    "          20 aug.        22 aug.    BAKKERIJ DE KORENAAR       UTRECHT        NL                   12,50     Af\n"
)
_ICS_SEPTEMBER_ROWS = (
    "          21 aug.        21 aug.    GEINCASSEERD VORIG SALDO                                         150,00     Bij\n"
    "          28 aug.        28 aug.    JAARKOSTEN CARD                                                    5,00     Af\n"
    "\n"
    "          Uw Card met als laatste vier cijfers 1234\n"
    "          J. JANSEN\n"
    f"{_ICS_BAKERY_ROW}"
    "          25 aug.        26 aug.    BOOKSHOP.EXAMPLE           LONDON         GB     20,00 GBP     23,40     Af\n"
    "                                    Wisselkoers GBP            0,85470\n"
    "          30 aug.        31 aug.    WEBWINKEL.EXAMPLE          AMSTERDAM      NL                    9,95     Bij\n"
    "          01 sep.        02 sep.    SUPERMARKT HOEK            UTRECHT        NL                  102,05     Af\n"
)
# Previous balance 150,00 owed; received 150,00 + 9,95; spent 5,00 + 12,50 + 23,40 + 102,05;
# new balance 150,00 + 142,95 - 159,95 = 133,00 owed.
_ICS_SEPTEMBER_TOTALS = (
    "€ 150,00                     Af   € 159,95          Bij      € 142,95           Af   € 133,00          Af"
)
_ICS_SEPTEMBER = _ics_statement("3 september 2026", _ICS_SEPTEMBER_TOTALS, _ICS_SEPTEMBER_ROWS)


def test_the_factory_picks_the_ics_reader_not_the_abn_amro_one() -> None:
    """#1552: the header prints ABN AMRO's BIC (ICS banks there), the ABN AMRO reader's keywords
    claimed the file, found none of its rows, and the dialog said the file could not be read."""
    assert AbnAmroTextParser.matches(_ICS_SEPTEMBER), "the BIC alone is enough for that reader"
    assert isinstance(BankImporterFactory().detect_parser(_ICS_SEPTEMBER), IcsCardTextParser)

    parsed = BankImporterFactory().parse_text(_ICS_SEPTEMBER)
    assert (parsed.bank_key, parsed.bank_name) == ("ics_card_text", "ICS")
    assert len(parsed.transactions) == 6, "two account rows and four card rows; no head, no name"
    # The first IBAN in the text is the issuer's, the second the reader's current account: neither
    # is the card. The issuer's goes on as the proposed settlement IBAN (#410, #1553).
    assert parsed.account_iban is None
    assert parsed.settlement_iban == "NL91ABNA0417164300"


def test_an_ics_statement_names_its_card_by_the_customer_number() -> None:
    """#1552, the owner's decision of 25 September 2026: the customer number under
    "ICS-klantnummer" is the card account's own number. It is read in that label's column and
    handed on as `account_number`, never as the IBAN, which the statement does not print for the
    card; the sequence and page numbers under the labels beside it are never taken for it."""
    parsed = IcsCardTextParser().parse(_ICS_SEPTEMBER)
    assert parsed.account_number == "12345678901"
    assert parsed.account_iban is None


def test_an_ics_customer_number_beside_its_label_is_read_and_none_without_the_label() -> None:
    """#1552: text pasted or run together puts the number beside its label. A statement without
    the label names no account, as every ICS statement did before."""
    header = (
        "     Datum                                   ICS-klantnummer      Volgnummer      Bladnummer\n"
    )
    run_together = _ICS_SEPTEMBER.replace(header, "     ICS-klantnummer: 98765432101\n" + header)
    assert IcsCardTextParser().parse(run_together).account_number == "98765432101"

    without = _ICS_SEPTEMBER.replace("ICS-klantnummer", "Referentie     ")
    assert IcsCardTextParser().parse(without).account_number is None


def test_an_ics_row_has_both_dates_and_the_year_from_the_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1552: the booking date is the second date, the transaction date the first, and the year is
    the header's ("3 september 2026"), not the clock's."""
    monkeypatch.setattr("app.services.bank_importers.today_local", lambda: date(2030, 1, 15))
    rows = IcsCardTextParser().parse(_ICS_SEPTEMBER).transactions

    (bakery,) = [tx for tx in rows if tx.merchant_clean == "BAKKERIJ DE KORENAAR"]
    assert (bakery.transaction_date, bakery.booking_date) == (date(2026, 8, 20), date(2026, 8, 22))
    assert (rows[-1].transaction_date, rows[-1].booking_date) == (date(2026, 9, 1), date(2026, 9, 2))
    for tx in rows:
        assert tx.evidence.warnings == []
        assert tx.evidence.field_confidence.booking_date == pytest.approx(1.0)


def test_a_january_ics_statement_puts_its_december_rows_in_the_year_before() -> None:
    """#1552: a statement spans the header's month and the one before, and the year is printed
    only in the header. A row in a month after the header's is from the previous year, and a
    purchase on 31 December booked on 2 January straddles the two."""
    rows = (
        "          28 dec.        29 dec.    BAKKERIJ DE KORENAAR       UTRECHT        NL                   12,50     Af\n"
        "          31 dec.        02 jan.    SUPERMARKT HOEK            UTRECHT        NL                   30,00     Af\n"
        "          03 jan.        04 jan.    WEBWINKEL.EXAMPLE          AMSTERDAM      NL                    9,95     Bij\n"
    )
    totals = "€ 100,00      Af   € 9,95      Bij      € 42,50      Af   € 132,55      Af"
    parsed = IcsCardTextParser().parse(_ics_statement("5 januari 2026", totals, rows))

    assert [(tx.transaction_date, tx.booking_date) for tx in parsed.transactions] == [
        (date(2025, 12, 28), date(2025, 12, 29)),
        (date(2025, 12, 31), date(2026, 1, 2)),
        (date(2026, 1, 3), date(2026, 1, 4)),
    ]
    assert parsed.totals is not None and parsed.totals.adds_up


def test_an_ics_af_row_is_money_out_and_a_bij_row_money_in() -> None:
    """#1552: "Af" behind the amount is spending on the card, "Bij" a payment or refund to it."""
    rows = IcsCardTextParser().parse(_ICS_SEPTEMBER).transactions
    amounts = {tx.merchant_clean: tx.amount for tx in rows}

    assert amounts["GEINCASSEERD VORIG SALDO"] == Decimal("150.00")
    assert amounts["JAARKOSTEN CARD"] == Decimal("-5.00")
    assert amounts["BAKKERIJ DE KORENAAR"] == Decimal("-12.50")
    assert amounts["WEBWINKEL.EXAMPLE"] == Decimal("9.95")
    assert amounts["SUPERMARKT HOEK"] == Decimal("-102.05")


def test_an_ics_row_in_a_foreign_currency_counts_in_euros_and_its_rate_is_no_row() -> None:
    """#1552: the euro amount is the one booked; the foreign amount, its currency and the rate go
    along with the row as text, and nothing is converted."""
    parsed = IcsCardTextParser().parse(_ICS_SEPTEMBER)
    assert len(parsed.transactions) == 6, "the rate line is not a row of its own"
    (book,) = [tx for tx in parsed.transactions if tx.merchant_clean == "BOOKSHOP.EXAMPLE"]

    assert book.amount == Decimal("-23.40")
    assert book.currency == "EUR"
    assert book.description_raw.endswith("20,00 GBP Wisselkoers GBP 0,85470")
    assert "Wisselkoers GBP" in book.raw_line, "the rate line is part of the row's source"
    assert len(book.evidence.source_lines) == 2
    assert not any("Wisselkoers" in tx.raw_line for tx in parsed.transactions if tx is not book)


def test_the_ics_rows_add_up_to_the_totals_in_its_header() -> None:
    """#1552, #1544: the header states what the rows add up to. Read against it, the file is known
    to be read whole, and a row the reader missed is a difference, not a quiet short import."""
    totals = IcsCardTextParser().parse(_ICS_SEPTEMBER).totals
    assert totals is not None
    assert totals.stated_out == Decimal("142.95")
    assert totals.stated_in == Decimal("159.95")
    assert totals.opening == Decimal("-150.00"), "owed on the card"
    assert totals.closing == Decimal("-133.00")
    assert totals.read_out == totals.stated_out
    assert totals.read_in == totals.stated_in
    assert totals.adds_up

    missed = _ics_statement(
        "3 september 2026", _ICS_SEPTEMBER_TOTALS, _ICS_SEPTEMBER_ROWS.replace(_ICS_BAKERY_ROW, "")
    )
    short = IcsCardTextParser().parse(missed).totals
    assert short is not None and not short.adds_up
    assert short.stated_out - short.read_out == Decimal("12.50")


def test_an_ics_statement_names_the_figure_its_rows_miss() -> None:
    """#1544: the card statement's check says which figure is off and by how much, as the ABN AMRO
    one does. Without the bakery's 12,50 the spending and the new balance are both 12,50 short."""
    missed = _ics_statement(
        "3 september 2026", _ICS_SEPTEMBER_TOTALS, _ICS_SEPTEMBER_ROWS.replace(_ICS_BAKERY_ROW, "")
    )
    totals = IcsCardTextParser().parse(missed).totals
    assert totals is not None
    assert [(m.figure, m.statement, m.rows, m.difference) for m in totals.misses] == [
        ("out", Decimal("142.95"), Decimal("130.45"), Decimal("12.50")),
        ("closing", Decimal("-133.00"), Decimal("-120.50"), Decimal("12.50")),
    ]


def test_an_ics_text_layer_is_read_without_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    """#1552: the check before the import counted no date in "12 aug.", took a good text layer for
    a weak one, and ran OCR over every page first (14.4 s for one page) before using it anyway."""
    ocr_runs: list[str] = []
    monkeypatch.setattr(receipt_ocr, "_pdf_text_layer_pages", lambda path: [_ICS_SEPTEMBER])
    monkeypatch.setattr(
        receipt_ocr,
        "_ocr_pdf_pages",
        lambda path, page_numbers=None: ocr_runs.append(str(path)) or [],
    )

    text = receipt_ocr.extract_text_from_document_bytes(b"%PDF-1.4", "application/pdf", "card.pdf")

    # The text layer as the reader keeps it: stripped, as pdftotext's output always was.
    assert text == _ICS_SEPTEMBER.strip()
    assert ocr_runs == []


# ── #1962: a sign read the wrong way ─────────────────────────────────────────────────────────────
# Every row below is invented. Each case read the sign wrong, without a word, until #1962.

_DIRECTION_CSV = (
    "Datum;Omschrijving;Bedrag;{header}\n"
    "15-05-2026;Coffee beans;12,50;{debit}\n"
    "16-05-2026;Salary May;2500,00;{credit}\n"
)


def test_a_direction_the_reader_does_not_know_skips_the_row_with_a_sentence() -> None:
    """ "Afschrijving" is no value the direction column is read by: the row is skipped and said,
    where the unsigned 12,50 came in as money in."""
    text = _DIRECTION_CSV.format(header="Debit/Credit", debit="Afschrijving", credit="Bij")
    parsed = GenericCsvParser().parse(text)
    assert [t.amount for t in parsed.transactions] == [pytest.approx(2500.0)]
    assert parsed.skipped == [f"row 2: {UNKNOWN_DIRECTION_MESSAGE}"]


def test_a_creditdebet_column_gives_the_sign() -> None:
    text = _DIRECTION_CSV.format(header="CreditDebet", debit="D", credit="C")
    assert generic_csv_columns(text.splitlines()[0].split(";"))["direction"] == 3
    parsed = GenericCsvParser().parse(text)
    assert [t.amount for t in parsed.transactions] == [pytest.approx(-12.5), pytest.approx(2500.0)]
    assert parsed.skipped == []


async def test_the_one_step_route_reads_the_direction_as_the_dialog_does(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session, "acc_unknown")
    await _seed_account_with_iban(db_session, account_id="acc_creditdebet", iban="NL02BANK0123456789")
    unknown = _DIRECTION_CSV.format(header="Debit/Credit", debit="Afschrijving", credit="Bij")
    body = (await _post_csv(client, "acc_unknown", unknown)).json()
    assert body["imported"] == 1
    assert body["errors"] == [{"row": 2, "message": UNKNOWN_DIRECTION_MESSAGE}]

    creditdebet = _DIRECTION_CSV.format(header="CreditDebet", debit="D", credit="C")
    body = (await _post_csv(client, "acc_creditdebet", creditdebet)).json()
    assert (body["imported"], body["errors"]) == (2, [])
    amounts = (
        await db_session.execute(
            select(Transaction.amount).where(Transaction.account_id == "acc_creditdebet")
        )
    ).scalars().all()
    assert sorted(amounts) == [pytest.approx(-12.5), pytest.approx(2500.0)]


def test_an_empty_direction_beside_an_unsigned_amount_skips_the_row() -> None:
    """#2101: an empty direction cell skipped the check, and the unsigned 12,50 came in as money in."""
    text = _DIRECTION_CSV.format(header="Debit/Credit", debit="", credit="Bij")
    parsed = GenericCsvParser().parse(text)
    assert [t.amount for t in parsed.transactions] == [pytest.approx(2500.0)]
    assert parsed.skipped == [f"row 2: {UNKNOWN_DIRECTION_MESSAGE}"]


@pytest.mark.parametrize(("raw", "amount"), [("-12,50", -12.5), ("(12,50)", -12.5), ("+12,50", 12.5)])
def test_an_empty_direction_beside_a_signed_amount_keeps_the_amounts_sign(raw: str, amount: float) -> None:
    text = _DIRECTION_CSV.format(header="Debit/Credit", debit="", credit="Bij").replace(";12,50;", f";{raw};")
    parsed = GenericCsvParser().parse(text)
    assert [t.amount for t in parsed.transactions] == [pytest.approx(amount), pytest.approx(2500.0)]
    assert parsed.skipped == []


async def test_the_one_step_route_refuses_an_empty_direction_as_the_dialog_does(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account(db_session, "acc_empty_direction")
    text = _DIRECTION_CSV.format(header="Debit/Credit", debit="", credit="Bij")
    body = (await _post_csv(client, "acc_empty_direction", text)).json()
    assert body["imported"] == 1
    assert body["errors"] == [{"row": 2, "message": UNKNOWN_DIRECTION_MESSAGE}]
    amounts = (
        await db_session.execute(
            select(Transaction.amount).where(Transaction.account_id == "acc_empty_direction")
        )
    ).scalars().all()
    assert amounts == [pytest.approx(2500.0)]


@pytest.mark.parametrize("raw", ["(-12,50)", "(+12,50)", "( -12,50 )"])
@pytest.mark.parametrize("dutch", [True, False])
def test_parentheses_and_a_sign_together_are_refused_as_ambiguous(raw: str, dutch: bool) -> None:
    """Parentheses say negative and so does a minus: "(-12,50)" read as +12,50, the two cancelling."""
    with pytest.raises(AmbiguousAmount):
        parse_statement_amount_exact(raw, dutch=dutch)


def test_an_ing_row_without_af_or_bij_is_skipped_with_a_sentence() -> None:
    text = _ING_CSV.replace('"BA","Af","109,90"', '"BA","","109,90"')
    parsed = IngCsvParser().parse(text)
    assert [t.amount for t in parsed.transactions] == [pytest.approx(2500.0)]
    assert parsed.skipped == [f"row 2: {UNKNOWN_DIRECTION_MESSAGE}"]
