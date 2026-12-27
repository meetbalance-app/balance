"""The statement readers read an amount's text into a `Decimal`, and hand on the float they did
(#1848, step 4 of plan #1811).

Every reader turned the text of an amount into a float with `float()`: the shared rule for CSV,
PDF, the Dutch statements, the one-step route and the pension file
(`bank_importers.parse_statement_amount`), CAMT.053 and MT940 (`statement_formats`), OFX and QFX
(`ofx_statement`), the receipt reader (`receipt_parser`) and SimpleFIN's balance
(`simplefin.read_amount`). Each now reads the text into a `Decimal` through the money core
(`decimal_from_text`, `decimal_from_json`) — or, for MT940, keeps the `Decimal` its library already
reads — and hands the code after it, which ADR-0003 still governs, one float through
`to_float_for_unconverted`.

Two proofs per reader. EXACT: on amounts no float holds exactly, the reader's `Decimal` equals the
text's value. PARITY: the float handed on is the one the reader handed on before; the tables below
were written by running the readers of the tree before #1848 on each input, and `repr` tells every
double apart (-0.0 from 0.0 included), so an equal `repr` is the same float, not a close one. A
refusal is the same refusal. What the old readers took and these refuse, on purpose, is listed
apart: `float()`'s own additions to a written number — an underscore between digits and the digits
of another script — which no statement writes, and which read "1_000" as a thousand.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import mt940.models
import pytest

from app.core.money import to_float_for_unconverted
from app.services import bank_importers, ofx_statement, receipt_parser, simplefin, statement_formats
from app.services.statement_formats import parse_camt053, parse_mt940
from tests.test_transactions_import import _CAMT053_SAMPLE, _MT940_SAMPLE

REFUSED = "refused"


def _outcome(read: Callable[[], object]) -> str:
    """The float's `repr`, or the name of the refusal's class. A reader that hands on a `Decimal`
    since #1852 is measured by the float its writer stores, through the one door."""
    try:
        value = read()
    except ValueError as refusal:
        return type(refusal).__name__
    if isinstance(value, Decimal):
        return repr(to_float_for_unconverted(value))
    return repr(value)


def _stored(value: object) -> str:
    """The `repr` of the float the writer stores of a row's amount, which is exact since #1852."""
    assert type(value) is Decimal
    return repr(to_float_for_unconverted(value))


# ── The shared rule: CSV, PDF, the Dutch statements, the one-step route, the pension file ────────

# raw → (Dutch statement, any other format), as the tree before #1848 read it.
STATEMENT = {
    "0.1": ("AmbiguousAmount", "0.1"),
    "0.2": ("AmbiguousAmount", "0.2"),
    "0.30": ("AmbiguousAmount", "0.3"),
    "1.005": ("1005.0", "AmbiguousAmount"),
    "2.675": ("2675.0", "AmbiguousAmount"),
    "1234567.89": ("AmbiguousAmount", "1234567.89"),
    "-0.01": ("AmbiguousAmount", "-0.01"),
    "99999999.99": ("AmbiguousAmount", "99999999.99"),
    "1.234,56": ("1234.56", "1234.56"),
    "1,234.56": ("1234.56", "1234.56"),
    "(12.30)": ("AmbiguousAmount", "-12.3"),
    "12.30-": ("AmbiguousAmount", "AmbiguousAmount"),
    "0,1": ("0.1", "0.1"),
    "0,2": ("0.2", "0.2"),
    "0,30": ("0.3", "0.3"),
    "1,005": ("1.005", "AmbiguousAmount"),
    "2,675": ("2.675", "AmbiguousAmount"),
    "1.234.567,89": ("1234567.89", "1234567.89"),
    "-0,01": ("-0.01", "-0.01"),
    "99.999.999,99": ("99999999.99", "99999999.99"),
    ",50": ("0.5", "0.5"),
    "-,50": ("-0.5", "-0.5"),
    "5,": ("5.0", "5.0"),
    "(12,30)": ("-12.3", "-12.3"),
    "12,30-": ("ValueError", "AmbiguousAmount"),
    "1.234": ("1234.0", "AmbiguousAmount"),
    "2.500,00": ("2500.0", "2500.0"),
    "109,90": ("109.9", "109.9"),
    "1,234": ("1.234", "AmbiguousAmount"),
    "12.50": ("AmbiguousAmount", "12.5"),
    "1.234.567": ("1234567.0", "1234567.0"),
    "12,345,678": ("AmbiguousAmount", "12345678.0"),
    "-1.234": ("-1234.0", "AmbiguousAmount"),
    "(12,50)": ("-12.5", "-12.5"),
    "€ 1.234,00": ("1234.0", "1234.0"),
    "2.50,0": ("250.0", "250.0"),
    "12.34,5": ("1234.5", "1234.5"),
    "EUR 12.50": ("AmbiguousAmount", "12.5"),
    "$1,234.56": ("1234.56", "1234.56"),
    "+12.50": ("AmbiguousAmount", "12.5"),
    "12.5": ("AmbiguousAmount", "12.5"),
    ".50": ("AmbiguousAmount", "0.5"),
    "5.": ("AmbiguousAmount", "5.0"),
    "-0": ("-0.0", "-0.0"),
    "0,00": ("0.0", "0.0"),
    "1e999": ("ValueError", "ValueError"),
    "9" * 400: ("ValueError", "ValueError"),
    "9" * 400 + ",00": ("ValueError", "ValueError"),
    "NaN": ("ValueError", "ValueError"),
    "inf": ("ValueError", "ValueError"),
    "": ("ValueError", "ValueError"),
    "  ": ("ValueError", "ValueError"),
    "1e5": ("100000.0", "100000.0"),
    "1.5E+05": ("AmbiguousAmount", "150000.0"),
    "12x": ("ValueError", "ValueError"),
    "--1": ("ValueError", "ValueError"),
}

