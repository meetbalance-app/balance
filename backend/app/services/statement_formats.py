"""CAMT.053 and MT940 as pure parsers, returning the shape the import dialog reads (#102).

WHY THIS FILE EXISTS. The two parsers lived inside `endpoints/transactions.py` and built ORM rows
directly, so only the one-step `/import` route could read a CAMT.053 or MT940 file — the import
dialog's review path (`/import/bank/preflight` → `/import/bank/commit`) runs on the parser
factory in `bank_importers.py` and answered 422 for the very formats its file picker advertised.
The lift here is the fix the issue approved: the same parsing, as functions of text that return
`BankStatementTransaction`, so the factory can register them (`Camt053Parser`, `Mt940Parser` in
`bank_importers.py`) and the one-step route adapts them to rows with its own id and hash rules.

WHAT MUST NOT MOVE. The one-step route's ids (`imp_<sha>` of the CAMT `NtryRef`, else the content
hash of date/amount/IBAN/name/description — for MT940 the DETAILS alone, not the funds-code
fallback the stored description carries) and its re-import key (`camt_entry_source`,
`mt940_entry_source`) are what make a second import of the same file a no-op on every install
that imported before this lift. Each row therefore carries `entry_reference`, `key_description` and
`raw_line` exactly as the route computes them, and the route's tests over ids and source-line hashes
are the measurement.
"""

from __future__ import annotations

import codecs
import hashlib
import logging
import re
import xml.etree.ElementTree as ET
from contextlib import suppress
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring as _safe_fromstring

