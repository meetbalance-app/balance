"""The import readers, fed what nobody picks by hand (#1696).

Every statement a reader uploads goes through a reader this app wrote, and the tests fed those
readers only files chosen by hand: an XXE, an empty file, a header alone
(`test_transactions_import.py`, block T4) and `:61:@@@garbage@@@`
(`test_mt940_entry_amount_guard.py`). What nobody thinks of by hand passed nowhere: a line cut
short, a second BOM, a NUL byte inside a description, an amount with three separators. Here
Hypothesis starts from a valid statement per reader and mangles it — a line dropped or doubled, a
field cut short or replaced, an amount replaced, characters replaced, a BOM, CR, LF and CRLF mixed,
NUL bytes, a DTD, another encoding — and sends loose random bytes besides.

THE CONTRACT. A reader hands back rows, or refuses the file with its own `ValueError` (or a
subclass of its own), never another exception, and no row carries an amount that is not a finite
number. A route answers 2xx or 4xx, never 5xx. A round trip holds the readers to what they read: a
statement generated here, written as CAMT.053, MT940, ING CSV, OFX 1.x and OFX 2.x, comes back as
the same rows — the count, the dates, the signs, and each amount exactly (the readers hand on a
`Decimal` since #1852). The OFX reader (#1796) joined the set with its three samples.

THE DRAW. The gate draws the same examples on every run (`derandomize`), so a red here is the code
and never the dice. The nightly profile (`conftest.py`) draws afresh, and every count below is a
share of the loaded profile's, as `test_property_money.py` takes its two fifths: ten times the
examples at night. Each example has a deadline far above its measured time, so a reader that
backtracks on some input fails here rather than slowing the run.

A NEW FIND IS NOT REPAIRED HERE. It becomes an issue of its own; a fixed example of it waits under
`xfail(strict=True)`, and the fuzz test steps around exactly that case (`assume`) until the repair
removes both.
"""
from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import math
import re
import time
from collections.abc import AsyncGenerator, Callable, Iterator
from datetime import date, timedelta
from decimal import Decimal
from xml.sax.saxutils import escape

import pytest
from httpx import ASGITransport, AsyncClient
from hypothesis import example, given, settings
from hypothesis import strategies as st
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 — importing registers every table on Base.metadata
from app.api.deps import get_db, get_overlay_db
from app.core.timezone import today_local
from app.main import app as api
from app.models.account import Account
from app.models.investment import Investment
from app.services.bank_importers import (
    CSV_UNREADABLE_MESSAGE,
    AbnAmroTextParser,
    BankImporterFactory,
    GenericCsvParser,
    IcsCardTextParser,
    IngCsvParser,
    ParsedBankStatement,
    parse_generic_amount,
    parse_generic_date,
    parse_statement_amount,
)
from app.services.ofx_statement import OfxParser, parse_ofx
from app.services.receipt_parser import parse_receipt_text
from app.services.statement_formats import parse_camt053, parse_mt940
from app.services.statement_text import decode_statement
from tests.schema_template import create_schema
from tests.test_bank_importers import (
    _ABN_INLINE_TEXT_SAMPLE,
    _ABN_PDF_OCR_SPLIT_SAMPLE,
    _ABN_REAL_PDF_TEXT_SAMPLE,
    _ING_CSV,
)
from tests.test_ics_card_statement_through_the_dialog import _STATEMENT as _ICS_STATEMENT
from tests.test_ofx_statement_through_the_dialog import OFX1_BANK, OFX2_CARD, QFX
from tests.test_transactions_import import _CAMT053_SAMPLE, _MT940_SAMPLE

# ── Three small files that answered 500 (#1750) ──────────────────────────────────────────────
# A CAMT.053 whose XML declaration names an encoding that does not exist (`LookupError` from the
# XML parser), and a bare carriage return inside an unquoted field of an ING CSV and of another
# bank's CSV (`csv.Error`, for the second already while the factory asks whether it matches).
_CAMT053_UNKNOWN_ENCODING = (
    b'<?xml version="1.0" encoding="UZF-8"?>\n'
    b'<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>'
    b"<Acct><Ccy>EUR</Ccy></Acct></Stmt></BkToCstmrStmt></Document>\n"
)
_ING_CSV_BARE_CR = (
    b'"Datum";"Naam / Omschrijving";"Rekening";"Tegenrekening";"Code";"Af Bij";"Bedrag (EUR)";'
    b'"Mutatiesoort";"Mededelingen"\n'
    b"20260501;Coffee\rShop;NL01INGB0001234567;;BA;Af;12,34;Betaalautomaat;Pasvolgnr 001\n"
)
_GENERIC_CSV_BARE_CR = b"date,amount,description\n2026-05-01,-12.34,Coffee\rShop\n"

_ENCODING_SENTENCE = "names a character encoding"
_CSV_SENTENCE = "could not be read as CSV"