# raw → (what the old reader took, Dutch and other): refused now in both.
STATEMENT_NARROWED = {"1_000": ("1000.0", "1000.0"), "١٢": ("12.0", "12.0")}


@pytest.mark.parametrize(
    ("raw", "dutch", "exact"),
    [
        ("0,1", True, "0.1"),
        ("0.1", False, "0.1"),
        ("0,30", True, "0.30"),
        ("1,005", True, "1.005"),
        ("2,675", True, "2.675"),
        ("2.675,00", True, "2675"),
        ("1.234.567,89", True, "1234567.89"),
        ("1234567.89", False, "1234567.89"),
        ("-0,01", True, "-0.01"),
        ("99.999.999,99", True, "99999999.99"),
        ("99999999.99", False, "99999999.99"),
        ("1.234,56", False, "1234.56"),
        ("1,234.56", False, "1234.56"),
        ("(12.30)", False, "-12.30"),
        ("(12,30)", True, "-12.30"),
        ("€ 1.234,00", True, "1234"),
        ("12345678901234567.89", False, "12345678901234567.89"),
    ],
)
def test_the_shared_rule_reads_the_amount_exactly(raw: str, dutch: bool, exact: str) -> None:
    value = bank_importers.parse_statement_amount_exact(raw, dutch=dutch)

    assert type(value) is Decimal
    assert value == Decimal(exact)


@pytest.mark.parametrize("raw", list(STATEMENT))
def test_the_shared_rule_hands_on_the_float_it_did(raw: str) -> None:
    for dutch, before in zip((True, False), STATEMENT[raw], strict=True):
        assert _outcome(lambda d=dutch: bank_importers.parse_statement_amount(raw, dutch=d)) == before


#: The three the float refuses and the exact rule reads: a float holds none of them.
PAST_A_FLOAT = {"1e999", "9" * 400, "9" * 400 + ",00"}


@pytest.mark.parametrize("raw", list(STATEMENT))
def test_the_exact_rule_reads_and_refuses_as_the_float_rule_did(raw: str) -> None:
    """The same refusals, and the same number where it reads one, but for a magnitude past a
    float: that refusal is the float's (`parse_statement_amount`), and #1849 sets the bound an
    exact path keeps."""
    for dutch, before in zip((True, False), STATEMENT[raw], strict=True):
        try:
            value = bank_importers.parse_statement_amount_exact(raw, dutch=dutch)
        except ValueError as refusal:
            assert type(refusal).__name__ == before
            continue
        assert type(value) is Decimal
        assert (raw in PAST_A_FLOAT and before == "ValueError") or repr(float(value)) == before


@pytest.mark.parametrize("raw", list(STATEMENT_NARROWED))
def test_the_shared_rule_refuses_what_only_pythons_float_read(raw: str) -> None:
    for dutch in (True, False):
        with pytest.raises(ValueError, match="^not a plain decimal amount$"):
            bank_importers.parse_statement_amount(raw, dutch=dutch)


