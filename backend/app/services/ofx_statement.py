"""OFX and QFX statements as a reader of the import dialog (#1796).

Where no bank link reaches, a statement file is the way in (the owner's decision of 29 September
2026), and OFX is what banks there export; QFX is OFX with Quicken's `INTU.` tags beside the
standard ones. Both versions read to one tree: OFX 2.x is XML under an `<?OFX …?>` instruction and
goes through defusedxml; OFX 1.x is SGML under a header of `KEY:VALUE` lines, whose leaf tags are
never closed, and goes through the tokenizer below. It is strict: aggregates nest and close, and
anything that is neither a tag nor a value refuses the file.

Bank statements (`STMTRS`) and credit-card statements (`CCSTMTRS`) are read; `FITID`, the bank's
own id for an entry, is its re-import key. ONE FILE, ONE ACCOUNT, as every other reader: a file
whose statements name two accounts is refused, and statements of one account join.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring as _safe_fromstring

from app.core.money import decimal_from_text
from app.services.bank_importers import (
    TWO_ACCOUNTS_REFUSAL,
    BankStatementTransaction,
    ParsedBankStatement,
    ParseEvidence,
    StatementBalance,
    within_float_range,
)
from app.services.source_line import ofx_entry_source

OFX_BANK_KEY = "ofx"
OFX_CARD_KEY = "ofx_card"
OFX_BANK_NAME = "OFX statement"

_AGAIN = " Export the statement again and import that file."
_BAD_HEADER = (
    "The OFX file's header could not be read: it must name OFXHEADER 100 and DATA OFXSGML, or, in "
    'OFX 2, OFXHEADER="200", in KEY:VALUE form.' + _AGAIN
)
_NOT_XML = "The OFX file is not valid XML: it is cut short or damaged." + _AGAIN
_BAD_TAG = "The OFX file holds text that is neither a tag nor a value." + _AGAIN
_BAD_CLOSE = "The OFX file closes a block it never opened." + _AGAIN
_CUT_SHORT = "The OFX file ends before its statement does: it is cut short." + _AGAIN
_AFTER_END = "The OFX file goes on after its end." + _AGAIN
_NO_STATEMENT = (
    "The OFX file holds no bank or credit-card statement. An investment statement is not read."
)
_NO_TRANSACTIONS = "The OFX file's statement holds no list of transactions, so there is nothing to import."
_BAD_CURDEF = "The OFX statement names its currency in a form that is not a three-letter code." + _AGAIN

# THE SENTENCES OF A SKIPPED ENTRY NAME THE FIELD, NEVER ITS VALUE (#1775), as CAMT.053's do.
_NO_AMOUNT = "No amount found in entry."
_NOT_A_NUMBER = (
    "The amount is not a number written with a decimal point or comma. The entry was skipped "
    "rather than imported without an amount."
)
_TWO_WAYS = (
    "The amount can be read two ways (OFX writes no thousands separator, and a comma before "
    "exactly three digits is one in some exports). The entry was skipped rather than imported on "
    "a guess."
)
_NOT_FINITE = (
    "The amount is not a finite number. The entry was skipped rather than imported without an amount."
)
_NO_DATE = "No booking date found in entry."
_BAD_DATE = (
    "The booking date is not a date written the OFX way (year, month, day). The entry was skipped "
    "rather than imported on a guessed day."
)
_BAD_CURRENCY = (
    "The entry names its currency in a form that is not a three-letter code. The entry was "
    "skipped rather than imported in a guessed currency."
)
_CORRECTION = (
    "The bank marks this entry as a correction of an earlier one, which the import does not apply. "
    "The entry was skipped rather than imported as a payment of its own."
)

_TAG = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9._]*)>")
_HEADER_FIELD = re.compile(r"([A-Za-z]+):(\S*)")
_OFX_INSTRUCTION = re.compile(r"<\?OFX\b([^?]*)\?>")
_INSTRUCTION_FIELD = re.compile(r'([A-Za-z]+)\s*=\s*"([^"]*)"')
# `YYYYMMDD[HHMM[SS[.XXX]]][[offset[:zone]]]`, OFX 3.2.8.2. The day is the bank's own; the zone
# is read past, never applied: a payment posted late in New York stays on the day New York saw.
_DATETIME = re.compile(
    r"(\d{4})(\d{2})(\d{2})(?:(\d{2})(\d{2})(?:(\d{2})(?:\.\d{1,3})?)?)?"
    r"(?:\s*\[[+-]?\d{1,2}(?:\.\d{1,2})?(?::[A-Za-z]{1,8})?\])?"
)
_AMOUNT = re.compile(r"([+-]?)(\d*)(?:([.,])(\d*))?")
_CURRENCY = re.compile(r"[A-Z]{3}")
_IBAN = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}")

# A leaf that stands with nothing after it and no closing tag is an empty value, not an aggregate:
# the leaves of an entry, a statement and a status. Any other tag without a value opens a block.
_LEAVES = frozenset(
    {
        "TRNTYPE", "DTPOSTED", "DTUSER", "DTAVAIL", "TRNAMT", "FITID", "CORRECTFITID",
        "CORRECTACTION", "SRVRTID", "CHECKNUM", "REFNUM", "SIC", "PAYEEID", "NAME", "EXTDNAME",
        "MEMO", "CURRATE", "CURSYM", "CURDEF", "BANKID", "BRANCHID", "ACCTID", "ACCTTYPE",
        "ACCTKEY", "BALAMT", "DTASOF", "DTSTART", "DTEND", "CODE", "SEVERITY", "MESSAGE",
        "DTSERVER", "LANGUAGE", "ORG", "FID", "TRNUID", "INTU.BID", "INTU.USERID",
    }
)


def is_ofx(text: str) -> bool:
    """True for an OFX 1.x header, an OFX 2.x instruction, or a file that opens on `<OFX>`."""
    head = text.lstrip("\ufeff \t\r\n")[:1024]
    if head[:10].upper() == "OFXHEADER:":
        return True
    if head.startswith("<?"):
        return _OFX_INSTRUCTION.search(head) is not None
    return head[:5].upper() == "<OFX>"


def _sgml_root(body: str) -> ET.Element:
    """The OFX 1.x body as a tree. A tag with a value is a leaf, its closing tag optional; a tag
    without one opens an aggregate, which must close, innermost first."""
    tokens: list[tuple[bool, str, str]] = []
    pos = body.find("<")
    if pos < 0 or body[:pos].strip():
        raise ValueError(_BAD_TAG)
    while pos < len(body):
        tag = _TAG.match(body, pos)
        if tag is None:
            raise ValueError(_CUT_SHORT if body.find(">", pos) < 0 else _BAD_TAG)
        end = body.find("<", tag.end())
        end = len(body) if end < 0 else end
        tokens.append((tag.group(1) == "/", tag.group(2).upper(), body[tag.end() : end]))
        pos = end

    root: ET.Element | None = None
    stack: list[ET.Element] = []
    last_leaf: str | None = None
    for index, (closing, name, text) in enumerate(tokens):
        value = text.strip()
        if closing:
            if value:
                raise ValueError(_BAD_TAG)
            if stack and stack[-1].tag == name:
                stack.pop()
            elif name != last_leaf:
                raise ValueError(_BAD_CLOSE)
            last_leaf = None
            continue
        if root is not None and not stack:
            raise ValueError(_AFTER_END)
        closes_itself = index + 1 < len(tokens) and tokens[index + 1][:2] == (True, name)
        if value or name in _LEAVES or closes_itself:
            if not stack:
                raise ValueError(_BAD_TAG)
            ET.SubElement(stack[-1], name).text = html.unescape(value)
            last_leaf = name
            continue
        element = ET.SubElement(stack[-1], name) if stack else ET.Element(name)
        root = root if root is not None else element
        stack.append(element)
        last_leaf = None
    if stack or root is None:
        raise ValueError(_CUT_SHORT)
    return root


def _xml_root(text: str) -> ET.Element:
    """The OFX 2.x document as a tree, through defusedxml: a DTD that declares an entity is refused."""
    instruction = _OFX_INSTRUCTION.search(text[: text.find("<OFX")] if "<OFX" in text else text)
    fields = dict(_INSTRUCTION_FIELD.findall(instruction.group(1))) if instruction else {}
    if fields.get("OFXHEADER") != "200":
        raise ValueError(_BAD_HEADER)
    try:
        root = _safe_fromstring(text)
    except (ET.ParseError, DefusedXmlException, LookupError, ValueError):
        # The parser's words quote the file's position and sometimes its text; the sentence names neither.
        raise ValueError(_NOT_XML) from None
    for element in root.iter():
        element.tag = re.sub(r"^\{[^}]*\}", "", element.tag).upper()
    return root


def _root(text: str) -> ET.Element:
    body = text.lstrip("\ufeff \t\r\n")
    if body.startswith("<?"):
        return _xml_root(body)
    if body[:10].upper() == "OFXHEADER:":
        start = body.find("<")
        header = body if start < 0 else body[:start]
        fields: dict[str, str] = {}
        for word in header.split():
            field = _HEADER_FIELD.fullmatch(word)
            if field is None:
                raise ValueError(_BAD_HEADER)
            fields[field.group(1).upper()] = field.group(2).upper()
        if fields.get("OFXHEADER") != "100" or fields.get("DATA") != "OFXSGML":
            raise ValueError(_BAD_HEADER)
        body = "" if start < 0 else body[start:]
    return _sgml_root(body)


def _leaf(element: ET.Element, path: str) -> str:
    return (element.findtext(path) or "").strip()


def _amount(raw: str) -> Decimal:
    """`_amount_exact`, bounded: 400 digits hold no float, so the entry is refused here (#1852)."""
    exact = _amount_exact(raw)
    try:
        return within_float_range(exact)
    except ValueError:
        raise ValueError(_NOT_FINITE) from None


def _amount_exact(raw: str) -> Decimal:
    """A signed amount as OFX 3.2.9 writes it, read into a `Decimal`, exactly (#1848): a point or a
    comma before the fraction, no thousands separator. A comma before exactly three digits reads
    two ways and is refused (#1348's rule)."""
    if not raw:
        raise ValueError(_NO_AMOUNT)
    if raw.count(".") + raw.count(",") > 1:
        raise ValueError(_TWO_WAYS)
    parts = _AMOUNT.fullmatch(raw)
    if parts is None or not (parts.group(2) or parts.group(4)):
        raise ValueError(_NOT_A_NUMBER)
    sign, whole, separator, fraction = parts.groups()
    if separator == "," and len(fraction) == 3:
        raise ValueError(_TWO_WAYS)
    try:
        return decimal_from_text(f"{sign}{whole or '0'}.{fraction or '0'}")
    except ValueError:
        # `\d` matches the digits of another script too, which `float()` read and a statement
        # never writes.
        raise ValueError(_NOT_A_NUMBER) from None


def _day(raw: str) -> date:
    stamp = _DATETIME.fullmatch(raw)
    if stamp is None:
        raise ValueError(_BAD_DATE)
    year, month, day, hour, minute, second = stamp.groups()
    if hour is not None and (int(hour) > 23 or int(minute) > 59 or int(second or 0) > 60):
        raise ValueError(_BAD_DATE)
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        raise ValueError(_BAD_DATE) from None


def _entry(entry: ET.Element, line_number: int, curdef: str) -> BankStatementTransaction:
    if entry.find("CORRECTACTION") is not None:
        raise ValueError(_CORRECTION)
    posted = _leaf(entry, "DTPOSTED")
    if not posted:
        raise ValueError(_NO_DATE)
    booking_date = _day(posted)
    amount = _amount(_leaf(entry, "TRNAMT"))
    # <CURRENCY> says the amount is in its currency; <ORIGCURRENCY> that it was converted into the
    # statement's, which it then is in.
    currency = curdef
    if entry.find("CURRENCY") is not None:
        currency = _leaf(entry, "CURRENCY/CURSYM").upper()
        if not _CURRENCY.fullmatch(currency):
            raise ValueError(_BAD_CURRENCY)
    try:
        transaction_date: date | None = _day(_leaf(entry, "DTUSER"))
    except ValueError:
        transaction_date = None
    name = _leaf(entry, "NAME") or _leaf(entry, "PAYEE/NAME")
    description = _leaf(entry, "MEMO") or name
    other = "".join((_leaf(entry, "BANKACCTTO/ACCTID") or _leaf(entry, "CCACCTTO/ACCTID")).split()).upper()
    fields = [f"{leaf.tag}={(leaf.text or '').strip()}" for leaf in entry.iter() if len(leaf) == 0]
    return BankStatementTransaction(
        line_number=line_number,
        booking_date=booking_date,
        description_raw=description,
        merchant_clean=name or description[:80],
        amount=amount,
        currency=currency,
        counterparty_iban=other if _IBAN.fullmatch(other) else None,
        counterparty_name=name or None,
        raw_line=ofx_entry_source(_leaf(entry, "FITID"), fields),
        evidence=ParseEvidence(parse_strategy="ofx"),
        transaction_date=transaction_date,
    )


def _ledger_balance(statement: ET.Element) -> StatementBalance | None:
    """`LEDGERBAL`, the balance the statement closes on; `AVAILBAL`, what may be spent, is not it."""
    try:
        return StatementBalance(
            _amount(_leaf(statement, "LEDGERBAL/BALAMT")), _day(_leaf(statement, "LEDGERBAL/DTASOF"))
        )
    except ValueError:
        return None


def parse_ofx(text: str) -> ParsedBankStatement:
    """The statements of an OFX or QFX file as one account's rows; each entry it cannot read is a
    sentence in `skipped`. Raises ValueError, with a sentence, for a file it cannot read at all."""
    root = _root(text)
    if root.tag != "OFX":
        raise ValueError(_BAD_TAG)
    statements = [
        (kind, statement)
        for kind, path in (
            ("bank", "BANKMSGSRSV1/STMTTRNRS/STMTRS"),
            ("card", "CREDITCARDMSGSRSV1/CCSTMTTRNRS/CCSTMTRS"),
        )
        for statement in root.findall(path)
    ]
    if not statements:
        raise ValueError(_NO_STATEMENT)
    if all(statement.find("BANKTRANLIST") is None for _kind, statement in statements):
        raise ValueError(_NO_TRANSACTIONS)
    accounts = {
        "".join(number.split()).upper()
        for _kind, statement in statements
        if (number := _leaf(statement, "BANKACCTFROM/ACCTID") or _leaf(statement, "CCACCTFROM/ACCTID"))
    }
    if len(accounts) > 1:
        raise ValueError(TWO_ACCOUNTS_REFUSAL)
    account = next(iter(accounts), None)

    rows: list[BankStatementTransaction] = []
    skipped: list[str] = []
    closing: StatementBalance | None = None
    line_number = 0
    for _kind, statement in statements:
        # A file that names no currency is in the account's (#1724): the preflight fills it in.
        curdef = _leaf(statement, "CURDEF").upper()
        if curdef and not _CURRENCY.fullmatch(curdef):
            raise ValueError(_BAD_CURDEF)
        for entry in statement.findall("BANKTRANLIST/STMTTRN"):
            line_number += 1
            try:
                rows.append(_entry(entry, line_number, curdef))
            except ValueError as exc:
                skipped.append(f"entry {line_number}: {exc}")
        balance = _ledger_balance(statement)
        if balance is not None and (closing is None or balance.as_of >= closing.as_of):
            closing = balance

    is_iban = account is not None and _IBAN.fullmatch(account) is not None
    return ParsedBankStatement(
        bank_key=OFX_CARD_KEY if all(kind == "card" for kind, _s in statements) else OFX_BANK_KEY,
        bank_name=OFX_BANK_NAME,
        account_iban=account if is_iban else None,
        transactions=rows,
        skipped=skipped,
        # A number that is not an IBAN links the account that keeps it where an IBAN goes (#1552).
        account_number=None if is_iban else account,
        closing_balance=closing,
    )


class OfxParser:
    """OFX 1.x, OFX 2.x and QFX through the dialog (#1796)."""

    bank_key = OFX_BANK_KEY
    bank_name = OFX_BANK_NAME

    @classmethod
    def matches(cls, text: str) -> bool:
        return is_ofx(text)

    def parse(self, text: str) -> ParsedBankStatement:
        return parse_ofx(text)
