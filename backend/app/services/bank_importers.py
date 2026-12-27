from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum, auto
from typing import Literal, Protocol

from app.core import money
from app.core.constants import MONEY_EPSILON
from app.core.money import decimal_from_text
from app.core.region import DateOrder
from app.core.region import date_order as country_date_order
from app.core.timezone import today_local
from app.schemas.money import Ratio
from app.services.export_amounts import is_own_csv_export, is_own_csv_export_as_written
from app.services.merchant_lookup import is_cash_withdrawal, strip_payment_metadata
from app.services.spreadsheet_text import from_text_cell


@dataclass(slots=True)
class FieldConfidence:
    """How sure the parser is of each field it read: a confidence from 0 to 1, not an amount."""

    booking_date: Ratio = 1.0
    amount: Ratio = 1.0
    sign: Ratio = 1.0
    description: Ratio = 1.0


@dataclass(slots=True)
class ParseEvidence:
    source_page: int | None = None
    source_lines: list[int] = field(default_factory=list)
    raw_line_excerpt: str = ""
    parse_strategy: str = "text-layer"
    confidence: float = 1.0
    warnings: list[str] = field(default_factory=list)
    field_confidence: FieldConfidence = field(default_factory=FieldConfidence)


@dataclass(slots=True)
class BankStatementTransaction:
    line_number: int
    booking_date: date
    description_raw: str
    merchant_clean: str
    amount: Decimal
    currency: str = "EUR"
    counterparty_iban: str | None = None
    counterparty_name: str | None = None
    #: The source as it came from the file — the whole block for a statement, every cell for a
    #: CSV row — before any cleaning. The import keys re-import detection on it (#794): a parser
    #: release changes every parsed field above and leaves this one alone.
    raw_line: str = ""
    evidence: ParseEvidence = field(default_factory=ParseEvidence)
    #: THE ONE-STEP ROUTE'S ID INPUTS (#102), apart from the description: a CAMT.053 entry keyed on
    #: its `NtryRef` keeps that id after the lift, and an MT940 row hashes its DETAILS alone where the
    #: stored description falls back to the funds code. Both are None on every CSV/PDF row.
    entry_reference: str | None = None
    key_description: str | None = None
    #: The day the payment was made, where the file prints it beside the booking date: a card
    #: statement does (#1552). None on every other reader's rows; the ledger then reads the
    #: booking date, as it does for a synced row without one.
    transaction_date: date | None = None
    #: The day the id and re-import key are made of, where #1962 moved the booking date; else None.
    key_date: date | None = None


def _within_tolerance(a: Decimal, b: Decimal) -> bool:
    # The tolerance goes with ADR-0003, in #1852's PR6.
    return abs(a - b) <= MONEY_EPSILON


def statement_currency(text: str) -> str:
    """The ISO 4217 code a statement names for an entry: its first three letters, in capitals.

    A CODE THAT DOES NOT EXIST SKIPS THE ENTRY, AND THE SENTENCE NAMES IT (#1886). The code is the
    one value a skipped entry's sentence quotes (#1775 keeps the rest out): three letters, no part
    of the reader's money or counterparty, and the only way to say which currency was refused.
    """
    code = text.strip().upper()[:3]
    try:
        return money.currency_code(code)
    except ValueError:
        raise ValueError(
            f"The currency {code} is not an ISO 4217 code. The entry was skipped rather than "
            "imported in a currency nothing can convert."
        ) from None


@dataclass(slots=True)
class TotalsMiss:
    """A figure a statement's header states that the rows read from it do not reach (#1544)."""

    #: "out", "in" or "closing": the total out, the total in, or the new balance.
    figure: str
    #: The figure as the header states it.
    statement: Decimal
    #: The same figure from the rows read: their sum out or in, or the opening balance they move.
    rows: Decimal
    #: How far apart the two are, never negative.
    difference: Decimal


@dataclass(slots=True)
class StatementTotals:
    """The totals a statement's header states, beside what the rows read add up to (#1552).

    Out and in are magnitudes, as the header prints them. The opening and closing balance are
    signed the ledger's way: what is owed on a card is negative. The sums are a check and are
    never stored: compared within `MONEY_EPSILON` (ADR-0003), never with `==`.
    """

    stated_out: Decimal
    stated_in: Decimal
    read_out: Decimal
    read_in: Decimal
    opening: Decimal | None = None
    closing: Decimal | None = None

    @property
    def misses(self) -> list[TotalsMiss]:
        """Each stated figure the rows read miss, and by how much (#1544); empty when they add up.

        The rows' sum out against the total out, their sum in against the total in, and, where the
        header states both balances, the opening balance moved by the rows against the closing one.
        So the dialog can say WHICH figure is off and by how much, and adds nothing up itself.
        """
        figures = [("out", self.stated_out, self.read_out), ("in", self.stated_in, self.read_in)]
        if self.opening is not None and self.closing is not None:
            figures.append(("closing", self.closing, self.opening - self.read_out + self.read_in))
        return [
            TotalsMiss(figure, stated, rows, (rows - stated).copy_abs())
            for figure, stated, rows in figures
            if not _within_tolerance(rows, stated)
        ]

    @property
    def adds_up(self) -> bool:
        """The rows read reach every figure the header states: not one miss (#1544).

        One answer with the list the dialog shows, so "holds" and "differs" can never both be said.
        The header's own balance check is in it: rows that reach the total out and the total in
        move the opening balance as the header's totals do, so a closing balance the header's own
        totals do not reach is a miss as well.
        """
        return not self.misses


@dataclass(slots=True)
class StatementBalance:
    """A balance a statement states on a day it names, signed the ledger's way (#1796)."""

    amount: Decimal
    as_of: date


#: What decided the order of a CSV's two-way dates (#1831): the reader's answer in the preview, the
#: file (a number above 12 in one place), the installation's country, or nothing — then the preview
#: asks, and the rows stand day first until it is answered.
DateDecidedBy = Literal["reader", "file", "country", "none"]


@dataclass(slots=True)
class DateReading:
    """How a CSV's dates such as 09/10/2026 were read (#1831): day first 9 October, month first
    10 September. The preview shows it, and asks where the file did not decide."""

    order: DateOrder
    decided_by: DateDecidedBy
    #: The first date of the file that reads both ways, as the file writes it, and its two
    #: readings: the question's example. None where every such date has a number above 12.
    example: str | None = None
    example_day_first: date | None = None
    example_month_first: date | None = None


@dataclass(slots=True)
class ParsedBankStatement:
    bank_key: str
    bank_name: str
    account_iban: str | None
    transactions: list[BankStatementTransaction]
    #: Entries the parser refused rather than guessed at — one sentence each, never the entry's
    #: own text (#100: an MT940 amount that is not the SWIFT comma form is rejected and SAID, not
    #: truncated in silence). The preflight hands them to the dialog as `skipped_entries`.
    skipped: list[str] = field(default_factory=list)
    #: A card issuer's own IBAN from the statement header (#1552): the account the card's monthly
    #: payment goes to, a PROPOSAL for the card's `settlement_iban` (#410, #1553). Never the
    #: statement's `account_iban`: it is the issuer's account, not the card.
    settlement_iban: str | None = None
    #: The account's own number where the statement states one that is not an IBAN: an ICS card
    #: statement's customer number (#1552, the owner's decision of 25 September 2026). The preflight
    #: links the active account that carries it in its `iban` column, where the account form and
    #: the import dialog keep a number that is not an IBAN, as it links one by `account_iban`.
    account_number: str | None = None
    #: The header's totals beside the sums of the rows read, where the file states them: the ICS
    #: reader's (#1552) and the ABN AMRO reader's (#1544). The preflight passes them on as they are.
    totals: StatementTotals | None = None
    #: The balance the statement closes on, where it states one without the totals above: an OFX
    #: file's ledger balance (#1796). Read and kept; nothing checks the rows against it yet, because
    #: a closing balance alone, without an opening one, has nothing to be checked against.
    closing_balance: StatementBalance | None = None
    date_reading: DateReading | None = None


class BankStatementParser(Protocol):
    bank_key: str
    bank_name: str

    @classmethod
    def matches(cls, text: str) -> bool:
        ...

    def parse(self, text: str) -> ParsedBankStatement:
        ...


class _ParseState(Enum):
    SCANNING = auto()    # Between transactions, looking for next start
    COLLECTING = auto()  # Accumulating lines for the current transaction


@dataclass
class _TxBlock:
    """Mutable accumulator for a single transaction block (state machine internal)."""

    start_line: int
    booking_date: date
    #: The row printed no year, so its year is derived: from the header, or assumed (#1542).
    year_inferred: bool
    #: The row printed no year and the statement header states none, so the year is an assumption:
    #: a loose "20xx" found elsewhere in the text, or the current year (#1457).
    year_guessed: bool
    raw_main_line: str    # original (pre-whitespace-collapse) transaction start line
    description_raw: str  # extracted from start line; filled from detail lines if absent
    raw_amount: Decimal | None   # always stored as the absolute value
    amount_line: int | None    # line number where the amount was found
    is_credit: bool | None     # True=credit, False=debit, None=unknown (fallback sign)
    detail_lines: list[tuple[int, str]] = field(default_factory=list)
    #: Each detail line as the file printed it, columns kept: a field cut across two lines is
    #: joined by where the cut fell (#1543).
    detail_raw: dict[int, str] = field(default_factory=dict)
    #: The detail line `description_raw` came from where the start line had none (the split
    #: layouts), else 0. The lines under the booking are the ones after it.
    kind_line: int = 0
    #: The shared rule refused the amount on the booking line (#1576): the row is a sentence in
    #: `skipped`, never a transaction.
    refused: bool = False