from app.core.money import decimal_from_text, to_float_for_unconverted
from app.models.transaction import Transaction
from app.services.bank_importers import (
    TWO_ACCOUNTS_REFUSAL,
    BankStatementTransaction,
    ParsedBankStatement,
    ParseEvidence,
    statement_currency,
    within_float_range,
)
from app.services.sepa_remittance import (
    parse_structured_remittance,
    refine_counterparty_name,
    rejoin_wrapped,
)
from app.services.source_line import (
    SourceLineKeyer,
    camt_entry_source,
    key_amount_text,
    mt940_entry_source,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from mt940.models import Amount

# The one-step route's rows: ids and re-import keys, unchanged by the lift


def import_txn_id(
    account_id: str,
    booking_date: date,
    amount: Decimal,
    counterparty_iban: str | None,
    counterparty_name: str | None,
    description: str | None,
) -> str:
    """Deterministic ID so re-importing the same CSV is idempotent; the amount as keys write it."""
    raw = "|".join(
        [
            account_id,
            booking_date.isoformat(),
            key_amount_text(amount),
            counterparty_iban or "",
            (counterparty_name or "").strip().lower(),
            (description or "").strip().lower(),
        ]
    )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"imp_{digest}"


def disambiguate_import_ids(rows: list[Transaction]) -> None:
    """Mutate ``.id`` in place: when two or more parsed rows in this import share
    the same id (a genuine same-day/same-amount/same-counterparty content
    collision -- e.g. two identical coffee purchases -- or two CAMT entries with
    no ``NtryRef``), keep them as separate rows by appending a stable occurrence
    index instead of one silently overwriting the other in the id-keyed dict the
    callers build next.

    Deliberately does NOT use a bank/customer reference as the disambiguator even
    when one is available (MT940 ``:61:`` references are not guaranteed stable
    across statement re-exports covering an overlapping period) -- occurrence
    order within *this* parse pass is the only signal that stays stable across a
    re-import of the *same* file, which is the property ``import_txn_id`` exists
    to guarantee.
    """
    groups: dict[str, list[Transaction]] = {}
    for txn in rows:
        groups.setdefault(txn.id, []).append(txn)
    for base_id, group in groups.items():
        if len(group) <= 1:
            continue
        for i, txn in enumerate(group, start=1):
            txn.id = f"{base_id}_{i}"


def statement_rows_to_transactions(rows: list[BankStatementTransaction], account_id: str) -> list[Transaction]:
    """The one-step route's rows from parsed statement rows: the same ids and the same re-import
    keys the route computed inside its parsers before the lift (#102) — a CAMT entry keyed on the
    bank's `NtryRef` where it issued one, else the content hash; the source-line key over the entry
    source; same-content rows disambiguated by occurrence."""
    keyer = SourceLineKeyer(account_id)
    out: list[Transaction] = []
    for row in rows:
        key_date = row.key_date or row.booking_date
        if row.entry_reference:
            txn_id = f"imp_{hashlib.sha256((account_id + row.entry_reference).encode()).hexdigest()[:24]}"
        else:
            txn_id = import_txn_id(
                account_id,
                key_date,
                row.amount,
                row.counterparty_iban,
                row.counterparty_name,
                row.key_description,
            )
        description = row.description_raw or None
        out.append(
            Transaction(
                id=txn_id,
                account_id=account_id,
                booking_date=row.booking_date,
                amount=to_float_for_unconverted(row.amount),
                currency=row.currency,
                source_line_hash=keyer.key(key_date, row.amount, row.raw_line),
                counterparty_name=row.counterparty_name[:255] if row.counterparty_name else None,
                counterparty_iban=row.counterparty_iban[:34] if row.counterparty_iban else None,
                description=description[:500] if description else None,
                is_manual_override=False,
                is_internal_transfer=False,
            )
        )
    disambiguate_import_ids(out)
    return out

# CAMT.053 XML (ABN AMRO / Rabobank / ING)

_CAMT053_NAMESPACES = re.compile(r"urn:iso:std:iso:20022:tech:xsd:camt\.053\.")

CAMT053_BANK_KEY = "camt053"
CAMT053_BANK_NAME = "CAMT.053 statement"
MT940_BANK_KEY = "mt940"
MT940_BANK_NAME = "MT940 statement"


def is_camt053(text: str) -> bool:
    """True if the text looks like a CAMT.053 XML document."""
    head = text[:2048]
    return bool(_CAMT053_NAMESPACES.search(head) or ("<BkToCstmrStmt" in head and "<?xml" in head))


def _camt053_find(elem: ET.Element, ns: str, *path: str) -> ET.Element | None:
    node: ET.Element | None = elem
    for tag in path:
        if node is None:
            return None
        node = node.find(f"{{{ns}}}{tag}" if ns else tag)
    return node


def _camt053_text(elem: ET.Element, ns: str, *path: str) -> str | None:
    node = _camt053_find(elem, ns, *path)
    return node.text if node is not None else None


def _camt053_party(tx: ET.Element, ns: str, cdi: str) -> tuple[str | None, str | None]:
    """(name, IBAN) of the party one payment names: the creditor of a debit, the debtor of a
    credit. Some versions wrap the name in `<Pty>`."""
    role = "Cdtr" if cdi == "DBIT" else "Dbtr"
    name = _camt053_text(tx, ns, "RltdPties", role, "Nm") or _camt053_text(tx, ns, "RltdPties", role, "Pty", "Nm")
    iban = _camt053_text(tx, ns, "RltdPties", f"{role}Acct", "Id", "IBAN")
    return name, "".join(iban.split()).upper() if iban else None


_XML_ENCODING_RE = re.compile(r"""<\?xml[^>]*?\sencoding\s*=\s*["']([^"']+)["']""")


def _camt053_root(source: str | bytes) -> tuple[ET.Element, str, ET.Element]:
    """The document, its namespace and the `BkToCstmrStmt` element — or a ValueError that says why.
    Text is parsed as the reader decoded it, never again under its own declaration (#2023)."""
    try:
        if isinstance(source, str) and (declared := _XML_ENCODING_RE.match(source)):
            codecs.lookup(declared[1])
        root = _safe_fromstring(source)
    except (ET.ParseError, DefusedXmlException) as exc:
        raise ValueError(f"Invalid XML: {exc}") from exc
    except LookupError as exc:
        # A declared encoding Python has no codec for (`encoding="UZF-8"`) answered 500 (#1750).
        raise ValueError(
            "Invalid XML: the file's XML declaration names a character encoding that cannot be read."
        ) from exc
    ns_match = re.match(r"\{([^}]+)\}", root.tag)
    ns = ns_match.group(1) if ns_match else ""
    bk = _camt053_find(root, ns, "BkToCstmrStmt")
    if bk is None:
        raise ValueError("No <BkToCstmrStmt> element found — is this a CAMT.053 file?")
    return root, ns, bk


def _camt053_read_before(text: str, ns: str, statements: list[ET.Element]) -> dict[ET.Element, ET.Element]:
    """{entry: the entry as read before #2023, the text encoded to UTF-8 and parsed under a declared
    other encoding}, so an entry keyed on its XML keeps the key it was imported under. Empty where
    the two readings are one, or the reading before refused the file."""
    declared = _XML_ENCODING_RE.match(text)
    if text.isascii() or declared is None or codecs.lookup(declared[1]).name == "utf-8":
        return {}
    try:
        _root, _ns, bk = _camt053_root(text.encode("utf-8", errors="replace"))
    except ValueError:
        return {}
    entry, statement = (f"{{{ns}}}Ntry", f"{{{ns}}}Stmt") if ns else ("Ntry", "Stmt")
    now = [ntry for stmt in statements for ntry in stmt.findall(entry)]
    before = [ntry for stmt in bk.findall(statement) for ntry in stmt.findall(entry)]
    return dict(zip(now, before, strict=False)) if len(now) == len(before) else {}  # equal by the check


_CAMT053_NOT_A_NUMBER = (
    "The amount is not a number. The entry was skipped rather than imported without an amount."
)
_CAMT053_NOT_FINITE = (
    "The amount is not a finite number. The entry was skipped rather than imported without an amount."
)
CAMT053_NEGATIVE_AMOUNT = (
    "The amount is negative, while the credit or debit mark gives the direction. The entry was "
    "skipped rather than imported with its sign read twice."
)
CAMT053_NO_DIRECTION = (
    "The entry has no credit or debit mark (CRDT or DBIT). The entry was skipped rather than "
    "imported with a guessed sign."
)
CAMT053_NOT_BOOKED = (
    "The bank marks the entry as not booked (pending, or for information only). The entry was "
    "skipped rather than imported as a booked payment."
)
_NOT_FINITE_WORDS = re.compile(r"[+-]?(?:nan|inf|infinity)", re.IGNORECASE)


def _camt053_amount(text: str) -> Decimal:
    """An entry's `<Amt>` read into a `Decimal`, exactly, a comma read as the decimal point
    (#1848). A refusal is a sentence that names the field and why, never the figure (#1775):
    "NaN" and "inf", which `float()` read, are not a finite number; anything else that is not a
    number written out (`decimal_from_text`) is not a number."""
    try:
        return decimal_from_text(text.replace(",", "."))
    except ValueError:
        sentence = _CAMT053_NOT_FINITE if _NOT_FINITE_WORDS.fullmatch(text.strip()) else _CAMT053_NOT_A_NUMBER
        raise ValueError(sentence) from None


def count_camt053_entries(text: str) -> int:
    """How many entries the document holds, for the preview; 0 when it does not parse."""
    try:
        _root, ns, bk = _camt053_root(text)
    except ValueError:
        return 0
    return sum(
        len(stmt.findall(f"{{{ns}}}Ntry" if ns else "Ntry"))
        for stmt in bk.findall(f"{{{ns}}}Stmt" if ns else "Stmt")
    )


def parse_camt053(text: str) -> tuple[ParsedBankStatement, list[dict[str, object]]]:
    """Parse CAMT.053 XML into statement rows.

    Handles all common namespace versions (002–011) used by Dutch banks. Returns the statement
    and the per-entry errors (dicts with row + message); raises ValueError for a file that is
    not a CAMT.053 document at all.
    """
    _root, ns, bk = _camt053_root(text)
    errors: list[dict[str, object]] = []
    rows: list[BankStatementTransaction] = []
    account_iban: str | None = None

    statements = bk.findall(f"{{{ns}}}Stmt" if ns else "Stmt")
    # ONE FILE, ONE ACCOUNT (#1348). An import writes to the account the reader chose, so a file
    # holding statements for two accounts booked the second account's entries onto the first. It is
    # refused, and the sentence says how to proceed, rather than half of it landing on the wrong account.
    # An account without an IBAN is named in <Othr><Id>, and it counts too (#1620).
    ibans = {
        "".join(iban.split()).upper()
        for stmt in statements
        if (
            iban := _camt053_text(stmt, ns, "Acct", "Id", "IBAN")
            or _camt053_text(stmt, ns, "Acct", "Id", "Othr", "Id")
        )
    }
    if len(ibans) > 1:
        raise ValueError(TWO_ACCOUNTS_REFUSAL)
    entries_before = _camt053_read_before(text, ns, statements)
    idx = 0

    for stmt in statements:
        stmt_currency = _camt053_text(stmt, ns, "Acct", "Ccy") or "EUR"
        stmt_iban = _camt053_text(stmt, ns, "Acct", "Id", "IBAN")
        if stmt_iban and not account_iban:
            account_iban = "".join(stmt_iban.split()).upper()

        for ntry in stmt.findall(f"{{{ns}}}Ntry" if ns else "Ntry"):
            idx += 1
            try:
                # A PENDING ENTRY IS NOT A BOOKED ONE (#1962): PDNG, or INFO, in `Sts` or its `Cd`.
                status = _camt053_text(ntry, ns, "Sts", "Cd") or _camt053_text(ntry, ns, "Sts")
                if (status or "").strip().upper() not in ("", "BOOK"):
                    raise ValueError(CAMT053_NOT_BOOKED)
                amt_elem = _camt053_find(ntry, ns, "Amt")
                if amt_elem is None or not amt_elem.text:
                    raise ValueError("No amount found in entry")
                # THE SENTENCE NAMES THE FIELD, NEVER ITS VALUE (#1775). Exact (#1848), and handed on
                # exact (#1852); never negative, as the mark gives the sign (#1962).
                exact = _camt053_amount(amt_elem.text)
                if exact.is_signed():
                    raise ValueError(CAMT053_NEGATIVE_AMOUNT)
                try:
                    raw_amount = within_float_range(exact)
                except ValueError:
                    # "1e999" or 400 digits hold no float (`float()` makes them an infinity, #1775).
                    raise ValueError(_CAMT053_NOT_FINITE) from None
                cdi = (_camt053_text(ntry, ns, "CdtDbtInd") or "").strip().upper()
                if cdi not in ("CRDT", "DBIT"):
                    raise ValueError(CAMT053_NO_DIRECTION)
                amount = raw_amount if cdi == "CRDT" else raw_amount.copy_negate()
                amt_ccy = statement_currency(amt_elem.get("Ccy") or stmt_currency)

                booked = _camt053_text(ntry, ns, "BookgDt", "Dt")
                value_day = _camt053_text(ntry, ns, "ValDt", "Dt")
                # A day with a time is the bank's day, its zone read past as in OFX (#1962, #2119).
                booking_date_str = (
                    booked
                    or _camt053_text(ntry, ns, "BookgDt", "DtTm")
                    or value_day
                    or _camt053_text(ntry, ns, "ValDt", "DtTm")
                )
                if not booking_date_str:
                    raise ValueError("No booking date found in entry")
                try:
                    booking_date = date.fromisoformat(booking_date_str[:10])
                except ValueError:
                    raise ValueError(
                        "The booking date is not a date written as year-month-day. The entry was "
                        "skipped rather than imported on a guessed day."
                    ) from None
                read_before = booked or value_day
                key_date = None
                if read_before is not None and read_before != booking_date_str:
                    with suppress(ValueError):
                        key_date = date.fromisoformat(read_before[:10])

                ntry_ref = _camt053_text(ntry, ns, "NtryRef") or ""

                # EVERY PAYMENT AND EVERY TEXT OF THE ENTRY (#1963). A card payment names its merchant
                # in the additional text alone; a batch holds one `TxDtls` per payment and stays the
                # one row the account moved by, as the bank link delivers it, marked: its party is the
                # one its payments name, none where they name several.
                q = f"{{{ns}}}" if ns else ""
                payments = ntry.findall(f"{q}NtryDtls/{q}TxDtls")
                parties = {party for tx in payments if (party := _camt053_party(tx, ns, cdi)) != (None, None)}
                counterparty_name, counterparty_iban = next(iter(parties)) if len(parties) == 1 else (None, None)
                texts = [
                    *(line.text for tx in payments for line in tx.findall(f"{q}RmtInf/{q}Ustrd")),
                    *(_camt053_text(tx, ns, "AddtlTxInf") for tx in payments),
                    _camt053_text(ntry, ns, "AddtlNtryInf"),
                ]
                description = " | ".join(dict.fromkeys(t.strip() for t in texts if t and t.strip())) or None
                if not parties:
                    # A bank's text in columns of 33 (ABN AMRO's) parts its fields with runs of spaces.
                    counterparty_name = refine_counterparty_name(None, re.sub(r" {2,}", " | ", description or ""))
                rows.append(
                    BankStatementTransaction(
                        line_number=idx,
                        booking_date=booking_date,
                        description_raw=description or "",
                        merchant_clean=counterparty_name or (description or "")[:80],
                        amount=amount,
                        currency=amt_ccy,
                        counterparty_iban=counterparty_iban,
                        counterparty_name=counterparty_name,
                        # The re-import key (#794): the bank's entry reference when it issued one,
                        # else the entry's own XML as read before #2023 — what a parser change cannot move.
                        raw_line=camt_entry_source(
                            ntry_ref, ET.tostring(entries_before.get(ntry, ntry), encoding="unicode")
                        ),
                        evidence=ParseEvidence(
                            parse_strategy="camt053", warnings=["batch_entry"] if len(payments) > 1 else []
                        ),
                        entry_reference=ntry_ref or None,
                        key_description=description,
                        key_date=key_date,
                    )
                )
            except (ValueError, TypeError, AttributeError) as exc:
                errors.append({"row": idx, "message": str(exc)})

    return ParsedBankStatement(CAMT053_BANK_KEY, CAMT053_BANK_NAME, account_iban, rows), errors


# MT940 (SWIFT message)

# MT940 tags sit at the start of a line. Anchoring matters: a plain CSV holding
# a timestamp like ``09:20:15`` contains ``:20:`` and would otherwise be claimed
# as MT940 and import nothing at all.
_MT940_TAG_RE = re.compile(r"^:(?:20|60F|60M):", re.MULTILINE)
# The account a statement is for, one `:25:` per statement (#1455). A CRLF file leaves its carriage
# return in the capture; the whitespace split that normalises the value takes it out again.
_MT940_ACCOUNT_RE = re.compile(r"^:25:(.+)$", re.MULTILINE)


def is_mt940(text: str) -> bool:
    """True if the text looks like an MT940 SWIFT file (judged on its first 512 characters)."""
    return _MT940_TAG_RE.search(text[:512]) is not None


# Where an entry starts, as the parse below finds one (#2944): `drop_dot_decimal_entries` splits the
# text at every line break `str.splitlines` knows and joins it with "\n", the library then drops the
# lines that are empty, spaces or a lone "-" and finds a tag at the start of a line, `^:\n?61[A-Z]?:`,
# so a line that is ":" and spaces may stand before the "61", with such lines between. Counted on the
# text as it arrives, a file with other line breaks as it is read. A CRLF counts as two breaks with an
# empty line between, which the library drops too, so each break is one character and the pattern
# has one way to match a text. Its repeats are possessive: Python keeps a backtrack point for every
# line a plain repeat reads, 1.4 GB for a ":" and five million line feeds; none is kept now.
_MT940_LINE_BREAK = "[\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]"
_MT940_LINE_SPACE = "[^\\S\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]"
_MT940_ENTRY_START_RE = re.compile(
    rf"(?:\A|{_MT940_LINE_BREAK}):"
    rf"(?:{_MT940_LINE_SPACE}*+{_MT940_LINE_BREAK}(?:{_MT940_LINE_SPACE}*+(?:-{_MT940_LINE_SPACE}*+)?+{_MT940_LINE_BREAK})*+)?+"
    r"61[A-Z]?:"
)


def count_mt940_entries(text: str, at_most: int) -> int:
    """The `:61:` entries of an MT940 text, read no further than `at_most` of them (#2944).

    Each row `parse_mt940` gives, a transaction or a skipped entry, comes from one of them, so a file
    with more entries than a row cap is refused before the library reads it: the library holds the
    whole file at once, and a 5 MB file of tiny entries took about 9 s and 430 MB to its 413. An entry
    without the type code SWIFT requires, which the library would merge with the next, is a skipped
    entry since #2947, so the count is the rows for every file the library reads.
    """
    seen = 0
    for _ in _MT940_ENTRY_START_RE.finditer(text):
        seen += 1
        if seen >= at_most:
            break
    return seen


def _iban_check_digits_hold(compact: str) -> bool:
    return int("".join(str(int(ch, 36)) for ch in compact[4:] + compact[:4])) % 97 == 1


# MT940 mandates the decimal comma, and the library's amount capture is
# `[\d,]{1,15}`, so a dot-separated amount truncates: "10.50" parses as 10. The
# leftover text then swallows the entry entirely and merges its `:86:` details
# into the following one, so the row cannot be left in place either.
#
# Detection is by INVERSE match, not by shape: the first pattern mirrors
# mt940.tags.Statement field-for-field up to the amount and captures whatever
# stands where the amount belongs; the second says what a conformant amount
# looks like (SWIFT: digits, comma decimal separator, at most 2 fraction
# digits, 15 characters in all, the comma included: the library reads no more). Anything else —
# `10.5`, `10.500`, `1.234,56`, `1,234.56`, `1.234.567,89`, `123456789012345,99` — is non-conformant
# and gets dropped as a visible skipped row, a form nobody anticipated included.
# `\s*` between the value date and the entry date: mt-940 5.0.0 widens its own statement pattern
# there, and a guard that cannot read a line the parser accepts is a guard with a hole in it. Both
# possessive (#2947): giving a space back never lets digits or a mark match, and a plain pair is
# quadratic in the length of a line of spaces.
_MT940_ENTRY_AMOUNT_RE = re.compile(r"^\d{6}\s*+(?:\d{4})?\s*+R?[DC][A-Z]?[\n ]?([\d.,]{1,20})")
_MT940_CONFORMANT_AMOUNT_RE = re.compile(r"^(?=.{1,15}$)\d+,\d{0,2}$")
# What stands where the library reads the amount, read as wide as the first pattern reads it.
_MT940_AMOUNT_AS_WRITTEN_RE = re.compile(r"[\d.,]{1,20}")
# An entry is any `:61:` tag, with or without a sub-tag: the library reads `:61A:` as `:61:` (#2947).
_MT940_ENTRY_TAG_RE = re.compile(r":61[A-Z]?:")


def _entry_amount_is_nonconformant(entry: str) -> bool:
    """`is_nonconformant_entry_amount` for the text behind an entry's tag."""
    m = _MT940_ENTRY_AMOUNT_RE.match(entry)
    if m is None:
        return True  # an entry line whose amount cannot be located: fail CLOSED
    return _MT940_CONFORMANT_AMOUNT_RE.match(m.group(1)) is None


def is_nonconformant_entry_amount(line: str) -> bool:
    """True when a `:61:` line's amount is not the SWIFT comma form (and so unparseable).

    THE TWO NO-MATCH CASES ARE NOT THE SAME CASE, and treating them as one is what put a hole in
    the promise three comments above this one: "a form nobody anticipated fails closed (rejected,
    reported) instead of silently truncating". A single `return False` on no-match meant the exact
    opposite — False here means *this amount is fine* — so the promise held for every shape the
    pattern already anticipated, which is every shape except the ones the sentence was written for.

    A line that is not an entry line has no amount to judge. A line that IS one and cannot be read
    is the dangerous case: its amount reaches a parser that truncates `10.50` to `10`, and nothing
    is reported. The row imports 50 cents lighter and looks entirely ordinary.

    So: not an entry line -> False. An entry line this cannot read -> True, rejected and surfaced
    as a skipped row for a human, per the owner's ruling on #100. Whatever shape a future parser
    accepts, an entry it cannot read never becomes money.
    """
    tag = _MT940_ENTRY_TAG_RE.match(line)
    if tag is None:
        return False  # not a `:61:` entry line — there is no amount here to judge
    return _entry_amount_is_nonconformant(line[tag.end() :])


# A tag as the library finds one at the start of a line, the leading ":" aside (it may stand alone on
# the line before, #2947): two digits or "NS", an optional capital sub-tag, a colon.
_MT940_TAG_AFTER_COLON_RE = re.compile(r"([0-9]{2}|NS)([A-Z]?):")
# The library reads no more than five lines for an entry: its pattern crosses a line break in at most
# four places (the two optional entry-date halves, before the amount, before the extra details).
_MT940_ENTRY_MOST_LINES = 5
# An entry SWIFT allows is about 100 characters; the library takes longer supplementary details (Wise,
# its issue #117). Its pattern backtracks over a long line it cannot read, about 2 s a megabyte, so an
# entry longer than this is skipped unread (#2947).
_MT940_ENTRY_MOST_CHARACTERS = 2_048


def _mt940_tag_id(digits_or_ns: str) -> int | str:
    """A tag's id as the library looks it up (`Transactions.normalize_tag_id`)."""
    return int(digits_or_ns) if digits_or_ns.isdigit() else digits_or_ns


def _mt940_next_line(lines: list[str], i: int) -> int:
    """The first line from `i` on that the library reads: it drops a line that is empty, spaces or a
    lone "-" (`Transactions.strip`)."""
    while i < len(lines) and lines[i].strip() in ("", "-"):
        i += 1
    return i


def _mt940_tag_at(lines: list[str], i: int, ids: frozenset[int | str]) -> tuple[str, int, str] | None:
    """The tag the library finds where line `i` starts, as (tag with sub-tag, the line its text starts
    on, that text), or None.

    The library joins the lines it reads with "\\n" and finds a tag at `^:\\n?<tag>:`, so a tag is
    ":61:" at the start of a line or a line that is ":" with "61:" starting the next line it reads
    (#2947): a lone ":" and spaces, then empty, spaces and "-" lines, then the rest of the tag.
    """
    line = lines[i].rstrip()
    if not line.startswith(":"):
        return None
    j = i
    found = _MT940_TAG_AFTER_COLON_RE.match(line, 1)
    if found is None and line == ":":
        j = _mt940_next_line(lines, i + 1)
        if j < len(lines):
            line = lines[j].rstrip()
            found = _MT940_TAG_AFTER_COLON_RE.match(line)
    if found is None or _mt940_tag_id(found.group(1)) not in ids:
        return None
    return found.group(1) + found.group(2), j, line[found.end() :]


def _entry_is_misread(tags: Mapping[int | str, Any], tag: str, text: list[str]) -> bool:
    """True when the library would book this entry other than as it is written (#2947).

    `text` is the entry's text as the library reads it, a line to an element; one longer than
    `_MT940_ENTRY_MOST_CHARACTERS` is not read and counts as misread. Its amount is judged as
    above, and then as the library itself reads the entry, with its own pattern: what stands where it
    reads the amount must be that amount, and it must read a type code behind it. An entry without
    one is merged with the entry after it, the earlier amount overwritten by the later and no row
    reported (`Transactions._process_statement_tag`). A text the library cannot read makes the
    library refuse the whole file, so it raises `ValueError` here, before the library reads a tag.
    """
    data = "\n".join(text).strip()
    if len(data) > _MT940_ENTRY_MOST_CHARACTERS or _entry_amount_is_nonconformant(text[0]):
        return True
    read = (tags.get(tag) or tags[61]).re.match(data)
    if read is None:
        raise ValueError("an entry the library cannot read")
    written = _MT940_AMOUNT_AS_WRITTEN_RE.match(data, read.start("amount"))
    return (
        written is None
        or written.group() != read.group("amount")
        or _MT940_CONFORMANT_AMOUNT_RE.match(written.group()) is None
        or read.group("id") is None
    )


# The `:86:` and `:NS:` tags belong to the `:61:` entry above them, as the library files them.
_MT940_DETAIL_TAG_IDS = frozenset({86, "NS"})


def drop_dot_decimal_entries(text: str) -> tuple[str, list[int]]:
    """Strip `:61:` entries whose amount uses a dot separator.

    Returns the cleaned statement text and the 1-based source line numbers that
    were removed, so the caller can report them as skipped rows.

    Dropped, never repaired: recovering the value would be a guess about someone's money, and the
    owner settled it so (#100). How an amount is judged is said above `_MT940_ENTRY_AMOUNT_RE`, and
    `_entry_is_misread` says the rest. An entry is found as the library finds one (#2947): `:61A:`,
    and a tag whose ":" stands alone on the line before, are entries too. Raises `ValueError` for an
    entry the library cannot read, where the library would refuse the whole file.
    """
    import mt940

    # The tags the library acts on, by id; a tag with any other id is read as text of the one before.
    tags = mt940.tags.TAG_BY_ID
    ids = frozenset(tags)
    lines = text.splitlines()
    kept: list[str] = []
    dropped: list[int] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        starts = line.startswith(":") and (line.startswith(":61") or line.rstrip() == ":")
        tag = _mt940_tag_at(lines, i, ids) if starts else None
        if tag is None or _mt940_tag_id(tag[0][:2]) != 61:
            kept.append(line)
            i += 1
            continue
        entry = [tag[2]]
        j = tag[1] + 1
        while len(entry) <= _MT940_ENTRY_MOST_LINES:
            j = _mt940_next_line(lines, j)
            if j >= len(lines) or _mt940_tag_at(lines, j, ids) is not None:
                break
            entry.append(lines[j].rstrip())
            j += 1
        if not _entry_is_misread(tags, tag[0], entry):
            kept.append(line)
            i += 1
            continue
        dropped.append(i + 1)
        # Consume the entry's own lines, and its `:86:` and `:NS:` tags, with it.
        i = tag[1] + 1
        while i < len(lines):
            follows = _mt940_tag_at(lines, i, ids)
            if follows is not None and _mt940_tag_id(follows[0][:2]) not in _MT940_DETAIL_TAG_IDS:
                break
            i += 1
    return "\n".join(kept), dropped


# Where the library finds a tag (#2947), found as `_MT940_ENTRY_START_RE` finds an entry.
_MT940_TAG_START_RE = re.compile(
    rf"(?:\A|{_MT940_LINE_BREAK}):"
    rf"(?:{_MT940_LINE_SPACE}*+{_MT940_LINE_BREAK}(?:{_MT940_LINE_SPACE}*+(?:-{_MT940_LINE_SPACE}*+)?+{_MT940_LINE_BREAK})*+)?+"
    r"([0-9]{2}|NS)[A-Z]?:"
)
# The library's work per file grows with its tags, and with the square of an entry's `:86:` and `:NS:`
# tags: it adds each one's text to the entry's by copying the whole (`Transactions._update_transaction`).
# Under the 5 MB and row caps a file of `:86:` lines for one entry took 65 s, of `:NS:` lines 107 s,
# and one of 9,000 entries with their `:86:` lines 9 s (#2947). A bank writes one or two of them to an
# entry and a few tags to a statement, so these bounds read any file one writes within the row cap.
_MT940_MOST_TAGS = 100_000
_MT940_MOST_DETAIL_TAGS = 64
MT940_TOO_MANY_TAGS = (
    f"Could not parse MT940 file: it holds more tags than a bank statement does (more than "
    f"{_MT940_MOST_TAGS:,} in all, or more than {_MT940_MOST_DETAIL_TAGS} :86: or :NS: tags to one entry)."
)


class _Mt940TooManyTags(ValueError):
    """A file whose tags would keep the library busy for minutes, refused before it reads one."""


def _refuse_mt940_tag_floods(text: str, ids: frozenset[int | str]) -> None:
    """Raise `_Mt940TooManyTags` for a text past `_MT940_MOST_TAGS` or `_MT940_MOST_DETAIL_TAGS`.

    Counted as the library files the tags of the text it reads: a `:86:` or `:NS:` belongs to the last
    `:61:` before it, whatever stands between, and one before the first `:61:` to none.
    """
    tags = 0
    details: int | None = None
    for found in _MT940_TAG_START_RE.finditer(text):
        tag = _mt940_tag_id(found.group(1))
        if tag not in ids:
            continue
        tags += 1
        if tag == 61:
            details = 0
        elif tag in _MT940_DETAIL_TAG_IDS and details is not None:
            details += 1
        if tags > _MT940_MOST_TAGS or (details or 0) > _MT940_MOST_DETAIL_TAGS:
            raise _Mt940TooManyTags(MT940_TOO_MANY_TAGS)


# ABN AMRO packs its :86: counterparty as space-padded Dutch labels ("NAAM:", "IBAN:") rather than
# the SEPA "/NAME//IBAN/" slash-tags, so the shared remittance parser, which splits on "|", needs a
# delimiter in front of each label. The bank pads every field to a fixed column width, so a run of
# >=2 spaces reliably precedes the next label. Read from the start of a run and possessively (#2947):
# a match ends where its run ends, so no other start or length can match, and a plain `\s{2,}` tried
# every one, the square of the run's length: 9,990 entries of 460 spaces each took 120 s.
_ABN_LABEL_BOUNDARY_RE = re.compile(
    r"(?<!\s)\s{2,}+(?=(?:IBAN|BIC|NAAM|OMSCHRIJVING|KENMERK|MACHTIGING|INCASSANT)\s*:)",
    re.IGNORECASE,
)
# The acceptgiro's payment reference reads as a `Kenmerk`, so it ends the name before it (#1963).
_ABN_PAYMENT_REFERENCE_RE = re.compile(r"\bBETALINGSKENM\.?(?=\s*:)", re.IGNORECASE)
# A BEA/GEA card-terminal :86: carries no labels — the merchant sits between the
# "DD.MM.YY/HH.MM" timestamp and ",PAS<n>". Cut a boundary right after the
# timestamp so the shared ",PAS" merchant extractor isolates just the merchant.
_ABN_BEA_TIMESTAMP_RE = re.compile(r"(?<=\d{2}\.\d{2}\.\d{2}/\d{2}\.\d{2})\s++")


def _abn_freeformat_to_pipes(details: str) -> str:
    """Rewrite ABN AMRO free-format :86: text into the "|"-delimited shape the
    SEPA remittance parser reads, so its labelled fields become extractable."""
    piped = _ABN_LABEL_BOUNDARY_RE.sub(" | ", details)
    return _ABN_BEA_TIMESTAMP_RE.sub(" | ", piped, count=1)


_IBAN_SHAPE = r"[A-Z]{2}\d{2}[A-Z0-9]{4,30}"
_MT940_TAGGED_IBAN_RE = re.compile(rf"/(?:CNTP|IBAN)/({_IBAN_SHAPE})\b")
_MT940_BARE_IBAN_RE = re.compile(rf"\b({_IBAN_SHAPE})\b")
_MT940_CREDITOR_ID_RE = re.compile(r"/CSID/[A-Z0-9]+|INCASSANT\s*:\s*[A-Z0-9]+", re.IGNORECASE)


def _mt940_counterparty_iban(details: str, joined: str, piped: str) -> str | None:
    """The account a `:86:` names for the counterparty: a SEPA tag, else the `IBAN:` label, else the
    first bare word whose check digits hold, from the joined lines (where a glued line end fails
    them) or the lines as cut. Never a direct debit's creditor ID, in `/CSID/` or behind
    `INCASSANT:`: it reads as an IBAN, and it led the label in ABN AMRO's direct debits (#1963)."""
    if tagged := _MT940_TAGGED_IBAN_RE.search(joined):
        return tagged.group(1)
    labelled = parse_structured_remittance(piped).get("iban", "").replace(" ", "").upper()
    if re.fullmatch(_IBAN_SHAPE, labelled):
        return labelled
    for text in (joined, details):
        for word in _MT940_BARE_IBAN_RE.findall(_MT940_CREDITOR_ID_RE.sub(" ", text)):
            if _iban_check_digits_hold(word):
                return word
    return None


def _mt940_amount(amount: Amount, status: object) -> Decimal:
    """An entry's amount as the mt940 library reads it from the statement's text: a `Decimal`,
    exactly, kept as one (#1848).

    The library negates a bare "D" only, so a reversal of a credit (RC — the money leaves again)
    stays positive and would book as income; it is negated here. RD, a reversal of a debit, is
    correctly positive already.
    """
    value = amount.amount
    # `copy_negate`, not `-`: the minus of a Decimal rounds to its context's precision.
    return value.copy_negate() if str(status or "").upper() == "RC" else value


_MT940_LIBRARY_TAG_LINE_RE = re.compile(r":(?:\d{2}|NS)[A-Z]?:")


def _mt940_details_as_written(text: str) -> dict[str, list[list[str]]]:
    """Each `:86:` of `text` as the file's lines, under the details the library hands over for it,
    which lose the space a line ends with: "/NAME/J. " and "JANSEN" read as one word (#2153)."""
    blocks: list[list[str]] = []
    inside = False
    for line in text.split("\n"):
        if _MT940_LIBRARY_TAG_LINE_RE.match(line):
            inside = line.startswith(":86:")
            blocks += [[line[4:]]] if inside else []
        elif inside and line.strip() not in ("", "-"):
            blocks[-1].append(line)
    found: dict[str, list[list[str]]] = {}
    for lines in blocks:
        found.setdefault("\n".join(line.rstrip() for line in lines).strip(), []).append(lines)
    return found


def parse_mt940(text: str) -> tuple[ParsedBankStatement, list[dict[str, object]]]:
    """Parse MT940 text into statement rows using the mt-940 library.

    Returns the statement and the per-entry errors; raises ValueError for a file the library
    cannot read at all (the message never carries a statement line).
    """
    import mt940

    # ONE FILE, ONE ACCOUNT (#1455), as CAMT.053 since #1348. `:25:` names the account each
    # statement in the file is for, and the library keeps only the last one it read while it hands
    # every entry of every statement over as one list, so a file for two accounts booked both onto
    # the account the reader chose. Refused with the sentence CAMT.053 uses, before a row is read;
    # the accounts are counted, never echoed, because the sentence reaches the reader verbatim.
    accounts = {"".join(match.group(1).split()).upper() for match in _MT940_ACCOUNT_RE.finditer(text)}
    if len(accounts) > 1:
        raise ValueError(TWO_ACCOUNTS_REFUSAL)

    errors: list[dict[str, object]] = []
    rows: list[BankStatementTransaction] = []

    # The library's tag parser logs the raw failing statement line at ERROR —
    # amounts, IBANs and references. Per-row problems are reported through the
    # returned `errors` list instead, so nothing is lost by silencing it.
    logging.getLogger("mt940").setLevel(logging.CRITICAL)

    try:
        # Do not pass `processors=`: it REPLACES the library defaults rather than
        # extending them. Forcing a currency there relabels a USD/GBP statement as
        # EUR, and it drops `date_fixup_pre_processor`, which clamps the 30/360
        # February dates some banks emit. The currency comes from the balance tags.
        cleaned, dot_decimal_lines = drop_dot_decimal_entries(text)
        # Bounded before the library reads a tag (#2947): the reason a file is refused, never a line.
        _refuse_mt940_tag_floods(cleaned, frozenset(mt940.tags.TAG_BY_ID))
        for line_no in dot_decimal_lines:
            errors.append(
                {
                    "row": line_no,
                    # Never echo the statement line itself — it carries the amount.
                    "message": (
                        "Entry is not a valid MT940 entry (SWIFT requires an amount of digits with a "
                        "comma decimal separator, at most two fraction digits and 15 characters, "
                        "followed by a transaction type code). The entry was skipped rather than "
                        "imported with a wrong amount."
                    ),
                }
            )
        statements = mt940.models.Transactions()
        statements.parse(cleaned)
    except _Mt940TooManyTags:
        raise
    except Exception:  # noqa: BLE001
        # The exception text embeds the failing statement line, which must not reach the caller: this
        # message is surfaced verbatim as a 422, and `from None` keeps it out of a chained traceback.
        raise ValueError("Could not parse MT940 file: the file is not a valid MT940 statement.") from None

    account_raw = statements.data.get("account_identification") if hasattr(statements, "data") else None
    account_iban = "".join(str(account_raw).split()).upper() if account_raw else None
    # `:25:NL91ABNA0417164300EUR`: the code is no part of the IBAN, as its check digits say (#1962).
    if (
        account_iban
        and re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{4,30}[A-Z]{3}", account_iban)
        and _iban_check_digits_hold(account_iban[:-3])
        and not _iban_check_digits_hold(account_iban)
    ):
        account_iban = account_iban[:-3]
    if account_iban and not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{4,30}", account_iban):
        account_iban = None

    as_written = _mt940_details_as_written(cleaned)
    for idx, txn in enumerate(statements.transactions, start=1):
        try:
            d = txn.data
            # Booked on the `:61:` entry date; the id and key keep the value date (#1962).
            raw_date = d.get("date") or d.get("entry_date")
            if raw_date is None:
                raise ValueError("No booking date in MT940 transaction")
            key_date = (
                raw_date if isinstance(raw_date, date) else date.fromisoformat(str(raw_date)[:10])
            )
            entry_date = d.get("entry_date")
            booking_date = entry_date if isinstance(entry_date, date) else key_date

            amount_obj = d.get("amount")
            if amount_obj is None:
                raise ValueError("No amount in MT940 transaction")
            # The sign must be set before the id below, so the hash sees the corrected sign.
            raw_amount = within_float_range(_mt940_amount(amount_obj, d.get("status")))
            currency = statement_currency(str(amount_obj.currency or "EUR"))

            details: str = str(d.get("transaction_details") or "").strip()
            funds_code: str = str(d.get("funds_code") or "").strip()

            # The bank cuts the details into lines of 65, mid-value, joined as the file has them (#1963,
            # #2153): the party is `/NAME/`, third behind ING's `/CNTP/`, else ABN AMRO's labels or ",PAS".
            lines = (as_written.get(details) or [details.splitlines()]).pop(0)
            joined = rejoin_wrapped(_ABN_PAYMENT_REFERENCE_RE.sub("KENMERK", "\n".join(lines)).splitlines())
            piped = _abn_freeformat_to_pipes(joined)
            counterparty_iban = _mt940_counterparty_iban(details, joined, piped)
            name_match = re.search(r"/NAME/([^/|]{1,80})", joined, re.IGNORECASE) or re.search(
                r"/CNTP/[^/|]*/[^/|]*/([^/|]{1,80})", joined, re.IGNORECASE
            )
            counterparty_name = name_match.group(1).strip() if name_match else refine_counterparty_name(None, piped)

            description = details or funds_code
            rows.append(
                BankStatementTransaction(
                    line_number=idx,
                    booking_date=booking_date,
                    description_raw=description,
                    merchant_clean=counterparty_name or description[:80],
                    amount=raw_amount,
                    currency=currency,
                    counterparty_iban=counterparty_iban,
                    counterparty_name=counterparty_name,
                    # The re-import key (#794): the entry's own fields as the library hands them over.
                    raw_line=mt940_entry_source(d),
                    evidence=ParseEvidence(parse_strategy="mt940"),
                    # The MT940 :61: reference is not unique across files, so the one-step route
                    # keys the row on its content — the details alone, never the funds code.
                    entry_reference=None,
                    key_description=details or None,
                    key_date=key_date,
                )
            )
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            errors.append({"row": idx, "message": str(exc)})

    return ParsedBankStatement(MT940_BANK_KEY, MT940_BANK_NAME, account_iban, rows), errors


# The two formats as parsers the import dialog's factory reads (#102)


class Camt053Parser:
    """CAMT.053 through the dialog: the same rows the one-step route imports, reviewed first."""

    bank_key = "camt053"
    bank_name = "CAMT.053 statement"

    @classmethod
    def matches(cls, text: str) -> bool:
        return is_camt053(text)

    def parse(self, text: str) -> ParsedBankStatement:
        parsed, errors = parse_camt053(text)
        parsed.skipped = [f"entry {e['row']}: {e['message']}" for e in errors]
        return parsed


class Mt940Parser:
    """MT940 through the dialog. A non-conformant amount is a skipped entry the dialog names (#100)."""

    bank_key = "mt940"
    bank_name = "MT940 statement"

    @classmethod
    def matches(cls, text: str) -> bool:
        return is_mt940(text)

    def parse(self, text: str) -> ParsedBankStatement:
        parsed, errors = parse_mt940(text)
        parsed.skipped = [f"line {e['row']}: {e['message']}" for e in errors]
        return parsed