def test_a_magnitude_past_a_float_is_refused_as_it_was_and_does_not_repeat_the_rule() -> None:
    with pytest.raises(ValueError, match=r"^amount out of range: '9{400},00'$"):
        bank_importers.parse_statement_amount("9" * 400 + ",00", dutch=True)


# ── CAMT.053 ─────────────────────────────────────────────────────────────────────────────────────

# The entry's amount → its row's float, or the first words of the sentence it was skipped with.
CAMT = {
    "0.1": "0.1",
    "0.2": "0.2",
    "0.30": "0.3",
    "1.005": "1.005",
    "2.675": "2.675",
    "1234567.89": "1234567.89",
    # Read as -0.01 until #1962: the mark gives the sign, so a minus beside it is refused.
    "-0.01": "The amount is negative, while the credit or debit mark gives the direction",
    "99999999.99": "99999999.99",
    "150.00": "150.0",
    "0,30": "0.3",
    ".5": "0.5",
    "5.": "5.0",
    "+12.00": "12.0",
    " 12.00 ": "12.0",
    "1e5": "100000.0",
    "NaN": "The amount is not a finite number",
    "inf": "The amount is not a finite number",
    "1e999": "The amount is not a finite number",
    "9" * 400: "The amount is not a finite number",
    "12x34": "The amount is not a number",
    "1.234,56": "The amount is not a number",
}
CAMT_NARROWED = {"1_000": "1000.0", "١٢": "12.0"}


def _camt_entry(raw: str) -> str:
    parsed, errors = parse_camt053(_CAMT053_SAMPLE.replace(">150.00<", f">{raw}<"))
    first = [row.amount for row in parsed.transactions if row.line_number == 1]
    return _stored(first[0]) if first else str(errors[0]["message"]).split(".")[0]


@pytest.mark.parametrize(
    ("raw", "exact"),
    [("0.1", "0.1"), ("0,30", "0.30"), ("1.005", "1.005"), ("2.675", "2.675"), (".5", "0.5"),
     ("1234567.89", "1234567.89"), ("-0.01", "-0.01"), ("99999999.99", "99999999.99")],
)
def test_a_camt053_amount_is_read_exactly(raw: str, exact: str) -> None:
    value = statement_formats._camt053_amount(raw)

    assert type(value) is Decimal
    assert value == Decimal(exact)


@pytest.mark.parametrize("raw", list(CAMT))
def test_a_camt053_entry_hands_on_the_float_it_did(raw: str) -> None:
    assert _camt_entry(raw) == CAMT[raw]


@pytest.mark.parametrize("raw", list(CAMT_NARROWED))
def test_a_camt053_amount_only_pythons_float_read_is_skipped_as_no_number(raw: str) -> None:
    assert _camt_entry(raw) == "The amount is not a number"


# ── MT940 ────────────────────────────────────────────────────────────────────────────────────────

# (the :61: amount, its mark) → the row's float; "skipped" where the reader skipped the entry.
MT940 = {
    **{(raw, mark): read for raw, marks in {
        "0,1": ("0.1", "-0.1", "-0.1", "0.1"),
        "0,2": ("0.2", "-0.2", "-0.2", "0.2"),
        "0,30": ("0.3", "-0.3", "-0.3", "0.3"),
        "2,67": ("2.67", "-2.67", "-2.67", "2.67"),
        "1234567,89": ("1234567.89", "-1234567.89", "-1234567.89", "1234567.89"),
        "0,01": ("0.01", "-0.01", "-0.01", "0.01"),
        "99999999,99": ("99999999.99", "-99999999.99", "-99999999.99", "99999999.99"),
        "150,00": ("150.0", "-150.0", "-150.0", "150.0"),
        "1,": ("1.0", "-1.0", "-1.0", "1.0"),
        "12": ("skipped",) * 4,
    }.items() for mark, read in zip(("C", "D", "RC", "RD"), marks, strict=True)},
}


@pytest.mark.parametrize(
    ("raw", "mark", "exact"),
    [("0,1", "C", "0.1"), ("0,30", "D", "-0.30"), ("2,67", "RC", "-2.67"), ("2,67", "RD", "2.67"),
     ("1234567,89", "C", "1234567.89"), ("99999999,99", "D", "-99999999.99")],
)
def test_an_mt940_amount_keeps_the_librarys_decimal(raw: str, mark: str, exact: str) -> None:
    amount = mt940.models.Amount(raw, mark, "EUR")

    value = statement_formats._mt940_amount(amount, mark)

    assert type(value) is Decimal
    assert value == Decimal(exact)