#: ONE FILE, ONE ACCOUNT (#1348, #1455, #1796): a CAMT.053, MT940 or OFX file holding statements
#: for more than one account is refused before a row is read, with this sentence — the designer's of
#: 1 October 2026 (#1885). The import dialog recognises it and shows it in the reader's language.
TWO_ACCOUNTS_REFUSAL = "This file contains two accounts. Export them separately from your bank."
_IBAN_RE = re.compile(r"\bNL\d{2}[A-Z]{4}\d{10}\b")
_DATE_RE = re.compile(
    r"\b(\d{1,2}[-/]\d{1,2}(?:[-/](?:\d{2}|\d{4}))?)\b|\b(\d{4}-\d{2}-\d{2})\b"
)
_AMOUNT_RE = re.compile(
    r"(?<!\d)([+-]?\d{1,3}(?:\.\d{2,3})+,\d{0,2}|[+-]?\d+,\d{0,2}|[+-]?\d+\.\d{2})(?!\d)"
)
_AMOUNT_ONLY_RE = re.compile(
    r"^\(?\s*[+-]?\d[\d.]*,\d{0,2}[A-Za-z]?\s*\)?$"
)
_DEBIT_RE = re.compile(r"\b(af|debet|dbit)\b", flags=re.IGNORECASE)
_CREDIT_RE = re.compile(r"\b(bij|credit|crdt)\b", flags=re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(20\d{2})\b")

# State machine helpers
_PAGE_NOISE_RE = re.compile(
    r"Rekeningafschrift|PRIVEREKENING|"
    r"\bBlad\s+\d|\bVolgnr\b|"
    r"Soort rekening|"  # allow-dutch: ABN AMRO bank statement page-noise marker
    r"Tel:\s+0\d{3}|Internet:\s+www\.",
    re.IGNORECASE,
)
# THE DETAILS UNDER A BOOKING (#1543). Each is a labelled field ("Naam: …"), one string printed in
# lines of 32 characters and cut inside a word as often as between two. The labels are the ones
# `sepa_remittance` reads from a bank link's remittance.
_DETAIL_LABEL_RE = re.compile(
    r"^(IBAN|BIC|Naam|Omschrijving|Kenmerk|Machtiging|Incassant|Voor):\s*",  # allow-dutch: ABN AMRO detail labels
    re.IGNORECASE,
)
_DETAIL_WIDTH = 32
# The interest date that opens a booking's first detail line: "(dd-mm)".
_INTEREST_DATE_RE = re.compile(r"^\s*\(\d{2}-\d{2}\)")
# An IBAN of any country; its check digits are verified where it is read.
_ANY_IBAN_RE = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
# An amount as a statement prints one, "4,95" or "1.234,56": never part of a description (#1543).
_PRINTED_AMOUNT_RE = re.compile(r"(?<![\d.,])\d+(?:\.\d{3})*,\d{2}(?!\d)")
# The bank's own bookings, its costs and the interest settlement: the bank is their counterparty.
_BANK_BOOKING_RE = re.compile(r"\babn\s*amro\s+bank\b|\brente?afsluit", re.IGNORECASE)
_BANK_COUNTERPARTY = "ABN AMRO Bank N.V."
# A card payment (BEA) or a cash withdrawal (GEA): its first detail line is the shop and the card,
# "(dd-mm) Shop,PAS123"...
_CARD_PAYMENT_RE = re.compile(r"^(?:BEA|GEA)\b", re.IGNORECASE)
_CARD_NUMBER_RE = re.compile(r",\s*PAS\s*\d+\s*$", re.IGNORECASE)
# ...and a later one the moment of payment, its year included: "NR:XXXXXX dd.mm.yy/hh.mm" (#1542).
_CARD_PAYMENT_STAMP_RE = re.compile(r"\b(\d{2})\.(\d{2})\.(\d{2})/\d{2}\.\d{2}\b")
# The statement date: its label, and a full date beside it or on the line under it (#1542). Its
# month is read as well as its year (#1575).
_STATEMENT_DATE_LABEL_RE = re.compile(r"datum\s+afsch\w*", re.IGNORECASE)
_FULL_DATE_RE = re.compile(r"\b\d{1,2}[-/](\d{1,2})[-/](\d{2,4})\b")
# The statement's own totals (#1544). The first page prints them as it prints the statement date,
# as a table: the four labels on one line and their amounts on the line under it, each amount
# starting in its label's first column (the owner's statement: one such line, 4 of 4 amounts). The
# labels read "Totaal afgeschreven" and "Totaal bijgeschreven"; the short forms are accepted too.
# A minus before or after an amount makes it negative; a statement below zero was not measured.
_STATEMENT_TOTAL_LABELS = {
    "opening": re.compile(r"\bvorig\s+saldo\b", re.IGNORECASE),  # allow-dutch: header label
    "closing": re.compile(r"\bnieuw\s+saldo\b", re.IGNORECASE),  # allow-dutch: header label
    "out": re.compile(r"\btotaal\s+af(?:geschreven)?\b", re.IGNORECASE),
    "in": re.compile(r"\btotaal\s+bij(?:geschreven)?\b", re.IGNORECASE),
}
_STATEMENT_TOTAL_RE = re.compile(r"(?<![\d.,-])-?\d{1,3}(?:\.\d{3})*,\d{2}(?![\d,])-?")

class AbnAmroTextParser:
    bank_key = "abn_amro_text"
    bank_name = "ABN AMRO"
    _keywords = (
        "abn amro",
        "abn-amro",
        "abnamro",
        "bic: abnanl",
        "abnanl2a",
        "abnmro",
        "abnl2a",
    )

    @classmethod
    def matches(cls, text: str) -> bool:
        # A large ING CSV very often MENTIONS "ABN AMRO" in a counterparty name/description, which
        # would otherwise greedily route it here (and then fail with "No ABN AMRO rows"). The ING
        # CSV has a precise header signature — never claim a file that looks like one.
        if IngCsvParser.matches(text):
            return False
        # The same for another bank's rows (#1076, F17): pasted from a web page or a spreadsheet,
        # their first line names a date and an amount column, and a payment to an ABN AMRO mortgage
        # in one of them does not make them an ABN AMRO statement.
        if GenericCsvParser.matches(text):
            return False
        lowered = text.lower()
        return any(keyword in lowered for keyword in cls._keywords)

    def parse(self, text: str) -> ParsedBankStatement:
        account_iban = self._extract_account_iban(text)
        skipped: list[str] = []
        transactions = self._extract_transactions(text, skipped)
        # A statement whose only rows were refused says so, rather than that it holds none (#1576).
        if not transactions and not skipped:
            raise ValueError("No ABN AMRO transaction rows detected in file.")
        return ParsedBankStatement(
            bank_key=self.bank_key,
            bank_name=self.bank_name,
            account_iban=account_iban,
            transactions=transactions,
            skipped=skipped,
            totals=self._statement_totals(text, transactions),
        )

    def _extract_account_iban(self, text: str) -> str | None:
        match = _IBAN_RE.search(text)
        if not match:
            return None
        return match.group(0).upper()

    def _extract_transactions(
        self, text: str, skipped: list[str]
    ) -> list[BankStatementTransaction]:
        """State machine parser: SCANNING ↔ COLLECTING over the raw text lines.

        SCANNING  — between transactions; looks for the next transaction start.
        COLLECTING — accumulates every line belonging to the current transaction
                     block until a new transaction start (or end-of-file) is seen.

        The Boekdatum column header is used to calibrate the debit/credit column
        boundary (credit_col_start) for pdftotext -layout output.  Page-noise lines
        are skipped in all states so that page breaks cannot corrupt ongoing blocks.

        A booking line whose amount the shared rule refuses is no row (#1576): its sentence goes
        to `skipped`, no later line's amount is taken in its place, and the lines under it are
        read as they are under any booking line that carried its amount.
        """
        rows: list[BankStatementTransaction] = []
        statement_year, statement_month, year_from_header = self._extract_statement_year(text)
        credit_col_start: int | None = None
        header_in_columns = False
        state = _ParseState.SCANNING
        current_block: _TxBlock | None = None
        # Year-rollback tracking, only where the header states no date (#1575): ABN AMRO
        # statements are sorted newest-first. When the month *increases* as we read downward
        # (e.g. Jan→Dec), we are crossing a year boundary and must decrement the inferred year by 1.
        current_year: int | None = statement_year
        prev_month: int | None = None
        # OCR pre-amount: some extraction tools place the right-column amount
        # *before* the left-column date/description for the same transaction.
        pending_ocr_amount: tuple[Decimal, int] | None = None  # (abs_amount, lineno)

        for line_number, raw_line in enumerate(io.StringIO(text), start=1):
            raw_stripped = raw_line.rstrip("\n\r")
            line = " ".join(raw_line.strip().split())
            if not line:
                continue

            # ── Column header: calibrate debit/credit boundary, on every page, without changing
            # state, so mid-transaction page breaks are handled.
            if "Boekdatum" in raw_stripped and "Bedrag bij" in raw_stripped:
                credit_col_start = raw_stripped.index("Bedrag bij")
                # ONLY A HEADER SET OUT IN COLUMNS SIGNS A ROW BY ITS COLUMN (#1619).
                # `pdftotext -layout` puts runs of spaces between the labels; OCR and the dialog's
                # paste box put one, in the rows too, so a line's length says nothing about its
                # column. Under a header without such a run a row takes its sign from a debit or
                # credit marker, or says that it was guessed.
                labels = raw_stripped[raw_stripped.index("Boekdatum") : credit_col_start]
                header_in_columns = "  " in labels
                pending_ocr_amount = None  # stale pre-amounts from previous page
                continue

            if line == "(Rentedatum)":
                continue

            if _PAGE_NOISE_RE.search(line):
                continue

            # A line starts a new transaction when it begins with a valid date
            # pattern and does NOT start with "(" (which marks rentedatum lines).
            date_match = _DATE_RE.match(line)
            if date_match is not None and not line.startswith("("):
                try:
                    booking_date, year_inferred = self._parse_date(
                        date_match.group(0),
                        fallback_year=current_year,
                        statement_month=statement_month,
                    )
                except ValueError:
                    # Spurious match (e.g. decimal "13.42" misread as date).
                    if state == _ParseState.COLLECTING and current_block is not None:
                        current_block.detail_lines.append((line_number, line))
                    continue

                # Year-rollback (see above). Not where the header states its month: `_parse_date`
                # dated the row from it already (#1575).
                if (
                    year_inferred
                    and statement_month is None
                    and prev_month is not None
                    and booking_date.month > prev_month
                ):
                    current_year = (current_year or booking_date.year) - 1
                    booking_date = booking_date.replace(year=current_year)
                if year_inferred:
                    prev_month = booking_date.month

                if current_block is not None:
                    tx = self._emit_tx_block(current_block)
                    if tx is not None:
                        rows.append(tx)

                # Expire a pending OCR amount if it is too far away.
                if pending_ocr_amount is not None and line_number - pending_ocr_amount[1] > 5:
                    pending_ocr_amount = None

                # Extract inline amount + description (normal for pdftotext -layout).
                raw_amount: Decimal | None = None
                amount_line: int | None = None
                is_credit: bool | None = None
                description_raw: str = ""
                refused = False

                amt_m = self._pick_amount_match(line, after_index=date_match.end())
                if amt_m is not None:
                    try:
                        raw_amount = self._parse_amount(amt_m.group(1)).copy_abs()
                        amount_line = line_number
                        if credit_col_start is not None and header_in_columns:
                            is_credit = len(raw_stripped) >= credit_col_start
                        else:
                            signed_amt, signed = self._apply_direction_sign(
                                line, raw_amount, amt_m
                            )
                            if signed:
                                is_credit = signed_amt >= 0
                    except ValueError as exc:
                        # REFUSED, NOT READ ANOTHER WAY (#1576): the row goes with a sentence rather
                        # than taking the amount of a later line. The rule's own sentence for a
                        # figure that reads two ways; for any other it refuses, such as a magnitude
                        # no float holds (money is finite, #1624), one that never repeats the figure.
                        reason = (
                            str(exc)
                            if isinstance(exc, AmbiguousAmount)
                            else "the amount could not be read"
                        )
                        skipped.append(f"line {line_number}: {reason}")
                        refused = True
                    description_raw = line[date_match.end() : amt_m.start()].strip(" -;|,")
                else:
                    description_raw = line[date_match.end() :].strip(" -;|,")

                if self._is_continuation_line(description_raw):
                    description_raw = ""

                # Fall back to a pending OCR pre-amount if no inline amount found.
                if raw_amount is None and pending_ocr_amount is not None:
                    raw_amount = pending_ocr_amount[0]
                    amount_line = pending_ocr_amount[1]
                pending_ocr_amount = None

                current_block = _TxBlock(
                    start_line=line_number,
                    booking_date=booking_date,
                    year_inferred=year_inferred,
                    year_guessed=year_inferred and not year_from_header,
                    raw_main_line=raw_stripped,
                    description_raw=description_raw,
                    raw_amount=raw_amount,
                    amount_line=amount_line,
                    is_credit=is_credit,
                    refused=refused,
                )
                state = _ParseState.COLLECTING
                continue

            if state == _ParseState.COLLECTING and current_block is not None:
                amt_result = self._parse_amount_only_line(line)
                if amt_result is not None:
                    # A refused booking line carried its amount, so an amount under it is the
                    # next row's, as under any booking line that carried one (#1576).
                    if current_block.raw_amount is None and not current_block.refused:
                        current_block.raw_amount = amt_result[0].copy_abs()
                        current_block.amount_line = line_number
                        if credit_col_start is not None and header_in_columns:
                            current_block.is_credit = len(raw_stripped) >= credit_col_start
                        elif amt_result[1]:  # explicit sign marker (e.g. "3.37D")
                            current_block.is_credit = amt_result[0] >= 0
                    else:
                        # Block already has its amount — buffer for next transaction.
                        pending_ocr_amount = (amt_result[0].copy_abs(), line_number)
                    continue  # amount lines are not added to detail_lines

                # Fill description from the first valid non-metadata detail line.
                if not current_block.description_raw and not self._is_continuation_line(line):
                    if credit_col_start is not None:
                        # Structured layout mode: accept any non-rentedatum line.
                        if not line.startswith(")"):
                            current_block.description_raw = line
                    elif self._looks_like_transaction_description(line):
                        current_block.description_raw = line
                    if current_block.description_raw:
                        current_block.kind_line = line_number

                current_block.detail_lines.append((line_number, line))
                current_block.detail_raw[line_number] = raw_stripped

            elif state == _ParseState.SCANNING:
                # Before any transaction: capture standalone OCR pre-amounts.
                amt_result = self._parse_amount_only_line(line)
                if amt_result is not None:
                    pending_ocr_amount = (amt_result[0].copy_abs(), line_number)

        if current_block is not None:
            tx = self._emit_tx_block(current_block)
            if tx is not None:
                rows.append(tx)

        return rows

    def _emit_tx_block(self, block: _TxBlock) -> BankStatementTransaction | None:
        """Post-process a completed _TxBlock into a BankStatementTransaction.

        Returns None when the block lacks the minimum required fields (amount or
        description), which can happen for header or noise fragments, and for a block whose
        amount the shared rule refused, which `skipped` already names (#1576).
        """
        if block.refused:
            return None
        raw_amount = block.raw_amount
        amount_line = block.amount_line
        is_credit = block.is_credit

        if raw_amount is None:
            for ln, detail in block.detail_lines:
                amt = self._parse_amount_only_line(detail)
                if amt is not None:
                    raw_amount = amt[0].copy_abs()
                    amount_line = ln
                    if amt[1]:  # explicit sign marker
                        is_credit = amt[0] >= 0
                    break

        if raw_amount is None or not block.description_raw:
            return None

        if is_credit is not None:
            amount = raw_amount if is_credit else raw_amount.copy_negate()
            sign_inferred = False
        else:
            amount, sign_inferred = self._finalize_amount_sign(
                raw_amount, False, block.description_raw
            )

        # THE DETAILS (#1543): the labelled fields, and the first line under the booking without
        # its interest date and card number, which is a card payment's shop or the bank's own
        # cost line. A labelled line is no such line.
        fields = self._detail_fields(block)
        first_line: str | None = None
        for line_number, text in block.detail_lines:
            body = _INTEREST_DATE_RE.sub("", text).strip()
            if line_number > block.kind_line and body:
                if not _DETAIL_LABEL_RE.match(body):
                    first_line = _CARD_NUMBER_RE.sub("", body).strip() or None
                break

        # Any country's IBAN where its check digits hold (#1543): a payment service's is often foreign.
        counterparty_iban: str | None = None
        iban = _ANY_IBAN_RE.match(fields.get("iban", "").upper())
        if iban and int("".join(str(int(ch, 36)) for ch in iban[0][4:] + iban[0][:4])) % 97 == 1:
            counterparty_iban = iban[0]
        counterparty_name = self._counterparty_name(block, fields, first_line)

        # THE PAYMENT'S OWN TEXT IS THE DESCRIPTION (#1543, the owner's order of 25 September 2026):
        # "Omschrijving:", else "Naam:", else the first line under the booking, else the booking
        # line itself, and never a source with an amount in it. `block.description_raw` stays the
        # kind of booking ("SEPA iDEAL"): the sign hint and the description score read it. A cash
        # withdrawal keeps its booking line: the "GEA" files it as cash (`is_cash_withdrawal`).
        first = None if is_cash_withdrawal(block.description_raw) else first_line
        description = next(
            (
                source
                for source in (fields.get("omschrijving"), fields.get("naam"), first)
                if source and not _PRINTED_AMOUNT_RE.search(source)
            ),
            block.description_raw,
        )

        # Source lines: the transaction start line + amount line (if different).
        extras = [] if amount_line is None else [amount_line]
        src: list[int] = sorted(set([block.start_line] + extras))
        raw_excerpts: list[str] = [block.raw_main_line, *(t for _, t in block.detail_lines[:2])]

        # THE CARD PAYMENT STATES ITS OWN YEAR (#1542). A row printed as day and month has a
        # derived year; a card payment also carries the moment it was paid, year included. That
        # year is read, not guessed, header or no header. Where it puts the booking in another
        # year than the derived one it wins, and the row says so: that is also the year boundary
        # the month rollback in `_extract_transactions` cannot see, a January statement that
        # opens on a December row, where the header states no date to derive it from (#1575).
        booking_date = block.booking_date
        year_guessed = block.year_guessed
        year_from_card = False
        if block.year_inferred:
            stamped = self._booking_date_from_card_payment(block)
            if stamped is not None:
                year_guessed = False
                year_from_card = stamped.year != booking_date.year
                booking_date = stamped

        # merchant_clean derives from the actual counterparty name when available,
        # otherwise falls back to the payment-method description_raw.
        merchant_clean = self._clean_merchant_name(counterparty_name or block.description_raw)
        evidence = self._make_evidence(
            source_lines=src,
            raw_excerpts=raw_excerpts[:3],
            year_guessed=year_guessed,
            year_from_card=year_from_card,
            sign_inferred=sign_inferred,
            desc_is_known_pattern=self._looks_like_transaction_description(
                block.description_raw
            ),
        )

        return BankStatementTransaction(
            line_number=block.start_line,
            booking_date=booking_date,
            description_raw=description,
            merchant_clean=merchant_clean,
            amount=amount,
            counterparty_iban=counterparty_iban,
            counterparty_name=counterparty_name,
            # The block as extracted, start line first. Not the start line alone: in the split
            # layouts that line is the bare date, and two same-day movements of one amount would
            # share it — the details are what tell them apart.
            raw_line="\n".join([block.raw_main_line, *(t for _, t in block.detail_lines)]),
            evidence=evidence,
        )


    def _detail_fields(self, block: _TxBlock) -> dict[str, str]:
        """The labelled fields under a booking, by label in lower case (#1543).

        A field runs on under its label for as long as each line fills the width, so a line that
        falls short ends it: the lines of a card payment, or what follows the last booking, are
        never read into one. Where a line filled all 32 characters and the next starts in the
        label's column, the cut fell inside a word and the two join as they stand; anywhere else
        a space fell on the cut, and one goes back. The columns are the file's, as
        `pdftotext -layout` printed them.
        """
        fields: dict[str, str] = {}
        current: str | None = None
        column = width = 0
        for line_number, text in block.detail_lines:
            raw = block.detail_raw.get(line_number, text).rstrip()
            interest_date = _INTEREST_DATE_RE.match(raw)
            body = raw[interest_date.end() :] if interest_date else raw
            start = len(raw) - len(body.lstrip())
            value = " ".join(body.split())
            label = _DETAIL_LABEL_RE.match(value)
            if label:
                key = label.group(1).lower()
                current = None if key in fields else key
                if current is not None:
                    fields[current] = value[label.end() :]
                column = start
            elif (
                current is not None
                and value
                and width >= _DETAIL_WIDTH - 1
                and start - column in (0, 1)
            ):
                joint = "" if width == _DETAIL_WIDTH and start == column else " "
                fields[current] += joint + value
            else:
                current = None
            width = len(raw) - column
        return {key: value.strip() for key, value in fields.items() if value.strip()}

    def _counterparty_name(
        self, block: _TxBlock, fields: dict[str, str], first_line: str | None
    ) -> str | None:
        """The "Naam:" field; else a card payment's shop; else the bank, on a booking of its own.

        The shop is read on a card payment only (#1543). Read from any first line that opened
        with an interest date, it made the bank's cost line the counterparty, amount and all.
        """
        if fields.get("naam"):
            return fields["naam"]
        if first_line and _CARD_PAYMENT_RE.match(block.description_raw):
            return first_line
        if _BANK_BOOKING_RE.search(block.description_raw):
            return _BANK_COUNTERPARTY
        return None

    def _booking_date_from_card_payment(self, block: _TxBlock) -> date | None:
        """The booking's day and month in the year its card payment's stamp gives (#1542).

        A booking follows its payment by a day or two, so the year is the one that puts the
        booking nearest the moment of payment: paid on 31 December and booked on 2 January lands
        in the new year, where the stamp's own year would date it a year early. None when the
        row carries no stamp.
        """
        for text in (block.raw_main_line, *(detail for _, detail in block.detail_lines)):
            match = _CARD_PAYMENT_STAMP_RE.search(text)
            if match is None:
                continue
            day, month, year = map(int, match.groups())
            try:
                paid = date(self._normalize_year(year), month, day)
            except ValueError:
                continue
            nearest: date | None = None
            for candidate_year in (paid.year - 1, paid.year, paid.year + 1):
                try:
                    booked = block.booking_date.replace(year=candidate_year)
                except ValueError:  # 29 February, in a year that has none
                    continue
                if nearest is None or abs((booked - paid).days) < abs((nearest - paid).days):
                    nearest = booked
            return nearest
        return None

    def _make_evidence(
        self,
        source_lines: list[int],
        raw_excerpts: list[str],
        *,
        year_guessed: bool,
        year_from_card: bool,
        sign_inferred: bool,
        desc_is_known_pattern: bool,
    ) -> ParseEvidence:
        warnings: list[str] = []
        if year_guessed:
            warnings.append("date_year_guessed")
        if year_from_card:
            warnings.append("date_year_from_card_payment")
        if sign_inferred:
            warnings.append("sign_inferred_from_description")
        # The booking line is no kind of booking this parser knows (#1544).
        if not desc_is_known_pattern:
            warnings.append("description_kind_unknown")
        if len(source_lines) > 1:
            warnings.append("multiline_transaction")

        # A YEAR THE HEADER STATES IS READ, NOT GUESSED (#1457): it is as sure as the day beside it.
        # A year the header does not state is an assumption, and costs enough to be seen, with a
        # warning the dialog turns into a sentence naming the year it assumed.
        date_conf = 0.5 if year_guessed else 1.0
        sign_conf = 0.75 if sign_inferred else 1.0
        desc_conf = 1.0 if desc_is_known_pattern else 0.8
        amount_conf = 1.0
        overall = round((date_conf + amount_conf + sign_conf + desc_conf) / 4.0, 3)

        return ParseEvidence(
            source_lines=source_lines,
            raw_line_excerpt="\n".join(r for r in raw_excerpts if r),
            parse_strategy="text-layer",
            confidence=overall,
            warnings=warnings,
            field_confidence=FieldConfidence(
                booking_date=date_conf,
                amount=amount_conf,
                sign=sign_conf,
                description=desc_conf,
            ),
        )



    def _extract_statement_year(self, text: str) -> tuple[int | None, int | None, bool]:
        """The statement year and month, and whether its header states them (#1457, #1575).

        Only the "Datum afschrift" date is the header's. `pdftotext -layout` prints the header as
        a table, the labels on one line and their values on the line under it (#1542: 17 of 17
        pages of a real statement, not one with the date beside its label), so the date is read
        on the next line that has text, in columns that overlap the label's; a date beside the
        label is read as before. The fallback, the first "20xx" anywhere in the text, is still
        used because it is usually right, but nothing ties that number to this statement, so a
        row dated by it is as much an assumption as one dated by the clock. It gives no month:
        only the header's date does.
        """
        lines = text.splitlines()
        for index, raw_line in enumerate(lines):
            line = " ".join(raw_line.split())
            if not line:
                continue
            lowered = line.lower()
            if "datum" in lowered and "afsch" in lowered:
                match = _FULL_DATE_RE.search(line)
                if match:
                    return self._normalize_year(int(match.group(2))), int(match.group(1)), True
                label = _STATEMENT_DATE_LABEL_RE.search(raw_line)
                if label is None:
                    continue
                below = next((later for later in lines[index + 1 :] if later.strip()), "")
                for value in _FULL_DATE_RE.finditer(below):
                    if value.start() < label.end() and value.end() > label.start():
                        return self._normalize_year(int(value.group(2))), int(value.group(1)), True

        match = _YEAR_RE.search(text)
        if match:
            return int(match.group(1)), None, False
        return None, None, False

    def _statement_totals(
        self, text: str, rows: list[BankStatementTransaction]
    ) -> StatementTotals | None:
        """The four totals the header states, beside the sums of the rows read (#1544).

        `pdftotext -layout` prints them as it prints the statement date (#1542): the labels on one
        line and the amounts on the next line that has text, each amount in columns that overlap
        its label's. Anything but all four and there is no check: a check on three of them would
        say more than it knows.
        """
        lines = text.splitlines()
        for index, raw_line in enumerate(lines):
            labels: dict[str, re.Match[str]] = {}
            for name, pattern in _STATEMENT_TOTAL_LABELS.items():
                found = pattern.search(raw_line)
                if found is not None:
                    labels[name] = found
            if len(labels) < len(_STATEMENT_TOTAL_LABELS):
                continue
            below = next((later for later in lines[index + 1 :] if later.strip()), "")
            stated: dict[str, Decimal] = {}
            for name, label in labels.items():
                for value in _STATEMENT_TOTAL_RE.finditer(below):
                    if value.start() < label.end() and value.end() > label.start():
                        amount = parse_statement_amount(value.group(0).strip("-"), dutch=True)
                        stated[name] = amount.copy_negate() if "-" in value.group(0) else amount
                        break
            if len(stated) < len(labels):
                return None
            return StatementTotals(
                stated_out=stated["out"].copy_abs(),
                stated_in=stated["in"].copy_abs(),
                read_out=sum((tx.amount.copy_negate() for tx in rows if tx.amount < 0), Decimal(0)),
                read_in=sum((tx.amount for tx in rows if tx.amount > 0), Decimal(0)),
                opening=stated["opening"],
                closing=stated["closing"],
            )
        return None

    def _parse_amount_only_line(self, line: str) -> tuple[Decimal, bool] | None:
        if not _AMOUNT_ONLY_RE.match(line):
            return None

        token = line.strip().strip("()").strip()
        if not token or "-" in token or "/" in token:
            return None

        lowered = token.lower()
        debit_marker = bool(_DEBIT_RE.search(lowered)) or lowered.endswith("d")
        credit_marker = bool(_CREDIT_RE.search(lowered))

        token = re.sub(r"[^0-9,\.\-+]", "", token)
        if not token or not any(ch.isdigit() for ch in token):
            return None

        amount = self._parse_amount(token)
        if debit_marker:
            return (amount.copy_abs().copy_negate(), True)
        if credit_marker:
            return (amount.copy_abs(), True)
        return (amount, False)

    def _pick_amount_match(self, line: str, after_index: int) -> re.Match[str] | None:
        candidates = [m for m in _AMOUNT_RE.finditer(line) if m.start() > after_index]
        if not candidates:
            return None
        # Use the right-most amount to avoid matching street numbers in descriptions.
        return candidates[-1]

    def _parse_date(
        self, raw: str, fallback_year: int | None, statement_month: int | None = None
    ) -> tuple[date, bool]:
        """Returns (parsed_date, year_was_inferred) — True when year came from context.

        A day and month on a statement whose header states its month take the ICS reader's rule
        (#1575): a month after the header's is the year before, so a January statement that opens
        on a 31 December row dates it in December of the year before. The year is settled before
        the date is built, so a 29 February of the year before is not lost as a spurious match.
        """
        token = raw.strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", token):
            return date.fromisoformat(token), False

        token = token.replace("/", "-")
        parts = token.split("-")
        if len(parts) == 2:
            day, month = (int(parts[0]), int(parts[1]))
            year = fallback_year or today_local().year
            if statement_month is not None and month > statement_month:
                year -= 1
            return date(year, month, day), True

        if len(parts) == 3:
            day, month = (int(parts[0]), int(parts[1]))
            year = self._normalize_year(int(parts[2]))
            return date(year, month, day), False

        raise ValueError(f"Unsupported date token: {raw}")

    def _normalize_year(self, raw_year: int) -> int:
        if raw_year >= 1000:
            return raw_year
        return 2000 + raw_year

    def _finalize_amount_sign(self, amount: Decimal, signed: bool, description_hint: str) -> tuple[Decimal, bool]:
        """Returns (final_amount, sign_was_inferred) — True for any sign the file does not state."""
        if signed or amount <= 0:
            return amount, False

        if self._looks_like_debit(description_hint):
            return amount.copy_abs().copy_negate(), True
        # Money in is as much a guess as money out (#1619).
        return amount, True

    def _parse_amount(self, raw: str) -> Decimal:
        """The rule every import shares, read as a Dutch statement (#1576).

        This reader kept a rule of its own that guessed at a zero OCR dropped: "2.50,0" became
        2.500 and "12.34,5" 12.340,50. The shared rule reads what is printed, 250 and 1234.5, and
        the header's totals (#1544) are where a misread shows. A figure it cannot read raises, and
        a decimal point ("12.50") is one: a Dutch statement never writes it.
        """
        return parse_statement_amount(raw, dutch=True)

    def _apply_direction_sign(
        self,
        line: str,
        amount: Decimal,
        amount_match: re.Match[str] | None,
    ) -> tuple[Decimal, bool]:
        if amount_match is None:
            trailing = line
            leading = line
        else:
            trailing = line[amount_match.end():]
            leading = line[max(0, amount_match.start() - 24):amount_match.start()]

        if _DEBIT_RE.search(trailing) or _DEBIT_RE.search(leading):
            return (amount.copy_abs().copy_negate(), True)
        if _CREDIT_RE.search(trailing) or _CREDIT_RE.search(leading):
            return (amount.copy_abs(), True)
        return (amount, False)

    def _looks_like_transaction_description(self, description: str) -> bool:
        lowered = description.lower()
        if not lowered:
            return False

        if any(
            lowered.startswith(prefix)
            for prefix in (
                "iban:",
                "bic:",
                "naam:",
                "omschrijving:",
                "kenmerk:",
                "rekeningnummer",
                "soort rekening",  # allow-dutch: ABN AMRO statement column label
                "boekdatum",
                "bedrag",
            )
        ):
            return False

        markers = (
            "sepa",
            "bea",
            "gea",
            "geldautomaat",
            "acceptgiro",
            "chipknip",
            "telefonische",
            "incasso",
            "ideal",
            "abn amro bank",
            "rentafsluit",
            "renteafsluit",
            "insparen",
            "salary",
            "salaris",
            "refund",
            "terugboeking",
        )
        return bool(any(marker in lowered for marker in markers))

    def _is_continuation_line(self, description: str) -> bool:
        """Returns True when the line is a known non-transaction continuation or header line."""
        lowered = description.lower()
        return not lowered or any(
            lowered.startswith(prefix)
            for prefix in (
                "iban:",
                "bic:",
                "naam:",
                "omschrijving:",
                "kenmerk:",
                "rekeningnummer",
                "soort rekening",  # allow-dutch: ABN AMRO statement column label
                "boekdatum",
                "bedrag",
                "privelimiet",
                "privélimiet",
                "datum afschrift",
                # Rentedatum continuation: "(DD-MM) <merchant name>" after date-RE
                # matches the inner date — description starts with ")"
                ")",
            )
        )

    def _looks_like_debit(self, description_hint: str) -> bool:
        lowered = description_hint.lower()
        if any(marker in lowered for marker in ("terugboeking", "refund", "salary", "salaris")):
            return False
        if _CREDIT_RE.search(lowered):
            return False

        return any(
            marker in lowered
            for marker in (
                "bea",
                "ideal",
                "incasso",
                "periodiek",
                "rentafsluit",
                "renteafsluit",
            )
        )

    def _clean_merchant_name(self, raw_description: str) -> str:
        cleaned = raw_description
        cleaned = re.sub(r"\bBEA\b,?", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\bBetaalpas\b", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\bPAS\s*\d{2,6}\b", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\bNR[:\s]*[A-Z0-9-]{4,}\b", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\b\d{2}:\d{2}(?::\d{2})?\b", "", cleaned)
        cleaned = re.sub(
            r"\b(?:transactie|transaction)(?:nummer|no)?[:\s#-]*\d+\b",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;-|")
        cleaned = strip_payment_metadata(cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;-|")
        return cleaned or raw_description.strip()


class AmbiguousAmount(ValueError):
    """An amount that reads two ways, refused rather than guessed (#1348)."""


AMBIGUOUS_AMOUNT_MESSAGE = (
    "the amount can be read two ways (a point or a comma before exactly three digits is a thousands "
    "separator in one format and a decimal sign in another), so the row was not imported"
)

UNKNOWN_DIRECTION_MESSAGE = (
    "the direction column says neither money in nor money out (such as Af or Bij, Debit or "
    "Credit), so the row was not imported rather than signed by a guess"
)

_THOUSANDS_GROUPS = re.compile(r"^\d{1,3}(\.\d{3})+$")


#: The least magnitude `float()` rounds to an infinity, exactly.
_FLOAT_OVERFLOW = Decimal(2**1024 - 2**970)
#: An adjusted exponent below which `float()` gives a zero: the least float is about 4.9e-324.
_FLOAT_UNDERFLOW = -400
#: Significant digits kept exact. Past them the amount is its float, as before #1852: rounding a
#: coefficient takes time that grows with the square of its digits, and a million of them in one
#: uploaded `<Amt>` held the backend for most of a minute.
_EXACT_DIGITS = 40


def within_float_range(amount: Decimal) -> Decimal:
    """`amount` as it is, or `ValueError` where no float holds it (#1624): refused where it is read,
    so the row is skipped with its sentence rather than failing the whole import at the writer.

    An exponent below `_FLOAT_UNDERFLOW` comes back as a zero with its sign: the float of its text
    was that zero before #1852, and an exact read of "1E-999999999" builds a power of ten with a
    billion digits, which held the backend for minutes. A coefficient longer than `_EXACT_DIGITS`
    comes back as the shortest text of its float, the figure it was stored and shown as before."""
    if not amount.is_finite() or amount.copy_abs() >= _FLOAT_OVERFLOW:
        raise ValueError("an amount past what a float holds")
    if amount.adjusted() < _FLOAT_UNDERFLOW:
        return Decimal(0).copy_sign(amount)
    if len(amount.as_tuple().digits) > _EXACT_DIGITS:
        return Decimal(repr(float(amount)))
    return amount


def parse_statement_amount(raw: str, *, dutch: bool) -> Decimal:
    """`parse_statement_amount_exact`, bounded by `within_float_range`: "1e999" fails the row closed
    rather than becoming an infinity that serialises to null and deletes the amount."""
    exact = parse_statement_amount_exact(raw, dutch=dutch)
    try:
        return within_float_range(exact)
    except ValueError:
        raise ValueError(f"amount out of range: {raw!r}") from None


def parse_statement_amount_exact(raw: str, *, dutch: bool) -> Decimal:
    """One rule for every imported amount — the ING reader, another bank's CSV, the one-step route
    — read into a `Decimal`, exactly, through the money core (#1848).

    THE OWNER'S RULING OF 24 SEPTEMBER 2026 (#1348): in a Dutch statement a point is a thousands
    separator, so "1.234" is one thousand two hundred and thirty-four; where the format is not known
    (another bank's CSV, the one-step import), a separator before exactly three digits is a thousands
    sign in one convention and a decimal in the other, and that row is refused with a sentence —
    never a silent choice. Before this, "1.234" was 1.234 everywhere: a thousand euros imported as
    one euro twenty-three.

    Unchanged: both separators present means the last one is the decimal; a currency sign and a
    space are ignored; parentheses make it negative, and with a sign beside them it reads two ways
    (#1962). What is left must be a number written out (`decimal_from_text`); NaN, infinity, an
    underscore between digits and the digits of another script, which `float()` read, are refused.
    """
    s = raw.strip().replace("\u00a0", " ")
    for sym in ("EUR", "eur", "€", "$", "USD", "usd"):
        s = s.replace(sym, "")
    s = s.strip()
    if not s:
        raise ValueError("empty amount")
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1]
    s = s.replace(" ", "")
    sign = ""
    if s[:1] in "+-":
        if negative:
            raise AmbiguousAmount(
                "the amount stands in parentheses and carries a sign as well, so it reads as "
                "money in and as money out, and the row was not imported"
            )
        sign, s = s[:1], s[1:]
    if "," in s and "." in s:
        # The last-occurring separator is the decimal separator.
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "." in s:
        if _THOUSANDS_GROUPS.match(s) and (dutch or s.count(".") > 1):
            s = s.replace(".", "")          # 1.234 in a Dutch statement; 1.234.567 in any
        elif dutch or (s.count(".") == 1 and len(s) - s.rfind(".") - 1 == 3):
            # A Dutch statement never writes a decimal point; elsewhere "1.234" reads two ways.
            raise AmbiguousAmount(AMBIGUOUS_AMOUNT_MESSAGE)
    elif "," in s:
        if s.count(",") > 1:
            if dutch or not re.match(r"^\d{1,3}(,\d{3})+$", s):
                raise AmbiguousAmount(AMBIGUOUS_AMOUNT_MESSAGE)
            s = s.replace(",", "")          # 12,345,678 outside a Dutch statement
        elif not dutch and len(s) - s.rfind(",") - 1 == 3:
            raise AmbiguousAmount(AMBIGUOUS_AMOUNT_MESSAGE)   # "1,234": a thousand, or 1.234?
        else:
            s = s.replace(",", ".")
    value = decimal_from_text(sign + s)
    # `copy_negate`, not `-`: the minus of a Decimal rounds to its context's precision.
    return value.copy_negate() if negative else value


def _parse_amount_nl(raw: str) -> Decimal:
    """Parse a NL-formatted amount magnitude ('1.234,56' / '109,90' / '1.234'), exactly."""
    return parse_statement_amount(raw, dutch=True)


#: A column that names the account a CSV row was booked ON, the file's own account and never the
#: counterparty (#1620): ING's "Rekening", Rabobank's "IBAN/BBAN", Knab's "Rekeningnummer", bunq's
#: "Account", and "account_iban" in this app's own export. None is an alias of another field.
CSV_OWN_ACCOUNT_HEADERS = frozenset(
    {"rekening", "iban/bban", "rekeningnummer", "account", "account_iban"}  # allow-dutch: CSV headers
)


def csv_own_account(header: list[str], rows: list[list[str]]) -> str | None:
    """The one own account a CSV's rows name, or None where no column names one (#1620).

    ONE FILE, ONE ACCOUNT, as CAMT.053 (#1348) and MT940 (#1455). An import writes every row to
    one account, and the CSV readers took the own account from the first row or never read it, so
    an export of a current and a savings account was booked on one, and the savings account's
    rows counted twice once it was linked as well. Every row's cell is read here, a blank one
    naming no account, and a file that names more than one account is refused. The sentence
    counts the accounts and never names them, because it reaches the reader verbatim.
    """
    names = [h.strip().lower().lstrip("﻿") for h in header]
    column = next((i for i, name in enumerate(names) if name in CSV_OWN_ACCOUNT_HEADERS), None)
    if column is None:
        return None
    accounts = {
        "".join(row[column].split()).upper()
        for row in rows
        if column < len(row) and row[column].strip()
    }
    if len(accounts) > 1:
        raise ValueError(
            f"This CSV file holds transactions for {len(accounts)} accounts. Export it per "
            "account and import each file into its own account."
        )
    return next(iter(accounts), None)


#: A CSV the csv module cannot read (#1750): a bare carriage return inside an unquoted field, or a
#: field over the module's size limit. `csv.Error` is not a ValueError, so it reached the routes as
#: a 500; both CSV readers refuse the file with this sentence instead.
CSV_UNREADABLE_MESSAGE = (
    "The file could not be read as CSV: a line break stands inside a field without quotes, or a "
    "field is too long. Export the statement again and import that file."
)


class IngCsvParser:
    """Parser for ING's CSV statement export (official spec, valid from 2026-01).

    Handles all three ING layouts, which differ in delimiter, the name column and the amount
    column:
      - euro payment account:    delimiter ',' or ';', name "Naam / Omschrijving", "Bedrag (EUR)"
      - foreign-currency account: name "Naam", "Bedrag" + a currency ("Valuta") column
      - savings account:          name "Omschrijving", "Bedrag" + "Valuta"
    Common to all: a YYYYMMDD date, an "Af Bij" debit/credit direction, "Tegenrekening"
    (counterparty IBAN), the own-account IBAN column, and "Mededelingen" (the full SEPA
    remittance). The amount is an UNSIGNED magnitude — the sign comes from "Af Bij" ("Af" =
    debit) — except a foreign-currency amount that already carries a minus, which abs()+sign
    normalises. The own (semicolon) delimiter is the spec default; older exports used a comma.
    """

    bank_key = "ing_csv"
    bank_name = "ING"

    @staticmethod
    def _header_line(text: str) -> str:
        for line in text.lstrip("﻿").splitlines():
            if line.strip():
                return line
        return ""

    @classmethod
    def matches(cls, text: str) -> bool:
        # "Af Bij" (the debit/credit direction column) is uniquely ING — no other Dutch bank export
        # uses it — so a header with a date column + "Af Bij" is a reliable ING signature, robust
        # across the euro/foreign/savings layouts (which vary in their other column names).
        head = cls._header_line(text).lower()
        return "datum" in head and "af bij" in head

    def parse(self, text: str) -> ParsedBankStatement:
        header_line = self._header_line(text)
        # The spec uses ';' (amounts contain a ',' decimal); older exports use ',', and rows pasted
        # into the dialog from a spreadsheet TAB (#1076, F17). The separator the header uses most
        # wins; on a tie the order decides, ';' first.
        delimiter = max((";", ",", "\t"), key=header_line.count)
        try:
            rows = [
                r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in r)
            ]
        except csv.Error as exc:
            raise ValueError(CSV_UNREADABLE_MESSAGE) from exc
        if not rows:
            return ParsedBankStatement(self.bank_key, self.bank_name, None, [])
        header = [h.strip().lower().lstrip("﻿") for h in rows[0]]
        idx = {name: i for i, name in enumerate(header)}

        def col(row: list[str], *names: str) -> str:
            """First non-empty value among the given header aliases."""
            for name in names:
                i = idx.get(name)
                if i is not None and i < len(row) and row[i].strip():
                    return row[i].strip()
            return ""

        # EVERY ROW'S OWN ACCOUNT, NOT THE FIRST ROW'S (#1620): an export that holds a second
        # account is refused here instead of booked, whole, on the first one's.
        account_iban = csv_own_account(rows[0], rows[1:])
        txns: list[BankStatementTransaction] = []
        # A ROW THAT COULD NOT BE READ IS COUNTED (#1383), handed to the dialog as a skipped row.
        skipped: list[str] = []
        for line_no, row in enumerate(rows[1:], start=2):
            datum = col(row, "datum")
            bedrag = col(row, "bedrag (eur)", "bedrag")
            if not datum or not bedrag:
                skipped.append(f"row {line_no}: the date or the amount is missing")
                continue
            try:
                booking = datetime.strptime(datum, "%Y%m%d").date()
                amount = _parse_amount_nl(bedrag)
            except ValueError:
                skipped.append(f"row {line_no}: the date or the amount could not be read")
                continue
            af_bij = col(row, "af bij").lower()
            if not af_bij.startswith(("af", "bij")):
                skipped.append(f"row {line_no}: {UNKNOWN_DIRECTION_MESSAGE}")
                continue
            amount = amount.copy_abs().copy_negate() if af_bij.startswith("af") else amount.copy_abs()
            name = col(row, "naam / omschrijving", "naam", "omschrijving") or None
            iban = "".join(col(row, "tegenrekening").split()).upper() or None
            currency = (col(row, "valuta") or "EUR").upper()[:3]
            txns.append(
                BankStatementTransaction(
                    line_number=line_no,
                    booking_date=booking,
                    description_raw=col(row, "mededelingen") or name or "",
                    merchant_clean=name or "",
                    amount=amount,
                    currency=currency,
                    counterparty_iban=iban,
                    counterparty_name=name,
                    raw_line="\x1f".join(row),
                    evidence=ParseEvidence(parse_strategy="plain-text"),
                )
            )
        parsed = ParsedBankStatement(self.bank_key, self.bank_name, account_iban, txns)
        parsed.skipped = skipped
        return parsed


# Another bank's CSV, by its column headers (#1048, the #120 slice)

# THE SAME ALIAS TABLE THE ONE-STEP ROUTE READS (`endpoints/transactions.py::_IMPORT_HEADER_ALIASES`),
# a copy because importing it would close a cycle; `test_another_banks_csv_through_the_dialog.py`
# holds the two equal.
GENERIC_CSV_HEADER_ALIASES: dict[str, set[str]] = {
    "booking_date": {
        "booking_date", "date", "datum", "boekingsdatum", "transactiedatum",
        "transaction_date", "value_date", "rentedatum",
    },
    "amount": {"amount", "bedrag", "bedrag (eur)", "bedrag eur", "amount (eur)"},
    "direction": {
        "af bij", "af/bij", "bij/af", "bij af", "debit/credit", "debit credit",
        "debet/credit", "credit/debit", "bij_af", "creditdebet",
    },
    # Two amount columns instead of one (#1076, F96): what went out in one, what came in in the
    # other, headed in euros as the one column may be. Never the bare words "af" and "bij", which
    # are the values of ING's direction column.
    "debit_amount": {
        "debit", "debit amount", "paid out", "money out", "bedrag af",
        "bedrag af (eur)", "bedrag af eur", "debit (eur)",
    },
    "credit_amount": {
        "credit", "credit amount", "paid in", "money in", "bedrag bij",
        "bedrag bij (eur)", "bedrag bij eur", "credit (eur)",
    },
    "currency": {"currency", "valuta", "munt"},
    "counterparty_name": {
        "counterparty_name", "name", "naam", "tegenpartij", "counterparty",
        "naam tegenpartij", "tegenrekening naam",
        "naam / omschrijving", "name / description",
    },
    "counterparty_iban": {
        "counterparty_iban", "iban", "tegenrekening", "tegenrekening iban",
        "iban tegenpartij", "tegenrekening iban/bban",
    },
    "description": {
        "description", "omschrijving", "mededelingen", "mededeling", "memo",
        "notitie", "transaction description", "notifications", "omschrijving-1",
    },
    # Rabobank goes on with the description in two more columns (#2023), joined to it by a space.
    "description_2": {"omschrijving-2"},
    "description_3": {"omschrijving-3"},
}
CSV_DESCRIPTION_FIELDS = ("description", "description_2", "description_3")

# "TRANSACTION DATE" NAMES THE DATE ONLY BESIDE A DEBIT AND A CREDIT COLUMN (#1076), as Capital One
# and Lloyds head it: beside one amount column it would let in files refused before, whose unsigned
# purchases would all come in as income. A file's own date column still wins; both routes ask this.
_PAIR_DATE_HEADER = "transaction date"

# The dates that read one way only. A date of two numbers and a year apart by a slash or a dash
# reads two ways (#1831) and is read in the file's order instead (`_TWO_WAY_DATE_RE`); with dots it
# is day first, the only way a country writes it.
_GENERIC_DATE_FORMATS = ("%Y/%m/%d", "%d.%m.%Y", "%Y%m%d")
_TWO_WAY_DATE_RE = re.compile(r"([0-9]{1,2})([/-])([0-9]{1,2})\2([0-9]{4})")


def generic_csv_columns(header: list[str]) -> dict[str, int]:
    """Per internal field, the first column index whose header is an alias."""
    normalized = [h.strip().lower().lstrip("\ufeff") for h in header]
    mapping: dict[str, int] = {}
    for field_name, aliases in GENERIC_CSV_HEADER_ALIASES.items():
        for idx, col in enumerate(normalized):
            if col in aliases:
                mapping[field_name] = idx
                break
    return with_the_pairs_date(normalized, mapping)


def csv_names_an_amount(columns: dict[str, int]) -> bool:
    """Whether a CSV's columns name its amount: one column, or a debit and a credit column (#1076)."""
    return "amount" in columns or {"debit_amount", "credit_amount"} <= columns.keys()


def with_the_pairs_date(normalized: list[str], mapping: dict[str, int]) -> dict[str, int]:
    """`mapping` with "Transaction Date" as the date, where the file has no other date column and
    its amount is a debit and a credit column (#1076, `_PAIR_DATE_HEADER`)."""
    if (
        "booking_date" not in mapping
        and "amount" not in mapping
        and csv_names_an_amount(mapping)
        and _PAIR_DATE_HEADER in normalized
    ):
        mapping["booking_date"] = normalized.index(_PAIR_DATE_HEADER)
    return mapping


def with_the_counterparty_columns(
    header: list[str], mapping: dict[str, int], rows: list[list[str]]
) -> dict[str, int]:
    """`mapping` with a name column of IBANs (bunq's, ING's English "Counterparty", #2023) as the IBAN
    where none is named, and the name from a name column holding anything else, IBAN-free first."""
    normalized = [h.strip().lower().lstrip("\ufeff") for h in header]
    is_iban = {
        i: [
            bool(_ANY_IBAN_RE.fullmatch(cell))
            and int("".join(str(int(ch, 36)) for ch in cell[4:] + cell[:4])) % 97 == 1
            for cell in ("".join(row[i].split()).upper() for row in rows if i < len(row))
            if cell
        ]
        for i, name in enumerate(normalized)
        if name in GENERIC_CSV_HEADER_ALIASES["counterparty_name"]
    }
    of_ibans = [i for i, cells in is_iban.items() if cells and all(cells)]
    if of_ibans:
        mapping.setdefault("counterparty_iban", of_ibans[0])
    # A bare "Name" ranks after a header that names the counterparty: KBC heads the account
    # holder "Naam" and the counterparty "Naam tegenpartij" (#2825, IMP-1).
    named = sorted(
        (any(cells), normalized[i] in {"name", "naam"}, i)
        for i, cells in is_iban.items()
        if cells and not all(cells)
    )
    if named:
        mapping["counterparty_name"] = named[0][2]
    else:
        mapping.pop("counterparty_name", None)
    return mapping


def _reads_zero(raw: str) -> bool:
    try:
        return parse_statement_amount_exact(raw, dutch=False).is_zero()
    except ValueError:
        return False


def debit_credit_amount(debit_raw: str | None, credit_raw: str | None) -> Decimal:
    """A row's amount from a debit and a credit column (#1076, F96), exactly, by the shared rule
    for a CSV whose format is not known; the caller bounds it (`within_float_range`).

    The column says which way the money went, whatever sign the bank wrote in the cell: Capital One
    writes both positive, Citi writes a payment in Credit as "-250.00". A row with both cells empty
    names no amount and a row with both filled names two, each refused; a zero beside an amount is
    the column the row does not use (#2023)."""
    if debit_raw is not None and credit_raw is not None:
        debit_zero, credit_zero = _reads_zero(debit_raw), _reads_zero(credit_raw)
        if debit_zero != credit_zero:
            debit_raw, credit_raw = (None, credit_raw) if debit_zero else (debit_raw, None)
    # `copy_abs` and `copy_negate`, not `abs` and `-`: those round to the context's precision.
    if debit_raw is not None and credit_raw is None:
        return parse_statement_amount_exact(debit_raw, dutch=False).copy_abs().copy_negate()
    if credit_raw is not None and debit_raw is None:
        return parse_statement_amount_exact(credit_raw, dutch=False).copy_abs()
    if debit_raw is None:
        raise ValueError("missing date or amount")
    raise ValueError("both the debit and the credit column hold an amount")


def direction_is_debit(direction: str) -> bool:
    """Whether a CSV's direction cell says money out; one that says neither is refused (#1962)."""
    value = direction.strip().lower()
    if value in {"af", "debit", "debet", "d", "-"}:
        return True
    if value in {"bij", "credit", "c", "+"}:
        return False
    raise AmbiguousAmount(UNKNOWN_DIRECTION_MESSAGE)


def debit_by_direction(direction: str | None, amount_raw: str | None) -> bool | None:
    """`direction_is_debit` of a cell; empty: None if the amount is signed, else refused (#2101)."""
    if direction is not None:
        return direction_is_debit(direction)
    if amount_raw is not None and not any(mark in amount_raw for mark in "+-("):
        raise AmbiguousAmount(UNKNOWN_DIRECTION_MESSAGE)
    return None


def parse_generic_date(raw: str, order: DateOrder = "dmy") -> date:
    """A CSV's date. One of two numbers and a year is read in `order`, the file's (#1831): a date
    that does not fit it is refused, never read the other way round."""
    s = raw.strip()
    if not s:
        raise ValueError("empty date")
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        pass
    two_way = _TWO_WAY_DATE_RE.fullmatch(s)
    if two_way:
        first, _, second, year = two_way.groups()
        day, month = (first, second) if order == "dmy" else (second, first)
        return date(int(year), int(month), int(day))
    for fmt in _GENERIC_DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unknown date format: {raw!r}")


def csv_date_reading(raws: list[str], answer: DateOrder | None = None) -> DateReading | None:
    """The order one CSV's two-way dates are read in, once for the whole file (#1831).

    The reader's answer first; then the file, where one of its dates has a day above 12 in one
    place and none in the other; then the installation's country; and where none of them decides,
    day first with `decided_by="none"`, which the preview asks about. None for a file without such
    a date: nothing to decide.
    """
    day_first = month_first = False
    example: re.Match[str] | None = None
    for raw in raws:
        match = _TWO_WAY_DATE_RE.fullmatch(raw.strip())
        if match is None:
            continue
        first, second = int(match[1]), int(match[3])
        if first > 12 and 1 <= second <= 12:
            day_first = True
        elif second > 12 and 1 <= first <= 12:
            month_first = True
        elif 1 <= first <= 12 and 1 <= second <= 12 and int(match[4]) >= 1 and example is None:
            example = match
    if not (day_first or month_first or example):
        return None
    country = country_date_order()
    order: DateOrder
    decided_by: DateDecidedBy
    if answer is not None:
        order, decided_by = answer, "reader"
    elif day_first != month_first:
        order, decided_by = ("dmy" if day_first else "mdy"), "file"
    elif country is not None:
        order, decided_by = country, "country"
    else:
        order, decided_by = "dmy", "none"
    reading = DateReading(order, decided_by)
    if example is not None:
        first, second, year = int(example[1]), int(example[3]), int(example[4])
        reading.example = example[0]
        reading.example_day_first = date(year, second, first)
        reading.example_month_first = date(year, first, second)
    return reading


def parse_generic_amount(raw: str) -> Decimal:
    """Another bank's CSV: the format is not known, so an amount that reads two ways is refused."""
    return parse_statement_amount(raw, dutch=False)


class GenericCsvParser:
    """Any bank's CSV whose header names a date and an amount column (#1048, the #120 slice).

    REGISTERED LAST, under the ING and ABN parsers, so it can never claim an ING export: its
    signature is the weakest — a delimited header with a recognisable date AND amount column —
    and a stronger one always wins first. It reads the one-step route's Dutch and English headers.
    What it does not do: guess a column the header does not name (the mapping step #1076 owns
    that), or read a file with no header.
    """

    bank_key = "generic_csv"
    bank_name = "CSV"

    def __init__(self, date_order: DateOrder | None = None) -> None:
        #: The reader's answer to the preview's question, where a file's dates read two ways (#1831).
        self.date_order = date_order

    @staticmethod
    def _rows(text: str) -> list[list[str]]:
        body = text.lstrip("\ufeff")
        try:
            dialect = csv.Sniffer().sniff(body[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        # Refused here, so `matches` refuses too: the factory asks it before any parse (#1750).
        try:
            return [r for r in csv.reader(io.StringIO(body), dialect) if any(c.strip() for c in r)]
        except csv.Error as exc:
            raise ValueError(CSV_UNREADABLE_MESSAGE) from exc

    @classmethod
    def matches(cls, text: str) -> bool:
        from app.services.statement_formats import is_mt940

        head = text.lstrip("\ufeff")[:2048]
        if head.lstrip().startswith("<") or is_mt940(head):
            return False
        rows = cls._rows(head)
        if not rows:
            return False
        columns = generic_csv_columns(rows[0])
        return "booking_date" in columns and csv_names_an_amount(columns)

    def parse(self, text: str) -> ParsedBankStatement:
        rows = self._rows(text)
        if not rows:
            return ParsedBankStatement(self.bank_key, self.bank_name, None, [])
        # Balance's own export marked a formula-led text with an apostrophe (#1961): it comes off.
        if is_own_csv_export(rows[0]):
            rows[1:] = [[from_text_cell(value) for value in row] for row in rows[1:]]
        columns = with_the_counterparty_columns(rows[0], generic_csv_columns(rows[0]), rows[1:])
        if "booking_date" not in columns or not csv_names_an_amount(columns):
            raise ValueError(
                "Could not recognize a date and amount column. Expected headers include "
                "'booking_date'/'datum' and 'amount'/'bedrag', or a 'debit' and a 'credit' column."
            )
        # The own-account column is read on every row (#1620): a file for two accounts is refused,
        # and the one account a file names is handed on when it is an IBAN, so the dialog links it.
        # A name in a column headed "Account", as a budgeting app's export writes one, is not.
        own_account = csv_own_account(rows[0], rows[1:])
        account_iban = own_account if own_account and _ANY_IBAN_RE.fullmatch(own_account) else None
        # A FILE THAT NAMES NO CURRENCY IS IN THE ACCOUNT'S (#1724): the currency stays empty here
        # and the preflight fills in the account's. An amount headed in euros names the euro.
        amount_header = rows[0][columns["amount"] if "amount" in columns else columns["debit_amount"]]
        named_currency = "EUR" if "eur" in amount_header.lower() else ""

        def cell(row: list[str], field_name: str) -> str | None:
            idx = columns.get(field_name)
            if idx is None or idx >= len(row):
                return None
            value = row[idx].strip()
            return value or None

        # A FILE BALANCE WROTE (#1850) carries plain decimals with a point ("-1.234" is a dinar amount,
        # not a thousands group). A spreadsheet that saved it again goes to the shared rule.
        own_export = is_own_csv_export_as_written(
            rows[0], (cell(row, "amount") for row in rows[1:])
        )

        # ONE ORDER FOR THE WHOLE FILE (#1831): the file's own dates decide, else the country.
        reading = csv_date_reading(
            [raw for row in rows[1:] if (raw := cell(row, "booking_date")) is not None],
            self.date_order,
        )
        order: DateOrder = reading.order if reading is not None else "dmy"

        txns: list[BankStatementTransaction] = []
        skipped: list[str] = []
        for offset, row in enumerate(rows[1:], start=2):  # header is row 1
            try:
                date_raw = cell(row, "booking_date")
                amount_raw = cell(row, "amount")
                if date_raw is None or (amount_raw is None and "amount" in columns):
                    raise ValueError("missing date or amount")
                booking_date = parse_generic_date(date_raw, order)
                if amount_raw is None:
                    # No amount column: a debit and a credit column instead (#1076, F96).
                    amount = within_float_range(
                        debit_credit_amount(cell(row, "debit_amount"), cell(row, "credit_amount"))
                    )
                else:
                    amount = (
                        within_float_range(decimal_from_text(amount_raw))
                        if own_export
                        else parse_generic_amount(amount_raw)
                    )
                debit = (
                    debit_by_direction(cell(row, "direction"), amount_raw)
                    if "direction" in columns
                    else None
                )
                if debit is not None:
                    amount = amount.copy_abs().copy_negate() if debit else amount.copy_abs()
            except AmbiguousAmount as exc:
                skipped.append(f"row {offset}: {exc}")
                continue
            except (ValueError, IndexError):
                # Never the cells themselves: a row's text is the reader's money and counterparty.
                skipped.append(f"row {offset}: the date or the amount could not be read")
                continue
            name = cell(row, "counterparty_name")
            iban_raw = cell(row, "counterparty_iban")
            iban = "".join(iban_raw.split()).upper() if iban_raw else None
            description = " ".join(part for f in CSV_DESCRIPTION_FIELDS if (part := cell(row, f)))
            txns.append(
                BankStatementTransaction(
                    line_number=offset,
                    booking_date=booking_date,
                    description_raw=description,
                    merchant_clean=name or description[:80],
                    amount=amount,
                    currency=(cell(row, "currency") or named_currency).upper()[:3],
                    counterparty_iban=iban,
                    counterparty_name=name,
                    # The one-step route's key for the same row: every cell, before the mapping.
                    raw_line="\x1f".join(row),
                    evidence=ParseEvidence(parse_strategy="plain-text"),
                    key_description=description or None,
                )
            )
        parsed = ParsedBankStatement(self.bank_key, self.bank_name, account_iban, txns)
        parsed.skipped = skipped
        parsed.date_reading = reading
        return parsed


# A credit-card statement from ICS, International Card Services (#1552)

#: Dutch month names as an ICS statement prints them: abbreviated in the rows ("12 aug."), in full
#: in the header ("3 maart 2026"). Both forms of each month, so a row reads whichever it uses.
_DUTCH_MONTHS: dict[str, int] = {
    "jan": 1, "januari": 1, "feb": 2, "februari": 2, "mrt": 3, "maa": 3, "maart": 3,
    "apr": 4, "april": 4, "mei": 5, "jun": 6, "juni": 6, "jul": 7, "juli": 7,
    "aug": 8, "augustus": 8, "sep": 9, "sept": 9, "september": 9, "okt": 10, "oktober": 10,
    "nov": 11, "november": 11, "dec": 12, "december": 12,
}
# The column heads: under each other in `pdftotext -layout` ("Datum" over "transactie", "Datum"
# over "boeking"), on one line in text that was pasted or run together.
_ICS_COLUMNS_RE = re.compile(
    r"^\s*(?:datum\s+)?transactie\s+(?:datum\s+)?boeking\b", re.IGNORECASE | re.MULTILINE
)
# A row: the transaction date and the booking date as "dd mmm.", the description, an amount in a
# foreign currency with its code where there is one, the amount in euros, and "Af" or "Bij".
_ICS_ROW_RE = re.compile(
    r"^\s*(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\S.*?)"
    r"\s+(?:(\d[\d.]*,\d{2})\s+([A-Z]{3})\s+)?(\d[\d.]*,\d{2})\s+(Af|Bij)\s*$"
)
# The line under a row in a foreign currency, its currency and rate: part of that row, never one.
_ICS_RATE_RE = re.compile(r"^\s*Wisselkoers\s+[A-Z]{3}\s+\d[\d.]*,\d+\s*$")
_ICS_WORDED_DATE_RE = re.compile(r"\b(\d{1,2})\s+([A-Za-z]+)\s+(20\d{2})\b")
_ICS_HEADER_AMOUNT_RE = re.compile(r"(\d[\d.]*,\d{2})(?:\s+(Af|Bij)\b)?")
_ICS_SETTLEMENT_IBAN_RE = re.compile(r"\bBankrek\w*\.?\s*(NL\d{2}[A-Z]{4}\d{10})\b", re.IGNORECASE)
# The customer number (#1552): its label as the header prints it, and eight digits or more, so the
# sequence and page numbers under the labels beside it are never taken for it.
_ICS_CUSTOMER_LABEL_RE = re.compile(r"\S*klantnummer", re.IGNORECASE)
_ICS_CUSTOMER_NUMBER_RE = re.compile(r"(?<!\d)\d{8,}(?!\d)")
_COLUMN_GAP_RE = re.compile(r"\s{2,}")


def _ics_amount(raw: str, direction: str) -> Decimal:
    """An ICS amount with its sign: "Af" is money out on the card (or owed), "Bij" money in."""
    magnitude = parse_statement_amount(raw, dutch=True).copy_abs()
    return magnitude if direction == "Bij" else magnitude.copy_negate()


class IcsCardTextParser:
    """A credit-card statement from ICS, International Card Services, read from its text layer.

    REGISTERED BEFORE THE ABN AMRO READER, because that one claimed it: ICS keeps its own account
    at ABN AMRO, the header prints that bank's BIC, and the BIC is one of the ABN AMRO reader's
    keywords. It then found no row of its own, and the dialog said the file could not be read.

    WHAT THE STATEMENT HOLDS:
      * a header with the statement date in words, the only place the year is printed, and four
        totals (previous balance, payments received, new spending, new balance), each with "Af"
        or "Bij";
      * rows with two dates, transaction and booking, as "dd mmm.", the description in columns
        (shop, town, country), an amount in a foreign currency where there is one, and the amount
        in euros with "Af" or "Bij" behind it. Af is money out on the card, Bij money in;
      * under a foreign-currency row, a line with the rate. It stays with the row as text and is
        never a row, and nothing is converted: the euro amount is the one the issuer booked;
      * a head per card, with the holder's name under it, over that card's rows. Neither is a row.
        The rows of every card go to the one account; whether a second card is a second account
        is the owner's to decide;
      * the issuer's own IBAN in the header, and the reader's current account further down, in
        the sentence about the direct debit. Neither is the card, so `account_iban` stays None.
        The issuer's IBAN is handed on as a proposal for the card's settlement IBAN (#410, #1553);
      * the customer number, under "ICS-klantnummer" in that label's column as the date is under
        "Datum". It is the card account's own number and is handed on as `account_number`: the
        preflight links the account that carries it, and the dialog makes a new account under it.

    A STATEMENT SPANS TWO MONTHS. Its rows run from the month before the header's into the header's
    own, so a row in a month after the header's month is from the year before: a January
    statement's December rows are December of the previous year.
    """

    bank_key = "ics_card_text"
    bank_name = "ICS"

    @classmethod
    def matches(cls, text: str) -> bool:
        return "international card services" in text.lower() and bool(_ICS_COLUMNS_RE.search(text))

    def parse(self, text: str) -> ParsedBankStatement:
        lines = text.splitlines()
        statement_date, year_from_header = self._statement_date(lines)
        rows: list[BankStatementTransaction] = []
        skipped: list[str] = []
        previous_row: BankStatementTransaction | None = None
        for line_number, raw in enumerate(lines, start=1):
            if not raw.strip():
                continue
            if previous_row is not None and _ICS_RATE_RE.match(raw):
                previous_row.description_raw += " " + " ".join(raw.split())
                previous_row.raw_line += "\n" + raw.strip()
                previous_row.evidence.source_lines.append(line_number)
                previous_row.evidence.raw_line_excerpt = previous_row.raw_line
                previous_row = None
                continue
            previous_row = None
            match = _ICS_ROW_RE.match(raw)
            if match is None:
                continue
            try:
                previous_row = self._row(match, raw, line_number, statement_date, year_from_header)
            except ValueError:
                # Never the row's own text: it is the reader's money and the shop's name.
                skipped.append(f"line {line_number}: the date or the amount could not be read")
                continue
            rows.append(previous_row)

        if not rows:
            raise ValueError("No ICS card transaction rows detected in file.")
        settlement = _ICS_SETTLEMENT_IBAN_RE.search(text)
        return ParsedBankStatement(
            bank_key=self.bank_key,
            bank_name=self.bank_name,
            account_iban=None,
            transactions=rows,
            skipped=skipped,
            settlement_iban=settlement.group(1).upper() if settlement else None,
            account_number=self._customer_number(lines),
            totals=self._totals(lines, rows),
        )

    def _row(
        self,
        match: re.Match[str],
        raw: str,
        line_number: int,
        statement_date: date,
        year_from_header: bool,
    ) -> BankStatementTransaction:
        tx_day, tx_month, book_day, book_month, description, foreign, currency, euros, direction = (
            match.groups()
        )
        merchant = _COLUMN_GAP_RE.split(description.strip())[0]
        guessed = not year_from_header
        return BankStatementTransaction(
            line_number=line_number,
            booking_date=self._in_statement_year(int(book_day), book_month, statement_date),
            transaction_date=self._in_statement_year(int(tx_day), tx_month, statement_date),
            # The row as printed from the shop to the euro amount, the foreign amount included.
            description_raw=" ".join([*description.split(), *(p for p in (foreign, currency) if p)]),
            merchant_clean=merchant,
            amount=_ics_amount(euros, direction),
            counterparty_name=merchant,
            raw_line=raw.strip(),
            evidence=ParseEvidence(
                source_lines=[line_number],
                raw_line_excerpt=raw.strip(),
                # The same scores as the ABN AMRO reader's (#1457): a year the header does not
                # state is an assumption, and every other field is printed in full.
                confidence=0.875 if guessed else 1.0,
                warnings=["date_year_guessed"] if guessed else [],
                field_confidence=FieldConfidence(booking_date=0.5 if guessed else 1.0),
            ),
        )

    @staticmethod
    def _in_statement_year(day: int, month_name: str, statement_date: date) -> date:
        month = _DUTCH_MONTHS.get(month_name.lower())
        if month is None:
            raise ValueError(f"Unknown month: {month_name}")
        year = statement_date.year - 1 if month > statement_date.month else statement_date.year
        return date(year, month, day)

    def _statement_date(self, lines: list[str]) -> tuple[date, bool]:
        """The statement date, and whether the header states it (#1542's rule, ICS's header).

        The header prints its labels on one line and their values under them: the date in words
        under "Datum", beside the customer number. Failing that, the first date in words anywhere
        is used but not trusted, and failing that, today; a row dated by either says its year is
        an assumption.
        """
        for index, line in enumerate(lines):
            lowered = line.lower()
            if "datum" in lowered and "klantnummer" in lowered:
                below = next((later for later in lines[index + 1 :] if later.strip()), "")
                for candidate in (line, below):
                    stated = self._worded_date(candidate)
                    if stated is not None:
                        return stated, True
                break
        for line in lines:
            found = self._worded_date(line)
            if found is not None:
                return found, False
        return today_local(), False

    @staticmethod
    def _worded_date(line: str) -> date | None:
        for day, month_name, year in _ICS_WORDED_DATE_RE.findall(line):
            month = _DUTCH_MONTHS.get(month_name.lower())
            if month is None:
                continue
            try:
                return date(int(year), month, int(day))
            except ValueError:
                continue
        return None

    @staticmethod
    def _customer_number(lines: list[str]) -> str | None:
        """The customer number, the card account's own number (#1552), or None.

        The header prints it as it prints the statement date: the label "ICS-klantnummer" among
        the labels on one line, the number in that label's column on the next. Text pasted or run
        together can put it beside the label instead. Measured on the owner's two statements: one
        label line each, and under it an eleven-digit number starting in the label's column.
        """
        for index, line in enumerate(lines):
            label = _ICS_CUSTOMER_LABEL_RE.search(line)
            if label is None:
                continue
            beside = _ICS_CUSTOMER_NUMBER_RE.match(line[label.end() :].lstrip(" :"))
            if beside is not None:
                return beside.group()
            below = next((later for later in lines[index + 1 :] if later.strip()), "")
            for number in _ICS_CUSTOMER_NUMBER_RE.finditer(below):
                if number.start() < label.end() and number.end() > label.start():
                    return number.group()
        return None

    @staticmethod
    def _totals(lines: list[str], rows: list[BankStatementTransaction]) -> StatementTotals | None:
        """The four totals under their labels, beside the sums of the rows read (#1544's check).

        The values stand on the line under the labels, each with its "Af" or "Bij", in the order
        of the labels. Anything but four of them and the header is not read at all: a check on
        half a header would say more than it knows.
        """
        for index, line in enumerate(lines):
            if "vorig openstaand saldo" not in line.lower():  # allow-dutch: ICS header label
                continue
            below = next((later for later in lines[index + 1 :] if later.strip()), "")
            values = _ICS_HEADER_AMOUNT_RE.findall(line) + _ICS_HEADER_AMOUNT_RE.findall(below)
            if len(values) != 4:
                return None
            (opening, opening_dir), (received, _), (spent, _), (closing, closing_dir) = values
            return StatementTotals(
                stated_out=parse_statement_amount(spent, dutch=True).copy_abs(),
                stated_in=parse_statement_amount(received, dutch=True).copy_abs(),
                read_out=sum((tx.amount.copy_negate() for tx in rows if tx.amount < 0), Decimal(0)),
                read_in=sum((tx.amount for tx in rows if tx.amount > 0), Decimal(0)),
                opening=_ics_amount(opening, opening_dir),
                closing=_ics_amount(closing, closing_dir),
            )
        return None


class BankImporterFactory:
    def __init__(
        self, parsers: list[BankStatementParser] | None = None, *, date_order: DateOrder | None = None
    ) -> None:
        # Precise header-signature parsers (ING CSV) before the keyword-based ABN text parser, so
        # an ING CSV that merely mentions "ABN AMRO" in a row is never misrouted.
        # CAMT.053 and MT940 first (#102): both are recognised by an unambiguous signature — an
        # XML document with the ISO 20022 statement root, a SWIFT tag at the start of a line — so
        # neither can claim a CSV or a statement text. Imported here rather than at the top because
        # `statement_formats` reads this module's dataclasses.
        from app.services.ofx_statement import OfxParser
        from app.services.statement_formats import Camt053Parser, Mt940Parser

        # The generic column CSV LAST (#1048): the weakest signature, so it can never claim an ING
        # export or a statement text a stronger parser recognises.
        self._parsers: list[BankStatementParser] = parsers or [
            Camt053Parser(),
            Mt940Parser(),
            # An OFX header or `<OFX>` root is as unambiguous (#1796), and before the ABN AMRO
            # reader, whose keywords a payee's name in an OFX file can carry.
            OfxParser(),
            IngCsvParser(),
            # Before the ABN AMRO reader (#1552): an ICS card statement prints ABN AMRO's BIC,
            # which that reader's keywords claim, and has none of the rows that reader looks for.
            IcsCardTextParser(),
            AbnAmroTextParser(),
            # The reader's answer, where the preview asked how a CSV's dates read (#1831).
            GenericCsvParser(date_order),
        ]

    def detect_parser(self, text: str) -> BankStatementParser:
        for parser in self._parsers:
            if parser.matches(text):
                return parser
        raise ValueError("Unsupported bank statement format. No parser matched the input.")

    def parse_text(self, text: str) -> ParsedBankStatement:
        parser = self.detect_parser(text)
        return parser.parse(text)
