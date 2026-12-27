"""The import readers hand on the exact amount, and the float is made once, at the writer (#1852).

The rows a statement parses to, their totals and balances, and a receipt's amount and candidates
are `Decimal`s since #1852. The ledger's column is still `Float` (ADR-0003 until it is converted),
so the float is made where the exact amount meets it, through `to_float_for_unconverted`, and what
is stored, keyed and matched on must be bit for bit what it was when the reader made the float of
the text itself. `float.hex` tells every double apart (-0.0 from 0.0 included), so an equal `hex` is
the same float, not a close one.
"""

from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import to_float_for_unconverted
from app.models.transaction_attachment import AttachmentOcrStatus
from app.services import receipt_ocr, receipt_parser
from app.services.bank_importers import (
    BankStatementTransaction,
    parse_statement_amount,
    within_float_range,
)
from app.services.source_line import key_amount_text
from app.services.statement_formats import import_txn_id, statement_rows_to_transactions
from tests.test_receipt_match_reads_currency_and_sign import _read as _read_receipt

# Amounts whose float is not the figure, half-cent edges, a sign, a zero with a sign, a large one.
TEXTS = [
    "0.1", "0.2", "0.30", "1.005", "1.015", "2.675", "-0.01", "-0.00", "0", "12.345", "-12.355",
    "1234567.89", "99999999.99", "0.125", "-0.125", "1e3", "123456789012345678.91",
]


@pytest.mark.parametrize("text", TEXTS)
def test_the_writer_stores_the_float_the_text_read_as(text: str) -> None:
    row = BankStatementTransaction(
        line_number=1,
        booking_date=date(2026, 3, 2),
        description_raw="Grocer",
        merchant_clean="Grocer",
        amount=Decimal(text),
        raw_line=f"2026-03-02;Grocer;{text}",
    )

    (stored,) = statement_rows_to_transactions([row], "acc-1")

    assert type(stored.amount) is float
    assert stored.amount.hex() == float(text).hex()


@pytest.mark.parametrize("text", TEXTS)
def test_a_key_writes_the_amount_as_its_float_did(text: str) -> None:
    """"1.015" is 1.01 as a float writes it and 1.02 as the exact figure would round: every key and
    id made so far was made of the float, so a re-imported line keeps its key."""
    assert key_amount_text(Decimal(text)) == f"{float(text):.2f}"


def test_one_point_zero_one_five_keys_as_the_float_did() -> None:
    assert key_amount_text(Decimal("1.015")) == "1.01"
    assert f"{Decimal('1.015'):.2f}" == "1.02"


def test_an_imported_rows_id_is_the_one_its_float_made() -> None:
    raw = "|".join(["acc-1", "2026-03-02", "1.01", "", "grocer", "card payment"])
    before = "imp_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    now = import_txn_id("acc-1", date(2026, 3, 2), Decimal("1.015"), None, " Grocer", "Card payment ")

    assert now == before


def test_a_statement_row_amount_is_exact() -> None:
    value = parse_statement_amount("1.234,56", dutch=True)

    assert type(value) is Decimal
    assert value == Decimal("1234.56")


def test_a_negative_zero_stays_a_negative_zero_at_the_writer() -> None:
    value = parse_statement_amount("-0,00", dutch=True)

    assert to_float_for_unconverted(value).hex() == float("-0.00").hex() == "-0x0.0p+0"


# The largest magnitude a float holds rounds down; from the half-way point to infinity it rounds up.
# Built from integers and negated with `copy_negate`: Decimal arithmetic rounds to 28 digits.
_LIMIT = Decimal(2**1024 - 2**970)
_BELOW = Decimal(2**1024 - 2**970 - 1)


@pytest.mark.parametrize("amount", [_BELOW, _BELOW.copy_negate(), Decimal("1e308")])
def test_the_range_check_passes_what_the_writer_takes(amount: Decimal) -> None:
    # The 309 digits below the limit come back as their float's text (past `_EXACT_DIGITS`).
    assert to_float_for_unconverted(within_float_range(amount)) == float(amount)
    assert to_float_for_unconverted(amount) == float(amount)


@pytest.mark.parametrize("text", ["1E-999999999", "-1E-999999999", "1e-401", "-9.9E-401", "-0E-999999999"])
def test_a_magnitude_below_the_least_float_comes_back_as_the_zero_its_float_was(text: str) -> None:
    # The exact read of the amount as it was builds a power of ten with as many digits as its
    # exponent; the zero it comes back as reads at once, and stores the float its text made.
    value = within_float_range(Decimal(text))

    assert value == 0
    assert value.adjusted() == 0
    assert to_float_for_unconverted(value).hex() == float(text).hex()