@pytest.mark.parametrize(("raw", "mark"), list(MT940))
def test_an_mt940_entry_hands_on_the_float_it_did(raw: str, mark: str) -> None:
    parsed, errors = parse_mt940(_MT940_SAMPLE.replace("C150,00", f"{mark}{raw}"))
    rows = [row.amount for row in parsed.transactions if row.line_number == 2]

    assert (_stored(rows[0]) if rows else ("skipped" if errors else "gone")) == MT940[(raw, mark)]


# ── OFX and QFX ──────────────────────────────────────────────────────────────────────────────────

# TRNAMT (and BALAMT) → the float, or the name of the sentence it was refused with.
OFX = {
    "0.1": "0.1",
    "0.2": "0.2",
    "0.30": "0.3",
    "1.005": "1.005",
    "2.675": "2.675",
    "1234567.89": "1234567.89",
    "-0.01": "-0.01",
    "99999999.99": "99999999.99",
    "-12,30": "-12.3",
    ".5": "0.5",
    "5.": "5.0",
    "+7": "7.0",
    "-0": "-0.0",
    "12": "12.0",
    "1,234": "_TWO_WAYS",
    "1.234,56": "_TWO_WAYS",
    "(12.30)": "_NOT_A_NUMBER",
    "12.30-": "_NOT_A_NUMBER",
    "NaN": "_NOT_A_NUMBER",
    "inf": "_NOT_A_NUMBER",
    "1e999": "_NOT_A_NUMBER",
    "9" * 400: "_NOT_FINITE",
    "": "_NO_AMOUNT",
}
OFX_NARROWED = {"١٢.5": "12.5"}
_OFX_SENTENCES = ("_NO_AMOUNT", "_NOT_A_NUMBER", "_TWO_WAYS", "_NOT_FINITE")


def _ofx_outcome(raw: str) -> str:
    try:
        return _stored(ofx_statement._amount(raw))
    except ValueError as refusal:
        return next(name for name in _OFX_SENTENCES if getattr(ofx_statement, name) == str(refusal))


@pytest.mark.parametrize(
    ("raw", "exact"),
    [("0.1", "0.1"), ("0.30", "0.30"), ("1.005", "1.005"), ("2.675", "2.675"), ("-12,30", "-12.30"),
     ("1234567.89", "1234567.89"), ("-0.01", "-0.01"), ("99999999.99", "99999999.99"), (".5", "0.5")],
)
def test_an_ofx_amount_is_read_exactly(raw: str, exact: str) -> None:
    value = ofx_statement._amount_exact(raw)

    assert type(value) is Decimal
    assert value == Decimal(exact)


@pytest.mark.parametrize("raw", list(OFX))
def test_an_ofx_amount_hands_on_the_float_it_did(raw: str) -> None:
    assert _ofx_outcome(raw) == OFX[raw]


@pytest.mark.parametrize("raw", list(OFX_NARROWED))
def test_an_ofx_amount_only_pythons_float_read_is_no_number(raw: str) -> None:
    assert _ofx_outcome(raw) == "_NOT_A_NUMBER"


# ── Receipts ─────────────────────────────────────────────────────────────────────────────────────

# An OCR token → the float, or None where the reader read no amount. "0.1" and "12,3" carry one
# decimal, which the receipt rule read as a thousands point until #1861 made it tens of cents.
RECEIPT = {
    "0.1": "0.1",
    "0,10": "0.1",
    "0.30": "0.3",
    "1,005": "1005.0",
    "2.675": "2675.0",
    "2,67": "2.67",
    "1234567,89": "1234567.89",
    "1.234.567,89": "1234567.89",
    "-0,01": "-0.01",
    "99999999.99": "99999999.99",
    "1.234,56": "1234.56",
    "1,234.56": "1234.56",
    "€ 12,30": "12.3",
    "$12.30": "12.3",
    "-12,30": "-12.3",
    "12": "12.0",
    "1 234,56": "1234.56",
    "-0": "-0.0",
    "EUR 3,78": "3.78",
    "12,3": "12.3",
}
RECEIPT_NARROWED = {"١٢,٣٤": "12.34"}