@pytest.mark.parametrize(
    ("read", "raw", "sentence"),
    [
        pytest.param(parse_camt053, _CAMT053_UNKNOWN_ENCODING, _ENCODING_SENTENCE, id="camt053"),
        pytest.param(IngCsvParser().parse, _ING_CSV_BARE_CR, _CSV_SENTENCE, id="ing-csv"),
        pytest.param(GenericCsvParser.matches, _GENERIC_CSV_BARE_CR, _CSV_SENTENCE, id="csv-match"),
        pytest.param(GenericCsvParser().parse, _GENERIC_CSV_BARE_CR, _CSV_SENTENCE, id="csv-parse"),
    ],
)
def test_the_three_files_of_1750_are_a_readers_refusal(read, raw: bytes, sentence: str) -> None:
    """Each reader refuses the file with a `ValueError` and a sentence, not its library's error."""
    with pytest.raises(ValueError, match=sentence):
        read(decode_statement(raw))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filename", "raw", "sentence"),
    [
        pytest.param("statement.xml", _CAMT053_UNKNOWN_ENCODING, _ENCODING_SENTENCE, id="camt053"),
        pytest.param("ing.csv", _ING_CSV_BARE_CR, _CSV_SENTENCE, id="ing-csv"),
        pytest.param("bank.csv", _GENERIC_CSV_BARE_CR, _CSV_SENTENCE, id="csv"),
    ],
)
async def test_the_three_files_of_1750_are_refused_by_both_routes(
    client: AsyncClient, filename: str, raw: bytes, sentence: str
) -> None:
    """The dialog's check and the preview both answer 422 with the reader's sentence.

    The preview said "0 entries" for a CAMT.053 it could not read; it refuses it now, as the next
    step does.
    """
    upload = {"file": (filename, raw, "application/octet-stream")}

    preflight = await client.post("/api/v1/transactions/import/bank/preflight", files=upload)
    assert preflight.status_code == 422, preflight.text
    assert sentence in preflight.json()["detail"]

    preview = await client.post("/api/v1/transactions/import/preview", files=upload)
    assert preview.status_code == 422, preview.text
    assert sentence in preview.json()["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "raw",
    [
        pytest.param(_ING_CSV_BARE_CR, id="ing-csv"),
        pytest.param(_GENERIC_CSV_BARE_CR, id="csv"),
    ],
)
async def test_the_one_step_import_refuses_a_bare_cr_with_the_1750_sentence(
    client: AsyncClient, db_session: AsyncSession, raw: bytes
) -> None:
    """`POST /transactions/import` reads a CSV's rows itself, and answered 500 on the file the two
    routes above refuse (#1775, point 4)."""
    db_session.add(
        Account(
            id="acc_1775_csv", iban="NL02ABNA0000017750", name="Current", balance=0.0,
            currency="EUR", is_active=True,
        )
    )
    await db_session.commit()

    response = await client.post(
        "/api/v1/transactions/import",
        data={"account_id": "acc_1775_csv"},
        files={"file": ("statement.csv", raw, "text/csv")},
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == CSV_UNREADABLE_MESSAGE


# ── The draw ─────────────────────────────────────────────────────────────────────────────────
_PROFILE_EXAMPLES = settings.default.max_examples  # 100 on the default profile, 1000 on nightly
_FIXED_DRAW = settings.get_current_profile_name() != "nightly"


def _budget(share: int, deadline_ms: int) -> settings:
    """1/`share` of the profile's examples, each within `deadline_ms`, drawn as the profile says."""
    return settings(
        max_examples=max(_PROFILE_EXAMPLES // share, 1),
        deadline=timedelta(milliseconds=deadline_ms),
        derandomize=_FIXED_DRAW,
    )


# ── Valid statements to start from, one or more per reader ───────────────────────────────────
_GENERIC_CSVS = (
    'Datum,Bedrag,Omschrijving\n15-05-2026,-12.50,Coffee beans\n16-05-2026,"1.000,00",Salary\n',
    "IBAN/BBAN;Munt;Datum;Bedrag;Naam tegenpartij;Omschrijving\n"
    "NL11RABO0123456789;EUR;2026-05-15;-12,50;Coffee Shop;Coffee beans\n"
    "NL11RABO0123456789;EUR;2026-05-16;+2500,00;Employer BV;Salary May\n",
)
_UPO_CSV = (
    "datum,opgebouwd_kapitaal,verwachte_uitkering_per_maand\n"
    "2024-01-01,45000.00,1200.00\n2025-01-01,47000.00,1250.00\n"
)
_RECEIPT = (
    "BAKKERIJ DE KORENAAR\nDatum: 27-09-2026 14:02\nBrood 2,49\nKrentenbollen 1,29\n"
    "TOTAAL EUR 3,78\nPIN 3,78\n"
)
_STATEMENTS = (
    _CAMT053_SAMPLE,
    _MT940_SAMPLE,
    _ING_CSV,
    *_GENERIC_CSVS,
    _ABN_INLINE_TEXT_SAMPLE,
    _ABN_REAL_PDF_TEXT_SAMPLE,
    _ABN_PDF_OCR_SPLIT_SAMPLE,
    _ICS_STATEMENT,
    OFX1_BANK,
    OFX2_CARD,
    QFX,
)


# ── Mangling: what a statement looks like after a bad export, a bad copy or a bad tool ───────
# Tokens a field is replaced by: amounts that are not numbers or read two ways, dates that do not
# exist, separators, markers of another format, and characters a statement never holds.
_TOKENS = st.sampled_from(
    (
        "", "NaN", "nan", "inf", "-Infinity", "1e999", "-0", "0,00", "1.234.567,89",
        "1,234,567.89", "12,3,4", "1.234", "99999999999999999999", "1_000", "(12,50)", "٣٤٫٥",
        "31-02-2026", "2026-02-30", "20261340", "00000000", "99-99", "Af", "Bij", "CRDT", "DBIT",
        ":61:", ":86:", ":25:NL02OTHR0123456789", "<", "&", "]]>", "<!--", '"', ";", ",", "\t",
        "\r", "\x00", "\ufeff", "\u00a0", "\u2028", "é", "€", "💶",
    )
)
_ODD_CHARACTERS = "09.,;:-+/()\"'\t\r\n\x00\ufeff\u00a0\u2028€é٣<>&EeAaBbCcDd "
# A run of characters no statement format uses as a separator: an amount, a date, a name, a tag.
_FIELD = re.compile(r"[^\s;,\"'<>/:|]+")
# An amount as a statement prints one: "150.00", "12,50", "1.234,56".
_AMOUNT = re.compile(r"\d+(?:[.,]\d+)+")
_AMOUNT_TOKENS = st.one_of(
    st.sampled_from(
        (
            "NaN", "nan", "inf", "-Infinity", "1e999", "-0", "1.234.567,89", "1,234,567.89",
            "12,3,4", "1.234", "99999999999999999999", "1_000", "(12,50)", ",5", "5,", "--1",
        )
    ),
    st.text(alphabet="0123456789.,-+ ", min_size=1, max_size=12),
)
_LINE_BREAK = re.compile(r"\r\n|\r|\n")
# What an XML reader must refuse: a DTD that declares an entity, as the XXE test sends one.
_DOCTYPES = st.sampled_from(
    (
        '<!DOCTYPE Document [<!ENTITY e "x">]>',
        '<!DOCTYPE Document [<!ENTITY e SYSTEM "e.txt">]>',
        "<!DOCTYPE Document>",
    )
)
_ENCODINGS = st.sampled_from(
    ("utf-8", "utf-8", "utf-8-sig", "cp1252", "latin-1", "utf-16", "mac_roman")
)


def _pick(draw: st.DrawFn, count: int) -> int:
    return draw(st.integers(min_value=0, max_value=count - 1))


def _drop_line(draw: st.DrawFn, text: str) -> str:
    lines = text.splitlines(keepends=True)
    if lines:
        del lines[_pick(draw, len(lines))]
    return "".join(lines)


def _double_line(draw: st.DrawFn, text: str) -> str:
    lines = text.splitlines(keepends=True)
    if lines:
        at = _pick(draw, len(lines))
        lines.insert(at, lines[at])
    return "".join(lines)


def _cut_line(draw: st.DrawFn, text: str) -> str:
    """A line that ends early, its line break kept: the field it ends in is cut short."""
    lines = text.splitlines(keepends=True)
    if lines:
        at = _pick(draw, len(lines))
        body = lines[at].rstrip("\r\n")
        cut = draw(st.integers(min_value=0, max_value=len(body)))
        lines[at] = body[:cut] + lines[at][len(body) :]
    return "".join(lines)


def _cut_file(draw: st.DrawFn, text: str) -> str:
    return text[: draw(st.integers(min_value=0, max_value=len(text)))]


def _replace_field(draw: st.DrawFn, text: str) -> str:
    fields = list(_FIELD.finditer(text))
    if not fields:
        return text
    field = fields[_pick(draw, len(fields))]
    return text[: field.start()] + draw(_TOKENS) + text[field.end() :]


def _replace_amount(draw: st.DrawFn, text: str) -> str:
    """An amount replaced by one that is not a number, too large, or with separators that read two
    ways: `_replace_field` reaches a statement's amounts too seldom among all its other fields."""
    amounts = list(_AMOUNT.finditer(text))
    if not amounts:
        return text
    found = amounts[_pick(draw, len(amounts))]
    return text[: found.start()] + draw(_AMOUNT_TOKENS) + text[found.end() :]


def _replace_characters(draw: st.DrawFn, text: str) -> str:
    start = draw(st.integers(min_value=0, max_value=len(text)))
    end = draw(st.integers(min_value=start, max_value=min(len(text), start + 8)))
    return text[:start] + draw(st.text(alphabet=_ODD_CHARACTERS, max_size=8)) + text[end:]


def _add_bom(draw: st.DrawFn, text: str) -> str:
    return "\ufeff" * draw(st.integers(min_value=1, max_value=2)) + text


def _mix_line_breaks(draw: st.DrawFn, text: str) -> str:
    # A count, then each item: `st.lists` overran Hypothesis's test-case size on one draw in eight.
    breaks = [draw(st.sampled_from(("\n", "\r\n", "\r"))) for _ in range(draw(st.integers(1, 4)))]
    parts = _LINE_BREAK.split(text)
    return "".join(p + breaks[i % len(breaks)] for i, p in enumerate(parts[:-1])) + parts[-1]


def _add_nul(draw: st.DrawFn, text: str) -> str:
    at = draw(st.integers(min_value=0, max_value=len(text)))
    return text[:at] + "\x00" * draw(st.integers(min_value=1, max_value=3)) + text[at:]


def _declare_an_entity(draw: st.DrawFn, text: str) -> str:
    """A DTD after the XML declaration, where a parser reads it; at the top where there is none."""
    end = text.find("?>") + 2 if text.startswith("<?xml") else 0
    return text[:end] + "\n" + draw(_DOCTYPES) + "\n" + text[end:]


_MANGLINGS: tuple[Callable[[st.DrawFn, str], str], ...] = (
    _drop_line,
    _double_line,
    _cut_line,
    _cut_file,
    _replace_field,
    _replace_amount,
    _replace_characters,
    _add_bom,
    _mix_line_breaks,
    _add_nul,
    _declare_an_entity,
)


@st.composite
def _mangled(draw: st.DrawFn, seeds: tuple[str, ...]) -> bytes:
    """One of the seeds, mangled one to four times, in one of the encodings a file arrives in."""
    text = draw(st.sampled_from(seeds))
    for _ in range(draw(st.integers(min_value=1, max_value=4))):
        text = draw(st.sampled_from(_MANGLINGS))(draw, text)
    return text.encode(draw(_ENCODINGS), errors="replace")


def _mangled_or_random(*seeds: str) -> st.SearchStrategy[bytes]:
    return st.one_of(_mangled(seeds), st.binary(max_size=2048))


# ── The readers' contract ────────────────────────────────────────────────────────────────────
def _assert_the_readers_own(refusal: ValueError) -> None:
    """A `ValueError`, or a subclass the app defines (`AmbiguousAmount`). A library's subclass that
    got through is the library's refusal, not the reader's: defusedxml's `EntitiesForbidden` is a
    ValueError, and without the reader's conversion its words reach the dialog as the sentence."""
    kind = type(refusal)
    own = kind is ValueError or kind.__module__.startswith("app.")
    assert own, f"not the reader's own: {refusal!r}"


def _rows_or_refusal(read: Callable[[], ParsedBankStatement]) -> None:
    """Rows with a finite amount each, or the reader's own `ValueError`. Any other exception is the
    failure itself, and Hypothesis reports it with the input that raised it."""
    try:
        parsed = read()
    except ValueError as refusal:
        _assert_the_readers_own(refusal)
        return
    not_finite = [row.line_number for row in parsed.transactions if not math.isfinite(row.amount)]
    assert not not_finite, f"rows whose amount is not a finite number: {not_finite}"


def _matches_or_refusal(matches: Callable[[str], bool], text: str) -> None:
    try:
        assert isinstance(matches(text), bool)
    except ValueError as refusal:
        _assert_the_readers_own(refusal)


# FOUND HERE (#1696's run), REPAIRED IN #1775: a CAMT.053 entry whose amount is "NaN", "inf" or
# "1e999" was read as that float and became a row whose amount is not a finite number; the dialog's
# check showed it as an empty amount, and the import that followed answered 409. The reader skips
# such an entry with a sentence now, as it skips one without an amount.
_CAMT_NON_FINITE_SENTENCE = "The amount is not a finite number"


def test_every_seed_reads_to_rows() -> None:
    """The mangling starts from statements each reader reads, so what it breaks was whole."""
    assert len(parse_camt053(_CAMT053_SAMPLE)[0].transactions) == 2
    assert len(parse_mt940(_MT940_SAMPLE)[0].transactions) == 2
    assert len(IngCsvParser().parse(_ING_CSV).transactions) == 2
    for sample in _GENERIC_CSVS:
        assert GenericCsvParser.matches(sample)
        assert len(GenericCsvParser().parse(sample).transactions) == 2
    for sample in (_ABN_INLINE_TEXT_SAMPLE, _ABN_REAL_PDF_TEXT_SAMPLE, _ABN_PDF_OCR_SPLIT_SAMPLE):
        assert AbnAmroTextParser.matches(sample)
        assert len(AbnAmroTextParser().parse(sample).transactions) == 2
    assert IcsCardTextParser.matches(_ICS_STATEMENT)
    assert len(IcsCardTextParser().parse(_ICS_STATEMENT).transactions) == 2
    for sample, rows in ((OFX1_BANK, 2), (OFX2_CARD, 3), (QFX, 2)):
        assert OfxParser.matches(sample)
        assert len(parse_ofx(sample).transactions) == rows
    assert parse_receipt_text(_RECEIPT).amount == Decimal("3.78")


@given(raw=st.one_of(_mangled(_STATEMENTS), st.binary(max_size=4096)))
@_budget(share=2, deadline_ms=1000)
def test_decode_statement_reads_any_bytes(raw: bytes) -> None:
    assert isinstance(decode_statement(raw), str)


@given(raw=_mangled_or_random(_CAMT053_SAMPLE))
@example(raw=_CAMT053_UNKNOWN_ENCODING)
@_budget(share=2, deadline_ms=1000)
def test_the_camt053_reader_reads_or_refuses(raw: bytes) -> None:
    text = decode_statement(raw)
    _rows_or_refusal(lambda: parse_camt053(text)[0])


@pytest.mark.parametrize("amount", ["NaN", "inf", "1e999"])
def test_a_camt053_amount_that_is_not_a_number_is_skipped_with_a_sentence(amount: str) -> None:
    text = _CAMT053_SAMPLE.replace(">150.00<", f">{amount}<")
    _rows_or_refusal(lambda: parse_camt053(text)[0])
    parsed = BankImporterFactory().parse_text(text)
    assert [row.line_number for row in parsed.transactions] == [2], "the other entry is read"
    assert len(parsed.skipped) == 1
    assert parsed.skipped[0].startswith("entry 1: ")
    assert _CAMT_NON_FINITE_SENTENCE in parsed.skipped[0]
    assert amount not in parsed.skipped[0], "the sentence never carries the entry's own text"


@pytest.mark.parametrize(
    ("printed", "mangled", "field"),
    [
        pytest.param(">150.00<", ">12x34<", "amount", id="amount"),
        pytest.param(">2026-05-15<", ">2026-5-15x<", "booking date", id="date"),
    ],
)
def test_a_camt053_entry_it_cannot_read_is_skipped_without_its_text(
    printed: str, mangled: str, field: str
) -> None:
    """The skip sentence names the field and why, never the value (#1775): `skipped_entries`
    promises "never the entry's own text", and the library's words quoted it."""
    parsed = BankImporterFactory().parse_text(_CAMT053_SAMPLE.replace(printed, mangled))
    assert [row.line_number for row in parsed.transactions] == [2]
    [sentence] = parsed.skipped
    assert sentence.startswith(f"entry 1: The {field} ")
    assert mangled.strip("><") not in sentence


@pytest.mark.asyncio
async def test_the_dialogs_check_names_a_camt053_amount_that_is_not_a_number(
    client: AsyncClient,
) -> None:
    """The dialog's check answered 200 with a row whose amount was null, and the import that
    followed answered 409. It lists the other entry now, and says which one it skipped."""
    text = _CAMT053_SAMPLE.replace(">150.00<", ">NaN<")
    upload = {"file": ("statement.xml", text.encode("utf-8"), "application/xml")}

    preflight = await client.post(_PREFLIGHT, files=upload)
    assert preflight.status_code == 200, preflight.text
    body = preflight.json()
    assert [row["line_number"] for row in body["rows"]] == [2]
    assert all(row["amount"] is not None for row in body["rows"])
    assert len(body["skipped_entries"]) == 1
    assert _CAMT_NON_FINITE_SENTENCE in body["skipped_entries"][0]


@given(raw=_mangled_or_random(_MT940_SAMPLE))
@_budget(share=2, deadline_ms=1000)
def test_the_mt940_reader_reads_or_refuses(raw: bytes) -> None:
    text = decode_statement(raw)
    _rows_or_refusal(lambda: parse_mt940(text)[0])


@given(raw=_mangled_or_random(_ING_CSV))
@example(raw=_ING_CSV_BARE_CR)
@_budget(share=2, deadline_ms=1000)
def test_the_ing_csv_reader_reads_or_refuses(raw: bytes) -> None:
    text = decode_statement(raw)
    _matches_or_refusal(IngCsvParser.matches, text)
    _rows_or_refusal(lambda: IngCsvParser().parse(text))


@given(raw=_mangled_or_random(*_GENERIC_CSVS))
@example(raw=_GENERIC_CSV_BARE_CR)
@_budget(share=2, deadline_ms=1000)
def test_another_banks_csv_reader_reads_or_refuses(raw: bytes) -> None:
    text = decode_statement(raw)
    _matches_or_refusal(GenericCsvParser.matches, text)
    _rows_or_refusal(lambda: GenericCsvParser().parse(text))


@given(
    raw=_mangled_or_random(
        _ABN_INLINE_TEXT_SAMPLE, _ABN_REAL_PDF_TEXT_SAMPLE, _ABN_PDF_OCR_SPLIT_SAMPLE
    )
)
@_budget(share=2, deadline_ms=1000)
def test_the_abn_amro_text_reader_reads_or_refuses(raw: bytes) -> None:
    text = decode_statement(raw)
    _matches_or_refusal(AbnAmroTextParser.matches, text)
    _rows_or_refusal(lambda: AbnAmroTextParser().parse(text))


@given(raw=_mangled_or_random(_ICS_STATEMENT))
@_budget(share=2, deadline_ms=1000)
def test_the_ics_card_reader_reads_or_refuses(raw: bytes) -> None:
    text = decode_statement(raw)
    _matches_or_refusal(IcsCardTextParser.matches, text)
    _rows_or_refusal(lambda: IcsCardTextParser().parse(text))


@given(raw=_mangled_or_random(OFX1_BANK, OFX2_CARD, QFX))
@_budget(share=2, deadline_ms=1000)
def test_the_ofx_reader_reads_or_refuses(raw: bytes) -> None:
    text = decode_statement(raw)
    _matches_or_refusal(OfxParser.matches, text)
    _rows_or_refusal(lambda: parse_ofx(text))


@given(raw=_mangled_or_random(*_STATEMENTS))
@example(raw=_CAMT053_UNKNOWN_ENCODING)
@example(raw=_ING_CSV_BARE_CR)
@example(raw=_GENERIC_CSV_BARE_CR)
@_budget(share=2, deadline_ms=1000)
def test_the_readers_factory_reads_or_refuses(raw: bytes) -> None:
    """What the dialog's check runs: every reader asked in turn, the first that claims it parses."""
    text = decode_statement(raw)
    _rows_or_refusal(lambda: BankImporterFactory().parse_text(text))


_AMOUNT_TEXT = st.one_of(
    _AMOUNT_TOKENS,
    _TOKENS,
    st.text(alphabet="0123456789.,-+() €EUReurnaif\u00a0", max_size=16),
    st.text(max_size=16),
)


@given(raw=_AMOUNT_TEXT, dutch=st.booleans())
@_budget(share=2, deadline_ms=500)
def test_an_amount_is_a_finite_number_or_refused(raw: str, dutch: bool) -> None:
    readers = (lambda: parse_statement_amount(raw, dutch=dutch), lambda: parse_generic_amount(raw))
    for read in readers:
        try:
            value = read()
        except ValueError as refusal:
            _assert_the_readers_own(refusal)
            continue
        assert math.isfinite(value)


@given(
    raw=st.one_of(_TOKENS, st.text(alphabet="0123456789-/. T:", max_size=20), st.text(max_size=20))
)
@_budget(share=2, deadline_ms=500)
def test_a_date_is_a_date_or_refused(raw: str) -> None:
    with contextlib.suppress(ValueError):
        assert isinstance(parse_generic_date(raw), date)


@given(raw=_mangled_or_random(_RECEIPT))
@_budget(share=2, deadline_ms=1000)
def test_the_receipt_reader_never_raises_and_every_amount_is_finite(raw: bytes) -> None:
    """OCR text is read best-effort: no refusal, so no exception at all."""
    result = parse_receipt_text(decode_statement(raw))
    assert result.amount is None or math.isfinite(result.amount)
    assert all(math.isfinite(value) for value in result.amount_candidates)


# ── The round trip: a statement written three ways reads back as the rows it was written from ─
_Entry = tuple[date, int, bool, str, str]  # booking date, cents, money in, counterparty, text
_WORDS = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 ",
    min_size=1,
    max_size=24,
)
_ENTRY = st.tuples(
    st.dates(min_value=date(2000, 1, 1), max_value=date(2049, 12, 31)),
    st.integers(min_value=1, max_value=10**9),  # a positive magnitude in cents, up to ten million
    st.booleans(),
    _WORDS,
    _WORDS,
)
_OWN_IBAN = "NL91ABNA0417164300"


def _euros(cents: int, separator: str) -> str:
    return f"{cents // 100}{separator}{cents % 100:02d}"


def _as_camt053(entries: list[_Entry]) -> str:
    def entry(day: date, cents: int, money_in: bool, name: str, text: str) -> str:
        party = "Dbtr" if money_in else "Cdtr"
        return (
            f'<Ntry><Amt Ccy="EUR">{_euros(cents, ".")}</Amt>'
            f"<CdtDbtInd>{'CRDT' if money_in else 'DBIT'}</CdtDbtInd>"
            f"<BookgDt><Dt>{day.isoformat()}</Dt></BookgDt>"
            f"<NtryDtls><TxDtls><RltdPties><{party}><Nm>{escape(name)}</Nm></{party}></RltdPties>"
            f"<RmtInf><Ustrd>{escape(text)}</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>\n"
        )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>'
        f"<Acct><Id><IBAN>{_OWN_IBAN}</IBAN></Id><Ccy>EUR</Ccy></Acct>\n"
        + "".join(entry(*e) for e in entries)
        + "</Stmt></BkToCstmrStmt></Document>\n"
    )


