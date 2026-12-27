from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.services import receipt_parser
from app.services.receipt_parser import (
    extract_amount_candidates,
    extract_date_candidates,
    parse_receipt_text,
)


def test_extract_amount_candidates_parses_european_formats() -> None:
    text = """
    Subtotaal: EUR 1.234,56
    BTW: 12,50
    Totaal: € 1.247,06
    """

    amounts = extract_amount_candidates(text)

    assert Decimal("1234.56") in amounts
    assert Decimal("12.50") in amounts
    assert Decimal("1247.06") in amounts


def test_extract_amount_candidates_parses_us_formats() -> None:
    text = """
    Subtotal: $1,234.56
    Tax: 12.50
    Total due: 1,247.06
    """

    amounts = extract_amount_candidates(text)

    assert Decimal("1234.56") in amounts
    assert Decimal("12.50") in amounts
    assert Decimal("1247.06") in amounts


def test_extract_date_candidates_supports_required_formats() -> None:
    text = """
    DATE: 07-06-2026
    Paid: 08/06/26
    Export: 2026-06-09
    """

    dates = extract_date_candidates(text)

    assert date(2026, 6, 7) in dates
    assert date(2026, 6, 8) in dates
    assert date(2026, 6, 9) in dates


def test_parse_receipt_text_prefers_total_line_and_latest_date() -> None:
    text = """
    05/06/26
    Subtotal 12,50
    Total 15,75
    2026-06-07
    """

    parsed = parse_receipt_text(text)

    assert parsed.amount == 15.75
    assert parsed.date == date(2026, 6, 7)


def test_parse_receipt_text_prefers_decimal_amount_over_integer_noise() -> None:
    text = """
    BONNUMMER 202
    Totaal 202
    PIN 8,99
    """

    parsed = parse_receipt_text(text)

    assert parsed.amount == Decimal("8.99")


def test_parse_receipt_text_keeps_integer_total_when_no_decimal_exists() -> None:
    text = """
    TOTAL 202
    """

    parsed = parse_receipt_text(text)

    assert parsed.amount == 202.0


def test_parse_receipt_text_returns_ranked_amount_candidates() -> None:
    text = """
    BONNUMMER 202
    Totaal 202
    PIN 8,99
    """

    parsed = parse_receipt_text(text)

    assert len(parsed.amount_ranked_candidates) >= 2
    assert parsed.amount_ranked_candidates[0].amount == Decimal("8.99")
    assert parsed.amount_ranked_candidates[0].score > parsed.amount_ranked_candidates[-1].score


# #1861: a separator followed by three digits groups thousands; one followed by one or two digits
# is the decimal mark. The token is what the amount is read from, the line what the reader sees.
_ONE_LINE_READS = [
    ("0.1", "0.1", [Decimal("0.1")]),
    ("12,3", "12.3", [Decimal("12.3")]),
    ("1.234", "1234", [Decimal("1234")]),
    ("1.234,5", "1234.5", [Decimal("1234.5")]),
    ("12,30", "12.30", [Decimal("12.30")]),
]


@pytest.mark.parametrize(("token", "exact", "_candidates"), _ONE_LINE_READS)
def test_a_receipt_token_with_one_decimal_is_tens_of_cents(
    token: str, exact: str, _candidates: list[Decimal]
) -> None:
    assert receipt_parser._parse_amount_token_exact(token) == Decimal(exact)


@pytest.mark.parametrize(("line", "_exact", "candidates"), _ONE_LINE_READS)
def test_a_receipt_line_with_one_decimal_is_one_candidate(
    line: str, _exact: str, candidates: list[Decimal]
) -> None:
    assert extract_amount_candidates(line) == candidates
    assert extract_amount_candidates(f"Totaal EUR {line}") == candidates
