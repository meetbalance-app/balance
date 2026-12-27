from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import to_float_for_unconverted
from app.core.region import DateOrder
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.bank_importers import (
    CSV_UNREADABLE_MESSAGE,
    BankImporterFactory,
    BankStatementParser,
    BankStatementTransaction,
    GenericCsvParser,
    IngCsvParser,
    ParsedBankStatement,
    statement_currency,
)
from app.services.iban_lookup import bank_name_from_iban
from app.services.receipt_ocr import ScannedText, extract_text_from_document_bytes
from app.services.same_booking import Booking, counterparty_similarity, pair_arrivals
from app.services.source_line import (
    already_imported_hashes,
    hashes_an_undo_hid,
    key_amount_text,
    source_line_hashes,
)
from app.services.statement_formats import Mt940Parser, count_mt940_entries

# Both ABN AMRO and ING name their statement exports "<accountIBAN>_<from>_<to>.<ext>".
# The IBAN in the filename is the account holder's own IBAN — far more reliable than the
# first IBAN in the document body, which the generic text-layer parser otherwise grabs
# (often a creditor's IBAN from an incasso line). Lookarounds exclude alphanumerics but
# allow the usual '_'/'-'/'.' filename delimiters around the IBAN.
_FILENAME_IBAN_RE = re.compile(r"(?<![A-Z0-9])([A-Z]{2}\d{2}[A-Z]{4}\d{6,18})(?![A-Z0-9])")

#: Amounts per `IN` in the duplicate-candidate read (#1025) — well under SQLite's bound-variable
#: limit, the same order as the id lookup on the one-step route.
_AMOUNT_LOOKUP_CHUNK = 500


def account_iban_from_filename(filename: str | None) -> str | None:
    """Extract the account holder's IBAN from a bank-statement export filename, if present."""
    if not filename:
        return None
    match = _FILENAME_IBAN_RE.search(filename.upper())
    return match.group(1) if match else None


@dataclass(slots=True)
class DuplicateMatch:
    transaction_id: str
    booking_date: date
    amount: float
    description: str | None
    counterparty_name: str | None
    similarity: float


@dataclass(slots=True)
class PreflightTransaction:
    import_token: str
    source: BankStatementTransaction
    potential_duplicate: bool
    duplicate_match: DuplicateMatch | None
    in_psd2_window: bool = False
    #: The re-import key (#794): set whenever the account is known and the row carries a source
    #: line. ``already_imported`` is the FIRST signal — a row on this account already carries the
    #: hash — and is decided before, and instead of, the name comparison.
    source_line_hash: str | None = None
    already_imported: bool = False


@dataclass(slots=True)
class ScannedStatement:
    """What OCR could not give from a statement it read (#1644), each said in the dialog."""

    #: Pages OCR read and got no text from, numbered from 1.
    pages_without_text: list[int]
    #: Pages past the OCR cap, which were not read, numbered from 1.
    pages_past_cap: list[int]
    #: Whether the parser found the header's totals, so the rows were checked against them.
    totals_checked: bool


@dataclass(slots=True)
class BankImportPreflight:
    parsed_statement: ParsedBankStatement
    matched_account: Account | None
    transactions: list[PreflightTransaction]
    #: The first and the last booking date the sync delivered for the account (#1457). Both None
    #: on an account the sync never delivered to, which therefore has no window.
    psd2_coverage_start: date | None = None
    psd2_coverage_end: date | None = None
    #: What OCR could not give, for a statement it read (#1644); None for a file read without it.
    scan: ScannedStatement | None = None


def _looks_like_pdf(
    file_bytes: bytes,
    content_type: str | None,
    filename: str | None,
) -> bool:
    if content_type and content_type.lower() == "application/pdf":
        return True
    if filename and filename.lower().endswith(".pdf"):
        return True
    return file_bytes.startswith(b"%PDF-")