def _as_mt940(entries: list[_Entry]) -> str:
    lines = [":20:ROUNDTRIP", f":25:{_OWN_IBAN}", ":28C:00001/001"]
    lines.append(f":60F:C{entries[0][0]:%y%m%d}EUR0,00")
    for number, (day, cents, money_in, name, text) in enumerate(entries, start=1):
        mark = "C" if money_in else "D"
        lines.append(f":61:{day:%y%m%d}{day:%m%d}{mark}{_euros(cents, ',')}NTRFNONREF//R{number}")
        lines.append(f":86:/NAME/{name}/REMI/{text}")
    lines += [f":62F:C{entries[-1][0]:%y%m%d}EUR0,00", "-"]
    return "\r\n".join(lines)


def _as_ofx(entries: list[_Entry]) -> str:
    """OFX 1.x: SGML under its header, the leaves left open."""
    rows = "".join(
        f"<STMTTRN>\n<TRNTYPE>{'CREDIT' if money_in else 'DEBIT'}\n<DTPOSTED>{day:%Y%m%d}\n"
        f"<TRNAMT>{'' if money_in else '-'}{_euros(cents, '.')}\n<FITID>R{number}\n<NAME>{name}\n"
        f"<MEMO>{text}\n</STMTTRN>\n"
        for number, (day, cents, money_in, name, text) in enumerate(entries, start=1)
    )
    return (
        "OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\n\n<OFX>\n<BANKMSGSRSV1>\n<STMTTRNRS>\n<STMTRS>\n"
        f"<CURDEF>EUR\n<BANKACCTFROM>\n<ACCTID>{_OWN_IBAN}\n</BANKACCTFROM>\n<BANKTRANLIST>\n{rows}"
        "</BANKTRANLIST>\n</STMTRS>\n</STMTTRNRS>\n</BANKMSGSRSV1>\n</OFX>\n"
    )


