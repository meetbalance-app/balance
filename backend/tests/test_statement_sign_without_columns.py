"""A statement's text without its columns signs no amount by where its line ends (#1619).

The ABN AMRO text reader finds the credit column from the "Boekdatum … Bedrag bij (credit)"
header and reads a row whose line reaches that column as money in. That holds for
`pdftotext -layout`, which sets the labels and the amounts out by position. OCR and the dialog's
paste box put one space between words, in the header and in the rows alike, so where a line ended
said only how long its words were: a salary of 2.500,00 on a short line was booked as money out and
a direct debit of 45,00 on a long one as money in, both at full certainty and without a word. The
column decides under a header set out in columns only; elsewhere the statement's own marker
("AF", "BIJ") signs a row, and a row without one says that its sign was guessed. The rows are
made up.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.services.bank_importers import AbnAmroTextParser

_HEADER = "Rekeningafschrift\nX ABN-AMRO\nDatum afschrift 31-03-2026\n"
# The column header as OCR and the paste box give it: one space between the labels.
_ONE_SPACED = "Boekdatum Omschrijving Bedrag af (debet) Bedrag bij (credit)\n"
# The issue's two bookings, one space between words: the salary's line ends before the header's
# credit column starts, the direct debit's after it.
_ONE_LINE_EACH = (
    "25-03 SEPA Overboeking Salaris 2.500,00\n"
    "20-03 SEPA Incasso algemeen doorlopend Energie 45,00\n"
)
# The same two as OCR splits a scan: the date, the kind and the amount each on a line of its own.
_SPLIT = (
    "25-03\nSEPA Overboeking Salaris\n2.500,00\n"
    "20-03\nSEPA Incasso algemeen doorlopend Energie\n45,00\n"
)


@pytest.mark.parametrize("rows", [_ONE_LINE_EACH, _SPLIT], ids=["one-line-each", "split-by-ocr"])
def test_under_a_header_without_columns_a_row_says_its_sign_was_guessed(rows: str) -> None:
    """On one line each, the salary was 2.500,00 out and the direct debit 45,00 in; split as OCR
    prints them, every amount's line is short and both were out. Neither row said a word."""
    parsed = AbnAmroTextParser().parse(_HEADER + _ONE_SPACED + rows)

    assert [tx.amount for tx in parsed.transactions] == [
        pytest.approx(2500.0),
        pytest.approx(-45.0),
    ]
    for tx in parsed.transactions:
        assert "sign_inferred_from_description" in tx.evidence.warnings
        assert tx.evidence.field_confidence.sign == pytest.approx(0.75)


def test_the_statements_own_marker_signs_a_row_whatever_the_length_of_its_line() -> None:
    """The direct debit's line reached the header's credit column, and the column beat its "AF"."""
    rows = (
        "25-03 SEPA Overboeking Salaris 2.500,00 BIJ\n"
        "20-03 SEPA Incasso algemeen doorlopend Energie 45,00 AF\n"
    )
    parsed = AbnAmroTextParser().parse(_HEADER + _ONE_SPACED + rows)

    assert [tx.amount for tx in parsed.transactions] == [
        pytest.approx(2500.0),
        pytest.approx(-45.0),
    ]
    for tx in parsed.transactions:
        assert tx.evidence.warnings == []


def test_a_row_that_names_no_direction_is_money_in_and_says_so() -> None:
    """No marker and no debit in the description: money in, as before, and no longer in silence."""
    (tx,) = AbnAmroTextParser().parse(_HEADER + "25-03 SEPA Overboeking 500,00\n").transactions

    assert tx.amount == pytest.approx(500.0)
    assert tx.evidence.warnings == ["sign_inferred_from_description"]


def test_a_header_set_out_in_columns_still_signs_by_the_column() -> None:
    """What `pdftotext -layout` prints: the labels over their columns, each amount under its own.
    The column decides at full certainty, as it did."""
    text = _HEADER + (
        "Boekdatum  Omschrijving                 Bedrag af (debet)  Bedrag bij (credit)\n"
        "25-03 SEPA Overboeking Salaris                                        2.500,00\n"
        "20-03 SEPA Incasso                                  45,00\n"
    )
    parsed = AbnAmroTextParser().parse(text)

    assert [tx.amount for tx in parsed.transactions] == [
        pytest.approx(2500.0),
        pytest.approx(-45.0),
    ]
    for tx in parsed.transactions:
        assert tx.evidence.warnings == []
        assert tx.evidence.field_confidence.sign == pytest.approx(1.0)


async def test_pasted_rows_reach_the_dialog_with_their_sign_to_check(client: AsyncClient) -> None:
    """The route passes the code on, and the dialog names the field to check by it: "in or out"."""
    text = _HEADER + _ONE_SPACED + _ONE_LINE_EACH
    response = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("Pasted rows", text.encode("utf-8"), "text/plain")},
    )

    assert response.status_code == 200, response.text
    rows = response.json()["rows"]
    assert [row["amount"] for row in rows] == [pytest.approx(2500.0), pytest.approx(-45.0)]
    assert all("sign_inferred_from_description" in row["warnings"] for row in rows)