async def _extract_statement_text(
    file_bytes: bytes,
    *,
    content_type: str | None,
    filename: str | None,
) -> tuple[str, str]:
    """Returns (text, parse_strategy) where parse_strategy is 'text-layer', 'ocr', or 'plain-text'."""
    if _looks_like_pdf(file_bytes, content_type, filename):
        text = await asyncio.to_thread(
            extract_text_from_document_bytes,
            file_bytes,
            content_type,
            filename,
        )
        # Heuristic: if the text contains typical OCR artefacts (rare characters,
        # low alpha density) it came from OCR, otherwise from the text layer.
        alpha_density = sum(c.isalpha() for c in text) / max(len(text), 1)
        strategy = "ocr" if alpha_density < 0.35 else "text-layer"
        return text, strategy
    return extract_text_from_document_bytes(file_bytes, content_type, filename), "plain-text"


def make_import_token(transaction: BankStatementTransaction) -> str:
    raw = "|".join(
        [
            str(transaction.line_number),
            transaction.booking_date.isoformat(),
            key_amount_text(transaction.amount),
            transaction.merchant_clean.strip().lower(),
            transaction.description_raw.strip().lower(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def make_import_entry_reference(account_id: str, transaction: BankStatementTransaction) -> str:
    raw = "|".join(
        [
            account_id,
            str(transaction.line_number),
            (transaction.key_date or transaction.booking_date).isoformat(),
            key_amount_text(transaction.amount),
            transaction.merchant_clean.strip().lower(),
            transaction.description_raw.strip().lower(),
        ]
    )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"imp_stmt_{digest}"


async def resolve_active_account_by_iban(
    db: AsyncSession,
    iban: str | None,
) -> Account | None:
    if not iban:
        return None
    normalized = "".join(iban.split()).upper()
    result = await db.execute(
        select(Account)
        .where(Account.iban == normalized, Account.is_active.is_(True))
        .limit(1)
    )
    return result.scalar_one_or_none()


async def load_duplicate_candidates(
    db: AsyncSession,
    account_id: str,
    source_transactions: list[BankStatementTransaction],
) -> list[Transaction]:
    if not source_transactions:
        return []

    # The key the pairing compares (#2012): whole minor units of each line's own currency, not cents.
    # The pairing's float (#1852's PR3 converts `Booking`): the one the line's row is stored as.
    twins = (
        Booking("", tx.booking_date, to_float_for_unconverted(tx.amount), tx.currency, None, None, None)
        for tx in source_transactions
    )
    minor_amounts = sorted({twin.amount_minor for twin in twins if twin.amount_minor is not None})
    # With the day an earlier import read a line on (#1962), which the preflight pairs on too.
    days = [day for tx in source_transactions for day in (tx.booking_date, tx.key_date or tx.booking_date)]
    min_date = min(days) - timedelta(days=2)
    max_date = max(days) + timedelta(days=2)

    # One `IN` per chunk of amounts (#1025): a statement can hold more than the driver binds at once.
    candidates: list[Transaction] = []
    for start in range(0, len(minor_amounts), _AMOUNT_LOOKUP_CHUNK):
        result = await db.execute(
            select(Transaction)
            .where(
                Transaction.account_id == account_id,
                # A soft-merged duplicate is intentionally hidden; a fresh import must match
                # against the surviving row, never be flagged a duplicate of a hidden one.
                Transaction.duplicate_of_id.is_(None),
                Transaction.booking_date >= min_date,
                Transaction.booking_date <= max_date,
                Transaction.amount_minor.in_(minor_amounts[start : start + _AMOUNT_LOOKUP_CHUNK]),
            )
        )
        candidates.extend(result.scalars().all())
    return candidates


class TooManyStatementRows(Exception):
    """A statement with more rows than the caller's cap (#2832, A2-2): refused while it is read.

    `POST /import/bank/preflight` parsed the whole file and ran the duplicate queries before its
    10,000-row cap: a 5 MB CSV of 291,212 tiny rows took 9.4 s and about 365 MB before the 413."""

    def __init__(self, max_rows: int) -> None:
        super().__init__(f"File contains more than {max_rows} rows.")
        self.max_rows = max_rows


def _csv_data_records(parser: BankStatementParser, text: str, at_most: int) -> int:
    """The data records of a file a CSV reader takes, the header not counted, read no further than
    `at_most` of them; 0 for any other reader, whose result is checked after its parse instead.

    Each record is at most one row of the parse, a transaction or a skipped entry; this is the count
    the one-step import refuses on. The records are read as the reader reads them:
    `GenericCsvParser._rows` (the sniffed dialect) and `IngCsvParser.parse` (the header's most used
    separator); `test_the_preflight_refuses_too_many_rows_while_reading.py` holds the two together.
    """
    if isinstance(parser, GenericCsvParser):
        body = text.lstrip("\ufeff")
        try:
            dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(body[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        records = csv.reader(io.StringIO(body), dialect)
    elif isinstance(parser, IngCsvParser):
        delimiter = max((";", ",", "\t"), key=IngCsvParser._header_line(text).count)
        records = csv.reader(io.StringIO(text), delimiter=delimiter)
    else:
        return 0
    seen = 0  # the header and the data records
    try:
        for record in records:
            if any(cell.strip() for cell in record):
                seen += 1
                if seen > at_most:
                    break
    except csv.Error as exc:
        raise ValueError(CSV_UNREADABLE_MESSAGE) from exc
    return max(0, seen - 1)


async def build_bank_import_preflight(
    db: AsyncSession,
    file_bytes: bytes,
    target_account_id: str | None = None,
    content_type: str | None = None,
    filename: str | None = None,
    date_order: DateOrder | None = None,
    max_rows: int | None = None,
) -> BankImportPreflight:
    try:
        statement_text, parse_strategy = await _extract_statement_text(
            file_bytes,
            content_type=content_type,
            filename=filename,
        )
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc

    # The reader's answer to how a CSV's dates read (#1831); the check and the commit both pass it.
    # With `max_rows`, a file past it is refused while it is read (#2832), before a row is made,
    # resolved, checked for its currency or looked up among the account's earlier rows.
    factory = BankImporterFactory(date_order=date_order)
    parser = factory.detect_parser(statement_text)
    if max_rows is not None and _csv_data_records(parser, statement_text, max_rows + 1) > max_rows:
        raise TooManyStatementRows(max_rows)
    # An MT940 file's entries are counted the same way before the library reads it whole (#2944).
    if (
        max_rows is not None
        and isinstance(parser, Mt940Parser)
        and count_mt940_entries(statement_text, max_rows + 1) > max_rows
    ):
        raise TooManyStatementRows(max_rows)
    parsed = parser.parse(statement_text)
    if max_rows is not None and len(parsed.transactions) + len(parsed.skipped) > max_rows:
        raise TooManyStatementRows(max_rows)
    # Back-fill parse_strategy on all evidence records (parser always sets 'text-layer')
    if parse_strategy != "text-layer":
        for tx in parsed.transactions:
            tx.evidence.parse_strategy = parse_strategy

    # Prefer the account IBAN from the filename: the generic text-layer parser grabs the first
    # IBAN in the body, which for an ING PDF is typically a creditor's, breaking auto-linking.
    filename_iban = account_iban_from_filename(filename)
    if filename_iban:
        parsed.account_iban = filename_iban
    # Re-derive the issuing bank from the (now reliable) account IBAN, so an ING statement
    # routed through the keyword-based "ABN AMRO" text parser is not mislabelled.
    iban_bank_name = bank_name_from_iban(parsed.account_iban)
    if iban_bank_name:
        parsed.bank_name = iban_bank_name

    matched_account: Account | None = None
    if target_account_id:
        matched_account = await db.get(Account, target_account_id)
        if matched_account is None or not matched_account.is_active:
            raise ValueError("Target account not found.")
    else:
        # A CARD IS KNOWN BY ITS STATEMENT'S NUMBER (#1552, the owner's decision of 25 September
        # 2026): an ICS statement prints no IBAN of the card, and the account made from it keeps
        # the customer number where an IBAN goes. An IBAN the file names still comes first.
        matched_account = await resolve_active_account_by_iban(
            db, parsed.account_iban or parsed.account_number
        )

    # A ROW WHOSE FILE NAMES A CURRENCY THAT DOES NOT EXIST IS SKIPPED, WITH THE CODE (#1886): the
    # dialog lists it under the skipped entries, so the commit, which reads this same preflight, can
    # never write it. One check here for every reader of the reviewed import.
    named: list[BankStatementTransaction] = []
    for tx in parsed.transactions:
        if tx.currency:
            try:
                tx.currency = statement_currency(tx.currency)
            except ValueError as refusal:
                parsed.skipped.append(f"line {tx.line_number}: {refusal}")
                continue
        named.append(tx)
    parsed.transactions = named

    # A ROW WHOSE FILE NAMES NO CURRENCY IS IN THE ACCOUNT'S (#1724), as on the one-step route: the
    # reader leaves it empty. Without an account the review shows the euro; the commit has one.
    fallback_currency = (matched_account.currency if matched_account is not None else None) or "EUR"
    for tx in parsed.transactions:
        if not tx.currency:
            tx.currency = fallback_currency

    duplicate_candidates: list[Transaction] = []
    candidates_before: list[Transaction] = []
    psd2_coverage_start: date | None = None
    psd2_coverage_end: date | None = None
    if matched_account is not None:
        duplicate_candidates = await load_duplicate_candidates(
            db,
            matched_account.id,
            parsed.transactions,
        )
        # THE WINDOW IS WHAT THE SYNC DELIVERED, FROM ITS FIRST ROW TO ITS LAST (#1457). A statement
        # row inside it is probably on the account already, so the dialog leaves it unticked. Only a
        # row the sync wrote counts: not one typed by hand (`manual_`), not one imported by either
        # route (`imp_`, which covers `imp_stmt_`). An account the sync never delivered to has no
        # window. A gap inside the span still counts as covered.
        synced = await db.execute(
            select(func.min(Transaction.booking_date), func.max(Transaction.booking_date)).where(
                Transaction.account_id == matched_account.id,
                ~Transaction.id.startswith("imp_", autoescape=True),
                ~Transaction.id.startswith("manual_", autoescape=True),
                Transaction.duplicate_of_id.is_(None),
            )
        )
        psd2_coverage_start, psd2_coverage_end = synced.one()

    # THE FIRST SIGNAL (#794): the raw source line. Both defences below this point read what the
    # parser made of the row, and a parser release between two imports of one statement moves
    # every one of those fields at once. The hash reads the line as it came from the file, and a
    # row this account already carries under that hash is already imported: not a suspect, a fact.
    hashes: list[str | None] = [None] * len(parsed.transactions)
    known_hashes: set[str] = set()
    if matched_account is not None:
        hashes = source_line_hashes(
            matched_account.id,
            (
                (tx.key_date or tx.booking_date, tx.amount, tx.raw_line)
                for tx in parsed.transactions
            ),
        )
        known_hashes = await already_imported_hashes(
            db, matched_account.id, [h for h in hashes if h is not None]
        )
        # A line an UNDONE import hid is not "already imported" (#1455): importing the file again
        # brings it back, by its id or this key.
        known_hashes -= await hashes_an_undo_hid(db, matched_account.id, sorted(known_hashes))
        # The server's rules for a candidate, so the flag below says what the commit will do: a
        # ledger row one of this file's own lines already stands for is taken, and a row dated
        # outside the days the file covers is never one of its lines (#1455, `same_booking`).
        if parsed.transactions:
            days = [tx.booking_date for tx in parsed.transactions]
            days_before = [tx.key_date or tx.booking_date for tx in parsed.transactions]
            unknown = [c for c in duplicate_candidates if c.source_line_hash not in known_hashes]
            duplicate_candidates = [c for c in unknown if min(days) <= c.booking_date <= max(days)]
            candidates_before = [
                c for c in unknown if min(days_before) <= c.booking_date <= max(days_before)
            ]

    # THE SERVER'S OWN PAIRING (#1455, #1577). The commit marks what `same_booking.pair_arrivals`
    # pairs, so the flag here is that same pairing and the tick is display: the amount to the cent
    # AND the currency, the window, the same counterparty, one to one in the fullest pairing, each
    # line read against the candidates of its own currency and amount rather than every one. The
    # name comparison is the SECOND signal and only runs where the first said nothing.
    arrivals: dict[str, Booking] = {}
    for index, (tx, line_hash) in enumerate(zip(parsed.transactions, hashes, strict=True)):
        if line_hash is None or line_hash not in known_hashes:
            arrivals[str(index)] = Booking(
                key=str(index),
                booking_date=tx.booking_date,
                amount=to_float_for_unconverted(tx.amount),
                currency=tx.currency,
                counterparty_name=tx.counterparty_name or tx.merchant_clean or tx.description_raw,
                counterparty_iban=tx.counterparty_iban,
                description=tx.description_raw,
            )
    paired = pair_arrivals(
        list(arrivals.values()), [Booking.of(candidate) for candidate in duplicate_candidates]
    )
    # A LINE BOOKED AFTER THE DAY AN EARLIER IMPORT READ IT ON (#1962), where a row written then
    # without a key still stands: left unpaired, it is paired once more on that day, in the days
    # the file covered then, against the rows not taken (the commit's `_mark_on_the_day_read_before`).
    taken = {match.key for match in paired.values()}
    paired |= pair_arrivals(
        [
            replace(arrivals[str(index)], booking_date=tx.key_date)
            for index, tx in enumerate(parsed.transactions)
            if tx.key_date not in (None, tx.booking_date) and str(index) in arrivals.keys() - paired.keys()
        ],
        [Booking.of(candidate) for candidate in candidates_before if str(candidate.id) not in taken],
    )

    preview_items: list[PreflightTransaction] = []
    for index, (tx, line_hash) in enumerate(zip(parsed.transactions, hashes, strict=True)):
        already = line_hash is not None and line_hash in known_hashes
        match = paired.get(str(index))
        duplicate_match = (
            None
            if match is None
            else DuplicateMatch(
                transaction_id=match.key,
                booking_date=match.booking_date,
                amount=match.amount,
                description=match.description,
                counterparty_name=match.counterparty_name,
                similarity=counterparty_similarity(arrivals[str(index)], match),
            )
        )
        in_psd2 = (
            psd2_coverage_start is not None
            and psd2_coverage_end is not None
            and psd2_coverage_start <= tx.booking_date <= psd2_coverage_end
        )
        preview_items.append(
            PreflightTransaction(
                import_token=make_import_token(tx),
                source=tx,
                potential_duplicate=duplicate_match is not None,
                duplicate_match=duplicate_match,
                in_psd2_window=in_psd2,
                source_line_hash=line_hash,
                already_imported=already,
            )
        )

    # WHAT A SCAN COULD NOT GIVE (#1644): the pages OCR got no text from, the pages past its cap,
    # and whether the header's totals were there to check the rows against. The review said none.
    scan = (
        ScannedStatement(
            pages_without_text=statement_text.pages_without_text,
            pages_past_cap=statement_text.pages_past_cap,
            totals_checked=parsed.totals is not None,
        )
        if isinstance(statement_text, ScannedText)
        else None
    )
    return BankImportPreflight(
        parsed_statement=parsed,
        matched_account=matched_account,
        transactions=preview_items,
        psd2_coverage_start=psd2_coverage_start,
        psd2_coverage_end=psd2_coverage_end,
        scan=scan,
    )