@pytest.mark.parametrize(
    ("token", "exact"),
    [("0,10", "0.10"), ("0.30", "0.30"), ("2,67", "2.67"), ("1234567,89", "1234567.89"),
     ("-0,01", "-0.01"), ("99999999.99", "99999999.99"), ("€ 12,30", "12.30"), ("1.234,56", "1234.56")],
)
def test_a_receipt_amount_is_read_exactly(token: str, exact: str) -> None:
    value = receipt_parser._parse_amount_token_exact(token)

    assert type(value) is Decimal
    assert value == Decimal(exact)


@pytest.mark.parametrize("token", list(RECEIPT))
def test_a_receipt_amount_hands_on_the_float_it_did(token: str) -> None:
    value = receipt_parser._parse_amount_token_exact(token)

    assert value is not None
    assert repr(to_float_for_unconverted(value)) == RECEIPT[token]


def test_a_receipt_figure_past_a_float_is_no_candidate_as_it_was() -> None:
    """The token was an infinity, which the million-euro cap dropped; it is no candidate now
    before the cap. The receipt reads as it did."""
    parsed = receipt_parser.parse_receipt_text(
        "BAKKERIJ\nTOTAAL " + "9" * 400 + ",00\nTOTAAL EUR 3,78\nPIN 3,78\n"
    )

    huge = receipt_parser._parse_amount_token_exact("9" * 400)
    assert huge is not None
    assert receipt_parser._candidate_value(huge) is None
    assert type(parsed.amount) is Decimal
    assert parsed.amount == Decimal("3.78")
    assert parsed.amount_candidates == [Decimal("3.78")]
    assert [(c.amount, c.score) for c in parsed.amount_ranked_candidates] == [
        (Decimal("3.78"), 10),
        (Decimal("3.78"), 3),
    ]


@pytest.mark.parametrize("token", list(RECEIPT_NARROWED))
def test_a_receipt_amount_only_pythons_float_read_is_no_amount(token: str) -> None:
    assert receipt_parser._parse_amount_token_exact(token) is None


# ── SimpleFIN's balance ──────────────────────────────────────────────────────────────────────────

# What the bridge sent (a string, as the protocol writes it; a number, as a bridge may) → the float,
# or None where the reader read no amount.
SIMPLEFIN: list[tuple[object, str]] = [
    ("0.1", "0.1"),
    ("0.2", "0.2"),
    ("0.30", "0.3"),
    ("1.005", "1.005"),
    ("2.675", "2.675"),
    ("1234567.89", "1234567.89"),
    ("-0.01", "-0.01"),
    ("99999999.99", "99999999.99"),
    ("-33293.43", "-33293.43"),
    (" 12.50 ", "12.5"),
    (".5", "0.5"),
    ("5.", "5.0"),
    ("+7", "7.0"),
    ("-0", "-0.0"),
    ("1,234.56", "None"),
    ("12.30-", "None"),
    ("abc", "None"),
    ("nan", "None"),
    ("inf", "None"),
    ("1e999", "None"),
    ("1e5", "100000.0"),
    (12, "12.0"),
    (-7, "-7.0"),
    (0.1, "0.1"),
    (12.5, "12.5"),
    (1e16, "1e+16"),
    (float("nan"), "None"),
    (True, "None"),
    (None, "None"),
]


@pytest.mark.parametrize(
    ("value", "exact"),
    [("0.1", "0.1"), ("0.30", "0.30"), ("1.005", "1.005"), ("2.675", "2.675"), ("-0.01", "-0.01"),
     ("1234567.89", "1234567.89"), ("99999999.99", "99999999.99"), ("-33293.43", "-33293.43"),
     (0.1, "0.1")],
)
def test_a_simplefin_amount_is_read_exactly(value: object, exact: str) -> None:
    read = simplefin.read_amount_exact(value)

    assert type(read) is Decimal
    assert read == Decimal(exact)


@pytest.mark.parametrize(("value", "before"), SIMPLEFIN)
def test_a_simplefin_amount_hands_on_the_float_it_did(value: object, before: str) -> None:
    assert repr(simplefin.read_amount(value)) == before


def test_a_simplefin_amount_only_pythons_float_read_is_no_amount() -> None:
    assert simplefin.read_amount("1_000") is None
    assert simplefin.read_amount_exact("1_000") is None