@pytest.mark.parametrize(
    "text",
    ["1." + "1" * 1_000_000, "-9." + "9" * 300_000, "0.1" + "0" * 200_000 + "1", "1" + "0" * 41],
)
def test_a_coefficient_past_forty_digits_comes_back_as_the_float_its_text_made(text: str) -> None:
    # Kept exact, a million digits reached the rounding that grows with their square and held the
    # backend for most of a minute; the shortest text of the float is what was stored before.
    value = within_float_range(Decimal(text))

    assert len(value.as_tuple().digits) <= 17
    assert to_float_for_unconverted(value).hex() == float(text).hex()


def test_forty_digits_stay_exact() -> None:
    amount = Decimal("1234567890123456789012345678.901234567890")

    assert within_float_range(amount) is amount


@pytest.mark.parametrize("text", ["1e-400", "4.9e-324", "-1e-300"])
def test_a_magnitude_a_float_still_holds_passes_as_it_is(text: str) -> None:
    amount = Decimal(text)

    assert within_float_range(amount) is amount
    assert to_float_for_unconverted(amount).hex() == float(text).hex()


@pytest.mark.parametrize("amount", [_LIMIT, _LIMIT.copy_negate(), Decimal("1e309"), Decimal("Infinity"), Decimal("NaN")])
def test_the_range_check_refuses_what_the_writer_would(amount: Decimal) -> None:
    with pytest.raises(ValueError):
        within_float_range(amount)
    with pytest.raises(ValueError):
        to_float_for_unconverted(amount)


# A receipt token printed with three decimals ("1.234,567" reads as 1234.567) went onto the cent
# grid as `round(float, 2)`; it is put there from the same float, so it lands on the same cent.
@pytest.mark.parametrize("token", ["1.234,567", "2.345,675", "1,234.565", "9.999,995", "0.000,005"])
def test_a_three_decimal_receipt_figure_lands_on_the_cent_it_did(token: str) -> None:
    exact = receipt_parser._parse_amount_token_exact(token)
    assert exact is not None

    value = receipt_parser._candidate_value(exact)

    assert value is not None
    assert type(value) is Decimal
    assert to_float_for_unconverted(value).hex() == round(abs(to_float_for_unconverted(exact)), 2).hex()


def test_a_receipt_amount_is_exact_and_stored_as_its_float() -> None:
    parsed = receipt_parser.parse_receipt_text("BAKKERIJ\nTOTAAL EUR 12,30\nPIN 12,30\n")

    assert parsed.amount == Decimal("12.30")
    assert type(parsed.amount) is Decimal
    assert to_float_for_unconverted(parsed.amount).hex() == float("12.30").hex()


def _old_candidate(token: str) -> float | None:
    """What a receipt token ranked as before #1852: its float on the cent, refused past the cap."""
    value = round(abs(float(token.replace(".", "").replace(",", "."))), 2)
    return None if value > 1_000_000 else value


# The million cap meets the third decimal: a token just past the cap that rounds back under it is
# kept on the cent, one that rounds onto or past the next cent is refused, as the float did.
@pytest.mark.parametrize(
    "token",
    ["999.999,995", "1.000.000,004", "1.000.000,005", "1.000.000,0051", "1.999.999,999", "2.000.000,001"],
)
def test_the_million_cap_keeps_and_refuses_what_the_float_did(token: str) -> None:
    exact = receipt_parser._parse_amount_token_exact(token)
    assert exact is not None

    value = receipt_parser._candidate_value(exact)
    old = _old_candidate(token)

    if old is None:
        assert value is None
    else:
        assert value is not None
        assert to_float_for_unconverted(value).hex() == old.hex()


_RECEIPT = "WINKEL\nTOTAAL EUR 2.345,675\n"


def test_the_ranked_candidates_are_stored_as_the_floats_they_were() -> None:
    parsed = receipt_parser.parse_receipt_text("WINKEL\nTOTAAL EUR 2.345,675\nCONTANT 2.400,00\n")

    stored = receipt_ocr._serialize_amount_debug_candidates(parsed)

    assert all(type(entry["amount"]) is float for entry in stored)
    assert [float(entry["amount"]).hex() for entry in stored] == [
        float("2400.00").hex(),
        round(float("2345.675"), 2).hex(),
    ]


async def test_the_ocr_task_stores_the_receipt_amount_as_its_float(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The task swallows any error into a log line, so a writer that refused the amount would leave
    # the receipt in `processing` with nothing stored: the status is part of the pin.
    attachment = await _read_receipt(db_session, tmp_path, monkeypatch, "winkel.png", _RECEIPT)

    assert attachment.ocr_status == AttachmentOcrStatus.unmatched
    assert type(attachment.extracted_amount) is float
    assert attachment.extracted_amount.hex() == round(float("2345.675"), 2).hex()
    assert attachment.ocr_amount_candidates
    assert all(type(entry["amount"]) is float for entry in attachment.ocr_amount_candidates)
