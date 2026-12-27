"""Coverage-guided fuzzing of the import readers with Atheris (#1754), beside #1696's Hypothesis run.

One target per reader, chosen with `TARGET`, run from `backend/`:

    TARGET=camt053 uv run python tests/fuzz/fuzz_readers.py -max_total_time=60

THE CONTRACT IS #1696'S. A reader hands back rows or refuses the input with its own `ValueError` (a
plain one, or a subclass the app defines), never another exception, and never a row whose amount is
not a finite number. A breach raises; libFuzzer stops and writes the input as `crash-<sha1>` in the
working directory, which the nightly job keeps as an artifact. A find is not repaired here: it
becomes an issue of its own, and its input a fixed example in `tests/test_import_readers_fuzz.py`.

THE SEEDS are the statements the tests already read, written to a fresh corpus directory on every
start, so the corpus grows with the tests. pytest does not collect this file: its name does not
start with `test_`.
"""
from __future__ import annotations

import math
import os
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import atheris

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("ENABLE_BANKING_APP_ID", "fuzz-not-a-bank")
os.environ.setdefault("SECRET_KEY", "fuzz-secret-key-0123456789abcdef0123456789")
os.environ.setdefault("ENVIRONMENT", "development")

# Only the app's own modules are instrumented: coverage in a library tells the fuzzer nothing about
# the readers, and instrumenting pydantic's compiled parts crashes the interpreter.
with atheris.instrument_imports(include=["app"]):
    from app.services.bank_importers import (
        AbnAmroTextParser,
        BankImporterFactory,
        GenericCsvParser,
        IcsCardTextParser,
        IngCsvParser,
        parse_generic_date,
        parse_statement_amount,
    )
    from app.services.ofx_statement import parse_ofx
    from app.services.receipt_parser import parse_receipt_text
    from app.services.statement_formats import parse_camt053, parse_mt940
    from app.services.statement_text import decode_statement


def _own(refusal: ValueError) -> None:
    """A plain `ValueError` or one the app defines; a library's subclass is the library's words."""
    kind = type(refusal)
    if not (kind is ValueError or kind.__module__.startswith("app.")):
        raise AssertionError(f"not the reader's own refusal: {refusal!r}") from refusal


def _finite(amounts: list[float]) -> None:
    bad = [a for a in amounts if not math.isfinite(a)]
    if bad:
        raise AssertionError(f"rows whose amount is not a finite number: {bad[:3]}")


def _statement(read: Callable[[str], object]) -> Callable[[bytes], None]:
    def one(data: bytes) -> None:
        try:
            parsed = read(decode_statement(data))
        except ValueError as refusal:
            _own(refusal)
            return
        statement = parsed[0] if isinstance(parsed, tuple) else parsed
        _finite([row.amount for row in statement.transactions])  # type: ignore[attr-defined]  # every reader's ParsedBankStatement
    return one


def _decode(data: bytes) -> None:
    if not isinstance(decode_statement(data), str):
        raise AssertionError("decode_statement returned something that is not text")


def _generic_csv(data: bytes) -> None:
    text = decode_statement(data)
    try:
        if not GenericCsvParser.matches(text):
            return
        _finite([row.amount for row in GenericCsvParser().parse(text).transactions])
    except ValueError as refusal:
        _own(refusal)


def _amount(data: bytes) -> None:
    provider = atheris.FuzzedDataProvider(data)
    dutch = provider.ConsumeBool()
    try:
        _finite([parse_statement_amount(provider.ConsumeUnicodeNoSurrogates(64), dutch=dutch)])
    except ValueError as refusal:
        _own(refusal)


def _date(data: bytes) -> None:
    try:
        parse_generic_date(atheris.FuzzedDataProvider(data).ConsumeUnicodeNoSurrogates(64))
    except ValueError as refusal:
        _own(refusal)


def _receipt(data: bytes) -> None:
    result = parse_receipt_text(decode_statement(data))
    _finite([c.amount for c in getattr(result, "amount_candidates", []) if hasattr(c, "amount")])


TARGETS: dict[str, Callable[[bytes], None]] = {
    "decode": _decode,
    "factory": _statement(lambda text: BankImporterFactory().parse_text(text)),
    "camt053": _statement(parse_camt053),
    "mt940": _statement(parse_mt940),
    "ofx": _statement(parse_ofx),
    "ing": _statement(lambda text: IngCsvParser().parse(text)),
    "ics": _statement(lambda text: IcsCardTextParser().parse(text)),
    "abn": _statement(lambda text: AbnAmroTextParser().parse(text)),
    "csv": _generic_csv,
    "amount": _amount,
    "date": _date,
    "receipt": _receipt,
}


def _seeds() -> list[str]:
    """The statements the tests read, as they stand in the test modules today."""
    from tests.test_bank_importers import (
        _ABN_INLINE_TEXT_SAMPLE,
        _ABN_PDF_OCR_SPLIT_SAMPLE,
        _ABN_REAL_PDF_TEXT_SAMPLE,
        _ING_CSV,
    )
    from tests.test_ics_card_statement_through_the_dialog import _STATEMENT
    from tests.test_ofx_statement_through_the_dialog import OFX1_BANK, OFX2_CARD, QFX
    from tests.test_transactions_import import _CAMT053_SAMPLE, _MT940_SAMPLE

    return [_ABN_INLINE_TEXT_SAMPLE, _ABN_PDF_OCR_SPLIT_SAMPLE, _ABN_REAL_PDF_TEXT_SAMPLE, _ING_CSV,
            _STATEMENT, _CAMT053_SAMPLE, _MT940_SAMPLE, OFX1_BANK, OFX2_CARD, QFX,
            "date,amount,description\n2026-05-01,-12.34,Coffee\n",
            "12,34", "-1.234,56", "2026-05-01", "01-05-2026", "TOTAAL 12,34\n2026-05-12\n"]


def main() -> None:
    target = os.environ.get("TARGET", "")
    if target not in TARGETS:
        sys.exit(f"TARGET must be one of: {', '.join(TARGETS)}")
    corpus = Path(tempfile.mkdtemp(prefix=f"fuzz-{target}-"))
    for i, seed in enumerate(_seeds()):
        text = seed.decode("utf-8", "replace") if isinstance(seed, bytes) else seed
        (corpus / f"seed-{i}").write_text(text, encoding="utf-8")
    atheris.Setup([*sys.argv, str(corpus)], TARGETS[target])
    atheris.Fuzz()


if __name__ == "__main__":
    main()
