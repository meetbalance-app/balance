"""The tester's two files, anonymised by one function (#1562, #1563).

Both files leave the machine the same way: the tester's browser writes them to the tester's own
disk, the tester reads them, and the tester sends them. Balance sends nothing. So both go through
`Anonymiser`, and no field reaches either file by any other path. What happens to each field:

* an account number (IBAN), the owner's own and the counterparty's, also where a bank wrote it
  into the text, becomes a code that is the same for the same number throughout the file
  (`ACCOUNT-01`, `ACCOUNT-02`, ...). The owner's own accounts are coded first;
* a person's name becomes `PERSON`, in the counterparty and in the description. `pseudonymise`
  finds it (the shapes the category proposals code before a line leaves, #1310), and a surname it
  found anywhere in the ledger is replaced wherever else the ledger writes it, unless that field
  is plainly a business (`is_business`): a founder's name in a shop's name stays the shop's;
* an amount becomes a signed range (`-25 to -50`, with the minus sign U+2212), and an amount or a
  date the bank wrote into the text becomes `AMOUNT` or `DATE`: the patterns the proposals take
  out of a line before it leaves (#1468);
* a date becomes its month and weekday (`2026-09 · Tue`), never the day of the month;
* the shop's name, the rest of the description and the category stay as they are.

WHAT IT DOES NOT CATCH, and it is why reading the file is the tester's fixed step rather than an
extra one: a first name on its own ("Tikkie from Anna"), which without a list of names cannot be
told from a word or a brand, and `pseudonymise` says so itself; a name in a shape it does not
know; a payment reference or a customer number, which stays as the bank wrote it. The top of each
file says this to the person about to send it.

NOTHING IS WRITTEN. This module reads the ledger and returns text; the replacements exist only in
the file, and the database is exactly what it was.

THE RANGES ARE DISPLAY ONLY (ADR-0003). They are words in a file for a person to read. No figure
anywhere is computed from them, and the stored amount is never rounded or compared for equality:
the bucket is found with `<` alone.
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.data_export import build_export_bundle
from app.services.model_proposals import _AMOUNT, _DATE, _IBAN, _MONTH, _SPACED
from app.services.pseudonymise import is_business, person_names, pseudonymise, surnames
from app.services.spreadsheet_text import as_text

PERSON: Final = "PERSON"
ACCOUNT: Final = "ACCOUNT"
AMOUNT: Final = "AMOUNT"
DATE: Final = "DATE"
WEEKDAYS: Final = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MINUS: Final = "\u2212"
# The ranges' upper edges in the transaction's own currency, each range from the edge before; display only.
RANGE_EDGES: Final = (10, 25, 50, 100, 250, 500, 1000, 2500, 5000)
EXPORT_COLUMNS: Final = (
    "account",
    "month_and_weekday",
    "amount_range",
    "currency",
    "counterparty",
    "counterparty_account",
    "description",
    "category",
)
# `pseudonymise` codes a name with a salt, and the code is replaced by PERSON straight away: the
# salt never reaches the file, so a fixed one says nothing.
_SALT: Final = "tester-files"
_CODED: Final = re.compile(r"PERSON-[0-9A-F]{6}")
_LETTERS: Final = re.compile(r"[^\W\d_]+")
# WHAT THE SHARED PATTERNS LEAVE: an amount glued to the word after it ("2,50x" in a merchant's
# name: `_AMOUNT` wants a word boundary there), and a date written as eight digits ("20260915/..."
# on a card line). The eight digits count only when they are a real calendar date, so a payment
# reference that is not one keeps its digits.
_AMOUNT_GLUED: Final = re.compile(r"(?<![\d.,])\d{1,3}(?:[.,]\d{3}){0,6}[.,]\d{2}(?=[A-Za-z\u20ac$\u00a3])")
_EIGHT_DIGITS: Final = re.compile(r"(?<!\d)\d{8}(?!\d)")
# AND WHAT THEY STILL MISS: "Huur 1250,00" (no thousands separator), a timestamp, and "15SEP26".
_AMOUNT_PLAIN: Final = re.compile(r"(?<![\d.,])\d{4,12}[.,]\d{2}(?![\d.,])")
_TIMESTAMP: Final = re.compile(
    r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?"
)
_DAY_MONTH_JOINED: Final = re.compile(
    r"(?<![A-Za-z0-9])\d{1,2}[-/.]?" + _MONTH + r"(?:[-/.]?\d{2,4})?(?![A-Za-z])", re.IGNORECASE
)
# A description keeps no whole number up to six digits, as a proposal's line keeps none ("Huur mei 750", #1971).
_WHOLE_NUMBER: Final = re.compile(r"(?<!\w)(?<!\d[.,])\d{1,6}(?!\w|[.,]\d)")
# An amount's leading groups where a digit run before it kept them out ("2024001 1 AMOUNT", #2171).
_GROUPS_BEFORE: Final = re.compile(rf"(?<![\d.,])\d{{1,3}}(?:[{_SPACED}]\d{{3}}){{0,5}}[{_SPACED}](?={AMOUNT})")
# AN ACCOUNT NUMBER HOWEVER IT IS WRITTEN. The shared `_IBAN` wants capitals and single spaces, so
# "nl91abna0417164300", "NL91  ABNA …" and one split over two remittance lines ("… | …", the way
# the sync joins them) went out whole, and a spaced IBAN that ends on a whole group took the next
# word with it ("BE68 5390 0754 7034 REF" coded as another account). A candidate is two letters and
# two digits, then letters and digits with spaces or a bar between them; it counts only as far as
# its country's length reaches (or, for a country not listed, the longest prefix) and only when the
# ISO 13616 check digits hold, so a payment reference is not taken for one.
_IBAN_START: Final = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2}\d{2}")
_IBAN_GAP: Final = frozenset(" \t|")
_IBAN_LENGTHS: Final = {
    "AT": 20, "BE": 16, "BG": 22, "CH": 21, "CY": 28, "CZ": 24, "DE": 22, "DK": 18, "EE": 20, "ES": 24,
    "FI": 18, "FR": 27, "GB": 22, "GR": 27, "HR": 21, "HU": 28, "IE": 22, "IS": 26, "IT": 27, "LI": 21,
    "LT": 20, "LU": 20, "LV": 21, "MC": 27, "MT": 31, "NL": 18, "NO": 15, "PL": 28, "PT": 25, "RO": 24,
    "SE": 24, "SI": 19, "SK": 24,
}


def _valid_iban(compact: str) -> bool:
    """ISO 13616 check digits: the first four characters moved to the end, letters as numbers."""
    moved = compact[4:] + compact[:4]
    try:
        return int("".join(str(int(ch, 36)) for ch in moved)) % 97 == 1
    except ValueError:
        return False


def find_ibans(line: str) -> list[tuple[int, int, str]]:
    """Every account number in the line: (start, end, the compact upper-case number)."""
    found: list[tuple[int, int, str]] = []
    at = 0
    while (start := _IBAN_START.search(line, at)) is not None:
        chars = [c.upper() for c in start.group(0)]
        end_after = {4: start.end()}
        i = start.end()
        while len(chars) < 34:
            j = i
            while j < len(line) and line[j] in _IBAN_GAP:
                j += 1
            if j < len(line) and line[j].isascii() and line[j].isalnum():
                chars.append(line[j].upper())
                i = j + 1
                end_after[len(chars)] = i
            else:
                break
        compact = "".join(chars)
        want = _IBAN_LENGTHS.get(compact[:2])
        lengths = [want] if want else list(range(len(compact), 14, -1))
        hit = next((n for n in lengths if n <= len(compact) and _valid_iban(compact[:n])), None)
        if hit is None:
            at = start.end()
            continue
        found.append((start.start(), end_after[hit], compact[:hit]))
        at = end_after[hit]
    return found


def _a_date_or_the_digits(match: re.Match[str]) -> str:
    """Eight digits as DATE when they read as a calendar date (yyyymmdd or ddmmyyyy, this century)."""
    digits = match.group(0)
    for year, month, day in ((digits[:4], digits[4:6], digits[6:]), (digits[4:], digits[2:4], digits[:2])):
        if year.startswith("20"):
            try:
                date(int(year), int(month), int(day))
            except ValueError:
                continue
            return DATE
    return digits


def amount_range(amount: float | str) -> str:
    """The amount as a signed range for a person to read: -37.40 is "-25 to -50" (with U+2212).

    The export bundle hands its amounts over as exact text since #1850 ("-37.40"); a row read from
    the database still holds a float. Both are read through their text, so neither is rounded.
    """
    value = Decimal(str(amount))
    sign = MINUS if value < 0 else ""
    size = abs(value)
    low = 0
    for high in RANGE_EDGES:
        if size < high:
            return f"{sign if low else ''}{low} to {sign}{high}"
        low = high
    return f"{sign}{low} or more"


def month_weekday(day: date) -> str:
    """The month and the weekday, never the day of the month: "2026-09 · Tue"."""
    return f"{day.year:04d}-{day.month:02d} · {WEEKDAYS[day.weekday()]}"


@dataclass
class Anonymiser:
    """One ledger's replacements: the account codes, the surnames known as a person's, and the
    counts the top of the file reports."""

    known_surnames: frozenset[str] = frozenset()
    # Every full name `pseudonymise` read as a person's anywhere in the ledger. It is replaced
    # wherever it stands, a business line included: "J. Jansen B.V." is a company, but when the same
    # "J. Jansen" pays a Tikkie elsewhere, the company's name is his.
    known_names: frozenset[str] = frozenset()
    codes: dict[str, str] = field(default_factory=dict)
    numbers: set[str] = field(default_factory=set)
    counts: Counter[str] = field(default_factory=Counter)
    _names_pattern: re.Pattern[str] | None = field(default=None, repr=False)

    @classmethod
    async def for_ledger(cls, db: AsyncSession) -> Anonymiser:
        """Every surname `pseudonymise` finds anywhere in the ledger, and the accounts coded first."""
        found: set[str] = set()
        full: set[str] = set()
        texts = await db.execute(
            select(Transaction.counterparty_name, Transaction.description).where(
                Transaction.duplicate_of_id.is_(None)
            )
        )
        for name, description in texts.all():
            for text in (name, description):
                for person in person_names(text):
                    found.update(surname.casefold() for surname in surnames(person))
                    full.add(" ".join(person.split()).casefold())
        me = cls(known_surnames=frozenset(found), known_names=frozenset(full))
        for iban in (await db.execute(select(Account.iban).order_by(Account.id))).scalars():
            me._code(iban)
        return me

    def _names(self, line: str) -> tuple[str, int]:
        """Each known full name in the line as PERSON, longest first, and how many: casefolded,
        "STRAUSS" is "Strauß" (#2149), put back on the line's letters: one may fold to two."""
        if self._names_pattern is None:
            names = sorted(self.known_names, key=len, reverse=True)
            alternatives = "|".join(r"\s+".join(re.escape(word) for word in name.split()) for name in names)
            self._names_pattern = re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)", re.IGNORECASE)
        pieces = [letter.casefold() for letter in line]
        origin = [at for at, piece in enumerate(pieces) for _ in piece]
        out, at, found = [], 0, 0
        for match in self._names_pattern.finditer("".join(pieces)):
            out += [line[at : origin[match.start()]], PERSON]
            at, found = origin[match.end() - 1] + 1, found + 1
        return "".join([*out, line[at:]]), found

    def _code(self, number: str) -> str:
        key = "".join(number.split()).upper()
        if key not in self.codes:
            self.codes[key] = f"{ACCOUNT}-{len(self.codes) + 1:02d}"
        return self.codes[key]

    def account(self, number: str | None) -> str:
        """An account number as its code. A hand-kept account's placeholder is coded too, and is
        not counted as an account number."""
        if not number or not number.strip():
            return ""
        code = self._code(number)
        key = "".join(number.split()).upper()
        if _IBAN.fullmatch(key):
            self.numbers.add(key)
            self.counts["account_numbers"] += 1
        return code

    def amount(self, value: float | str) -> str:
        self.counts["amounts"] += 1
        return amount_range(value)

    def day(self, value: date) -> str:
        self.counts["dates"] += 1
        return month_weekday(value)

    def text(self, value: str | None, *, description: bool = False) -> str:
        """A counterparty, or a `description` that keeps no whole number either, with every replacement made."""
        if not value:
            return ""
        line, people = pseudonymise(value, _SALT)
        self.counts["people"] += people
        line = _CODED.sub(PERSON, line)
        if self.known_names:
            line, found = self._names(line)
            self.counts["people"] += found
        elsewhere = bool(self.known_surnames) and not is_business(line)
        # An account number is cut out first and coded whole, so neither a surname nor an amount
        # pattern can take a piece of it and leave the rest standing.
        pieces: list[str] = []
        at = 0
        for start, end, number in find_ibans(line):
            pieces.append(self._rest(line[at:start], elsewhere, description))
            pieces.append(self.account(number))
            at = end
        pieces.append(self._rest(line[at:], elsewhere, description))
        return "".join(pieces)

    def _rest(self, segment: str, elsewhere: bool, description: bool) -> str:
        # Dates and amounts before the surnames: a surname that is also a month word ("T. May")
        # would otherwise turn "5 May 2026" into "5 PERSON 2026" and leave the day standing.
        segment, stamps = _TIMESTAMP.subn(DATE, segment)
        segment, joined = _DAY_MONTH_JOINED.subn(DATE, segment)
        segment, dates = _DATE.subn(DATE, segment)
        eight = sum(1 for match in _EIGHT_DIGITS.finditer(segment) if _a_date_or_the_digits(match) == DATE)
        segment = _EIGHT_DIGITS.sub(_a_date_or_the_digits, segment)
        # The ungrouped form first: the shared pattern would take "00 EUR" out of "1250,00 EUR".
        segment, plain = _AMOUNT_PLAIN.subn(AMOUNT, segment)
        segment, amounts = _AMOUNT.subn(AMOUNT, segment)
        segment, glued = _AMOUNT_GLUED.subn(AMOUNT, segment)
        segment = _GROUPS_BEFORE.sub("", segment)
        segment, whole = _WHOLE_NUMBER.subn(AMOUNT, segment) if description else (segment, 0)
        if elsewhere:
            segment = _LETTERS.sub(self._person, segment)
        self.counts["dates"] += stamps + joined + dates + eight
        self.counts["amounts"] += amounts + glued + plain + whole
        return segment

    def _person(self, match: re.Match[str]) -> str:
        if match.group(0).casefold() in self.known_surnames:
            self.counts["people"] += 1
            return PERSON
        return match.group(0)

    def summary(self, title: str, rows: int) -> list[str]:
        """The lines above the table: what was replaced, and the request to read before sending."""
        counts = self.counts
        return [
            f"# {title}",
            f"# Rows: {rows}. Replaced: account numbers: {len(self.numbers)} different, "
            f"{counts['account_numbers']} in total; names of people: {counts['people']}; "
            f"amounts: {counts['amounts']}; dates: {counts['dates']}.",
            f"# An account number is a code ({ACCOUNT}-01, {ACCOUNT}-02, ...) that stays the same for "
            f"the same number. A person's name is {PERSON}, an amount is a range and a date is its "
            "month and weekday. The ranges are for reading only.",
            "# Please read the whole file before you send it. A first name on its own, a name that "
            "is also a brand, and a payment reference are not recognized and stay as they were. "
            f"Replace what you still recognize with {PERSON}, or delete the row.",
            "# Nothing in Balance was changed: the replacements exist only in this file.",
        ]