def _as_ofx2(entries: list[_Entry]) -> str:
    """OFX 2.x: XML under its instruction, a credit-card statement."""
    rows = "".join(
        f"<STMTTRN><TRNTYPE>{'CREDIT' if money_in else 'DEBIT'}</TRNTYPE><DTPOSTED>{day:%Y%m%d}120000"
        f"</DTPOSTED><TRNAMT>{'' if money_in else '-'}{_euros(cents, '.')}</TRNAMT><FITID>R{number}"
        f"</FITID><NAME>{escape(name)}</NAME><MEMO>{escape(text)}</MEMO></STMTTRN>\n"
        for number, (day, cents, money_in, name, text) in enumerate(entries, start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<?OFX OFXHEADER="200" VERSION="211"?>\n'
        "<OFX><CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS><CURDEF>EUR</CURDEF>"
        f"<CCACCTFROM><ACCTID>XXXX1234</ACCTID></CCACCTFROM><BANKTRANLIST>\n{rows}</BANKTRANLIST>"
        "</CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>\n"
    )


def _as_ing_csv(entries: list[_Entry]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writerow(
        ["Datum", "Naam / Omschrijving", "Rekening", "Tegenrekening", "Code", "Af Bij",
         "Bedrag (EUR)", "Mutatiesoort", "Mededelingen"]
    )
    for day, cents, money_in, name, text in entries:
        writer.writerow(
            [f"{day:%Y%m%d}", name, _OWN_IBAN, "", "GT", "Bij" if money_in else "Af",
             _euros(cents, ","), "Online bankieren", text]
        )
    return out.getvalue()


@given(
    entries=st.lists(_ENTRY, min_size=1, max_size=8),
    write=st.sampled_from((_as_camt053, _as_mt940, _as_ing_csv, _as_ofx, _as_ofx2)),
)
@_budget(share=2, deadline_ms=1000)
def test_a_generated_statement_reads_back_as_its_rows(
    entries: list[_Entry], write: Callable[[list[_Entry]], str]
) -> None:
    """Through the factory, as the dialog reads it: the reader that claims it, every row back."""
    parsed = BankImporterFactory().parse_text(write(entries))
    assert parsed.skipped == []
    assert len(parsed.transactions) == len(entries)
    for row, (day, cents, money_in, _name, _text) in zip(parsed.transactions, entries, strict=True):
        assert row.booking_date == day
        assert (row.amount > 0) is money_in
        assert row.amount == Decimal(cents if money_in else -cents).scaleb(-2)


# ── Through the routes: 2xx or 4xx, never 5xx ────────────────────────────────────────────────
_PENSION = "inv_fuzz_pension"


class _App:
    """The app over a database of its own and one event loop, for the examples Hypothesis draws in
    a synchronous test: the `client` fixture is per test, and a database per example costs more
    than the example."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:",
            poolclass=StaticPool,  # one shared connection, so the in-memory database persists
            connect_args={"check_same_thread": False},
        )
        self._sessions = async_sessionmaker(
            self._engine, class_=AsyncSession, expire_on_commit=False
        )
        self._loop.run_until_complete(self._create())

    async def _create(self) -> None:
        async with self._engine.begin() as conn:
            await conn.run_sync(create_schema)
        async with self._sessions() as session:
            session.add(
                Investment(
                    id=_PENSION, name="Pension", kind="pension", current_value=0.0,
                    currency="EUR", is_active=True,
                )
            )
            await session.commit()

    def status(self, path: str, filename: str, raw: bytes) -> int:
        return self._loop.run_until_complete(self._post(path, filename, raw))

    async def _post(self, path: str, filename: str, raw: bytes) -> int:
        async def own_database() -> AsyncGenerator[AsyncSession, None]:
            async with self._sessions() as session:
                yield session

        api.dependency_overrides[get_db] = own_database
        api.dependency_overrides[get_overlay_db] = own_database
        upload = {"file": (filename, raw, "application/octet-stream")}
        try:
            async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as c:
                response = await c.post(path, files=upload)
        finally:
            api.dependency_overrides.pop(get_db, None)
            api.dependency_overrides.pop(get_overlay_db, None)
        return response.status_code

    def close(self) -> None:
        self._loop.run_until_complete(self._engine.dispose())
        self._loop.close()


@pytest.fixture(scope="module")
def routes() -> Iterator[_App]:
    harness = _App()
    # The first request through a route pays the app's cold start: 4-5 s on a loaded box, measured
    # in the chain rehearsal, against an example's 0.2 s. It is spent here, outside every deadline.
    for path in (_PREFLIGHT, _PREVIEW, _UPO):
        for filename, raw in (("statement.xml", _CAMT053_UNKNOWN_ENCODING), ("statement.csv", _ING_CSV_BARE_CR)):
            harness.status(path, filename, raw)
    yield harness
    harness.close()


_PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
_PREVIEW = "/api/v1/transactions/import/preview"
_UPO = f"/api/v1/investments/{_PENSION}/upo-import"
_NAMES = st.sampled_from(
    ("statement.csv", "statement.txt", "statement.xml", "statement.sta", "statement.ofx", "statement.qfx")
)


def _answers_without_a_server_error(routes: _App, path: str, filename: str, raw: bytes) -> None:
    status = routes.status(path, filename, raw)
    assert status < 500, f"{path} answered {status}"


@given(raw=_mangled_or_random(*_STATEMENTS), filename=_NAMES)
@example(raw=_CAMT053_UNKNOWN_ENCODING, filename="statement.xml")
@example(raw=_ING_CSV_BARE_CR, filename="statement.csv")
@example(raw=_GENERIC_CSV_BARE_CR, filename="statement.csv")
@_budget(share=4, deadline_ms=2000)
def test_the_dialogs_check_never_answers_a_server_error(
    routes: _App, raw: bytes, filename: str
) -> None:
    _answers_without_a_server_error(routes, _PREFLIGHT, filename, raw)


@given(raw=_mangled_or_random(*_STATEMENTS), filename=_NAMES)
@example(raw=_CAMT053_UNKNOWN_ENCODING, filename="statement.xml")
@example(raw=_ING_CSV_BARE_CR, filename="statement.csv")
@example(raw=_GENERIC_CSV_BARE_CR, filename="statement.csv")
@_budget(share=4, deadline_ms=2000)
def test_the_preview_never_answers_a_server_error(routes: _App, raw: bytes, filename: str) -> None:
    _answers_without_a_server_error(routes, _PREVIEW, filename, raw)


# A FIND OF #1852's REVIEW. "1E-999999999" was the float 0.0; read exactly, it built a power of ten
# with a billion digits inside the dialog's check and held the backend for minutes. It is read as
# the zero its float was, at once.
@pytest.mark.parametrize("path", [_PREFLIGHT, _PREVIEW])
def test_an_amount_with_a_huge_negative_exponent_is_answered_at_once(routes: _App, path: str) -> None:
    raw = b"date,amount,description\n2026-05-01,1E-999999999,Coffee\n2026-05-02,-1e-5000000,Tea\n"
    started = time.monotonic()

    _answers_without_a_server_error(routes, path, "statement.csv", raw)

    assert time.monotonic() - started < 5


# TWO FINDS OF #1696's RUN, REPAIRED IN #1775. A pension (UPO) file with a row shorter than its
# header reached `.strip()` on the None `csv.DictReader` fills the missing cells with. One that
# names a date on two rows deleted the first row's snapshot for the second, then refreshed the
# deleted one. Both answered 500.


@given(
    # Its own format a third of the time: among nine statements it came up too seldom to find much.
    raw=st.one_of(_mangled((_UPO_CSV,)), _mangled(_STATEMENTS), st.binary(max_size=2048)),
    filename=st.sampled_from(("upo.csv", "upo.pdf")),
)
@_budget(share=4, deadline_ms=2000)
def test_the_pension_import_never_answers_a_server_error(
    routes: _App, raw: bytes, filename: str
) -> None:
    _answers_without_a_server_error(routes, _UPO, filename, raw)


def test_a_pension_row_shorter_than_its_header_is_refused(routes: _App) -> None:
    """A 422 under the code of the column it lacks (`test_a_refused_upo_file_names_its_reason.py`)."""
    short = b"datum,opgebouwd_kapitaal,verwachte_uitkering_per_maand\n2025-01-01,47000.00\n"
    assert routes.status(_UPO, "upo.csv", short) == 422


def test_a_pension_file_that_names_a_date_twice_is_answered(routes: _App) -> None:
    twice = b"datum,opgebouwd_kapitaal\n2025-01-01,47000.00\n2025-01-01,47100.00\n"
    assert routes.status(_UPO, "upo.csv", twice) == 201


@pytest.mark.asyncio
async def test_a_pension_file_that_names_a_date_twice_keeps_its_last_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The route overwrites the snapshot a date already holds, row by row, so the last row for a
    date wins — its capital and its payout — as a second import of that date would."""
    db_session.add(
        Investment(
            id="inv_1775_upo", name="Pension", kind="pension", current_value=0.0,
            currency="EUR", is_active=True,
        )
    )
    await db_session.commit()
    day = (today_local() - timedelta(days=40)).isoformat()
    twice = (
        "datum,opgebouwd_kapitaal,verwachte_uitkering_per_maand\n"
        f"{day},47000.00,1200.00\n{day},47100.00,1250.00\n"
    ).encode()

    response = await client.post(
        "/api/v1/investments/inv_1775_upo/upo-import",
        files={"file": ("upo.csv", twice, "text/csv")},
    )
    assert response.status_code == 201, response.text
    [snapshot] = response.json()
    assert snapshot["snapshot_date"] == day
    assert snapshot["value_eur"] == pytest.approx(47100.0)
    holding = await db_session.get(Investment, "inv_1775_upo")
    assert holding is not None
    await db_session.refresh(holding)
    assert holding.current_value == pytest.approx(47100.0)
    assert holding.expected_monthly_payout == pytest.approx(1250.0)


@given(
    raw=st.binary(min_size=1, max_size=4096), path=st.sampled_from((_PREFLIGHT, _PREVIEW, _UPO))
)
@_budget(share=20, deadline_ms=5000)
def test_random_bytes_named_pdf_never_answer_a_server_error(
    routes: _App, raw: bytes, path: str
) -> None:
    """The dialog's check reads a `.pdf` through the PDF text layer and OCR; the others as text."""
    _answers_without_a_server_error(routes, path, "statement.pdf", raw)
