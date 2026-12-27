"""One amount rule for every importer, and "1.234" is never guessed (#1348).

The owner's ruling of 24 September 2026: in a Dutch statement a point is a thousands separator, so
"1.234" is 1234; where the format is not known, an amount that reads two ways is refused with a
sentence, never chosen silently. Before this, "1.234" was 1.234 in all three places that parse an
amount — a thousand euros imported as one euro twenty-three — and the three kept their own copies
of the rule.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.api.v1.endpoints.transactions import _parse_import_amount
from app.services.bank_importers import (
    AMBIGUOUS_AMOUNT_MESSAGE,
    AmbiguousAmount,
    BankImporterFactory,
    parse_generic_amount,
    parse_statement_amount,
)

REFUSED = "refused"


@pytest.mark.parametrize(
    ("raw", "dutch", "other"),
    [
        ("1.234", 1234.0, REFUSED),
        ("1.234,56", 1234.56, 1234.56),
        ("2.500,00", 2500.0, 2500.0),
        ("109,90", 109.9, 109.9),
        ("1,234", 1.234, REFUSED),
        ("12.50", REFUSED, 12.5),
        ("1.234.567", 1234567.0, 1234567.0),
        ("12,345,678", REFUSED, 12345678.0),
        ("1,234.56", 1234.56, 1234.56),
        ("-1.234", -1234.0, REFUSED),
        ("(12,50)", -12.5, -12.5),
        ("€ 1.234,00", 1234.0, 1234.0),
    ],
)
def test_the_rule(raw: str, dutch: float | str, other: float | str) -> None:
    for is_dutch, expected in ((True, dutch), (False, other)):
        if expected == REFUSED:
            with pytest.raises(AmbiguousAmount):
                parse_statement_amount(raw, dutch=is_dutch)
        else:
            assert parse_statement_amount(raw, dutch=is_dutch) == Decimal(str(expected))


def test_the_other_two_routes_are_the_same_rule() -> None:
    for raw in ("1.234", "1,234"):
        with pytest.raises(AmbiguousAmount):
            parse_generic_amount(raw)
        with pytest.raises(AmbiguousAmount):
            _parse_import_amount(raw)
    assert _parse_import_amount("12.50") == parse_generic_amount("12.50") == pytest.approx(12.5)


_ING = (
    '"Datum","Naam / Omschrijving","Rekening","Tegenrekening","Code","Af Bij","Bedrag (EUR)","Mutatiesoort","Mededelingen"\n'
    '"20230328","Aannemer","NL20INGB0001234567","","OV","Af","1.234","Overschrijving",""\n'
)


def test_an_ing_statement_reads_a_point_as_thousands() -> None:
    parsed = BankImporterFactory().parse_text(_ING)
    assert [t.amount for t in parsed.transactions] == [pytest.approx(-1234.0)]


def test_another_banks_csv_refuses_the_row_with_the_sentence() -> None:
    csv_text = "date,amount,description\n2023-03-28,1.234,Builder\n2023-03-29,12.50,Shop\n"
    parsed = BankImporterFactory().parse_text(csv_text)
    assert [t.amount for t in parsed.transactions] == [pytest.approx(12.5)]
    assert parsed.skipped == [f"row 2: {AMBIGUOUS_AMOUNT_MESSAGE}"]