def write_csv(summary: list[str], columns: tuple[str, ...], rows: Iterable[dict[str, str]]) -> str:
    """The summary lines, one cell each so a spreadsheet keeps a sentence together, then the table."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for line in summary:
        writer.writerow([line])
    writer.writerow(columns)
    for row in rows:
        writer.writerow([as_text(row[column]) for column in columns])
    return buffer.getvalue()


@dataclass
class TesterExport:
    """The anonymised export (#1562). Each row stands beside the ledger row it came from, so a
    measurement can hold one against the other (`scripts/measure_tester_export.py`); only `rows`
    reach the file."""

    raw: list[dict[str, Any]]
    rows: list[dict[str, str]]
    anonymiser: Anonymiser
    truncated: bool


async def build_export(db: AsyncSession) -> TesterExport:
    """The whole ledger as `build_export_bundle` reads it, every row through the `Anonymiser`."""
    bundle = await build_export_bundle(db)
    anonymiser = await Anonymiser.for_ledger(db)
    iban_of = {account["id"]: account["iban"] for account in bundle["accounts"]}
    category_of = {category["id"]: category["name"] for category in bundle["categories"]}
    made: list[tuple[dict[str, Any], date, dict[str, str]]] = []
    for txn in bundle["transactions"]:
        day = date.fromisoformat(txn["booking_date"])
        made.append(
            (
                txn,
                day,
                {
                    "account": anonymiser.account(iban_of.get(txn["account_id"])),
                    "month_and_weekday": anonymiser.day(day),
                    "amount_range": anonymiser.amount(txn["amount"]),
                    "currency": txn["currency"],
                    "counterparty": anonymiser.text(txn["counterparty_name"]),
                    "counterparty_account": anonymiser.account(txn["counterparty_iban"]),
                    "description": anonymiser.text(txn["description"], description=True),
                    "category": category_of.get(txn["category_id"], "") if txn["category_id"] else "",
                },
            )
        )
    # NO ORDER THAT GIVES THE DAY BACK. Newest first by booking date, with the weekday beside each
    # row, would let a reader count the days of a month off again; within a month the rows go by
    # weekday and text instead.
    # The whole anonymised row breaks a tie on month, weekday and text (the ledger's own order would
    # give the day back), so rows that still tie are identical and their order carries nothing.
    made.sort(
        key=lambda item: (
            -(item[1].year * 12 + item[1].month),
            item[1].weekday(),
            *(item[2][column] for column in EXPORT_COLUMNS),
        )
    )
    return TesterExport(
        raw=[item[0] for item in made],
        rows=[item[2] for item in made],
        anonymiser=anonymiser,
        truncated=bool(bundle["meta"]["transactions_truncated"]),
    )


def export_csv(export: TesterExport) -> str:
    summary = export.anonymiser.summary("Balance: anonymised export for a test round", len(export.rows))
    if export.truncated:
        summary.insert(1, "# The ledger holds more transactions than one export carries: these are the newest.")
    return write_csv(summary, EXPORT_COLUMNS, export.rows)
