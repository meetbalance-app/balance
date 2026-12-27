"""What the transaction search box finds (#1389): one reading of what was typed, for every caller.

The list, the summary and the CSV export search through `_search_params` and `_apply_filters` in
`endpoints/transactions.py` — one decision for all three (#1161). This module is that decision:
`search_params` reads a search once per request, `search_condition` is the filter the three share,
`best_match_order` is the order the list offers beside the date and `amount_first_order` the
command palette's (#1557).

EVERY WORD MUST BE FOUND SOMEWHERE IN THE ROW, not necessarily all in one place, and a word is
found in anything the list shows or the row carries: the description and the bank's original
one, the counterparty's name, its IBAN, the reader's own label for it (#1234), the shop name the
list shows for it, the notes, the tags, the category's name, the account's name and the account's
own IBAN (#1557).

A PIECE OF A WORD IS ENOUGH, WHATEVER THE INDEX KNOWS OR THE CAPITALS (#2115): the FTS5 index is one
more place a word can be found (the place that finds "cafe" in "Café"), never the only one.

A FIGURE IS AN AMOUNT. A word that reads as one also finds every row of that amount, in or out,
exactly: the `amount_minor` twin at its currency's decimals (#1849). The transaction id, a long
run of digits, is not searched.

AND THE START OF ONE, AS THE LIST PRINTS IT (#1557): "45" also finds 45,xx, 450–459,xx and
4.500–4.599,xx, and "45,6" finds 45,60–45,69. A number of fewer than four digits is not looked
for in an IBAN, where it stands by chance.

A DATE IS A DATE (#1557). "25-09-2026", "2026-09-25", "25 sep 2026" and "september 2026" name a
day or a month, beside other words too: "albert september".
"""
from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import MAX_EMAX, MAX_PREC, MIN_EMIN, Context, Decimal
from functools import lru_cache
from typing import Any

from sqlalchemy import (
    ColumnElement,
    and_,
    case,
    column,
    distinct,
    false,
    func,
    literal,
    literal_column,
    or_,
    select,
    table,
    text,
    true,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import ISO_4217, decimal_from_text, minor_exponent
from app.core.sql_functions import json_text_elements, unicode_fold
from app.data.shipped_categories import SHIPPED_ENGLISH_NAMES
from app.models.account import Account
from app.models.category import Category
from app.models.merchant import Merchant, MerchantAlias
from app.models.transaction import Transaction
from app.services.merchant_lookup import normalize_name, phrase_windows

#: What `parseMoney` treats as noise around a figure: anything but a digit, a minus or a separator.
_AMOUNT_NOISE = re.compile(r"[^0-9,.\-]")

#: What FTS5 would read as query syntax. Inside the quoted phrase a word becomes, the rest is text.
_FTS5_SPECIAL = re.compile(r'["\'^*\[\]{}()|&~!]')

_FTS = table("transactions_fts", column("id"))

#: A word shorter than this names no shop: a merchant alias is three characters at least.
_SHOP_WORD_MIN = 3

#: The most counterparty names the shop-name search hands one query, over all its words. A word
#: that would need more is left to the other columns — a word that common is found there anyway —
#: and the query stays far below SQLite's limit on bound values.
_SHOP_NAME_LIMIT = 2000

#: How many of the ledger's name phrases one alias lookup binds: below SQLite's limit on values.
_PHRASE_BATCH = 900

#: A number shorter than this is not looked for in an IBAN, where it stands by chance. The last
#: four digits of one still find it.
_IBAN_NUMBER_MIN = 4

#: What reads as a piece of the reader's own IBAN: its start (country and check digits, "nl22"),
#: or eight characters or more of it. Four digits alone are an amount far more often, and in the
#: reader's own IBAN they would find every row on the account (#1557).
_OWN_IBAN_PIECE = re.compile(r"[a-z]{2}[0-9]{2}[a-z0-9]*|[a-z0-9]{8,}")

#: A figure still being typed: whole units, grouped or not, then perhaps a separator and a decimal.
_AMOUNT_START = re.compile(r"-?([0-9]+(?:[,.][0-9]{3})*)(?:([,.])([0-9]?))?")

#: A figure typed in groups of three with spaces, the way twelve of the languages print one:
#: "1 234", "12 345,6". Each group alone is too short to reach the amount (#1557).
_SPACE_GROUPED = re.compile(r"-?[0-9]{1,3}(?: [0-9]{3})+(?:[,.][0-9]?)?")

#: How many whole-unit digits the start of an amount reaches to: amounts below a trillion.
_AMOUNT_START_DIGITS = 12

#: A figure this large is no amount a row holds (a twin has at most fifteen digits), and its minor
#: units would not fit the integer SQLite compares them as.
_AMOUNT_REACH = Decimal(10) ** 15

#: The decimals a twin was written at per code, as its trigger reads the code: two for every code
#: not named here (`money_minor_triggers.scale_sql`).
_EXPONENTS = {code: minor_exponent(code) for code in sorted(ISO_4217) if minor_exponent(code) != 2}

#: A date in figures, the day first or the year first: "25-09-2026", "25/9/2026", "2026-09-25".
_DATE_DAY_FIRST = re.compile(r"([0-9]{1,2})[-/.]([0-9]{1,2})[-/.]([0-9]{4})")
_DATE_YEAR_FIRST = re.compile(r"([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})")

#: The months in the three languages this app writes by hand: English, Dutch and German. A name in
#: full is a month on its own as well, in any year.
_MONTH_NAMES = (
    "january januari januar",
    "february februari februar",
    "march maart märz",
    "april",
    "may mei mai",
    "june juni",
    "july juli",
    "august augustus",
    "september",
    "october oktober",
    "november",
    "december dezember",
)

#: The short names the list prints ("25 sep", "25. Sept."). A month only beside a day or a year:
#: on its own "jan" or "mar" is the start of a word far more often than it is a month.
_MONTH_SHORT_NAMES = (
    "jan",
    "feb",
    "mar mrt mär",
    "apr",
    "",
    "jun",
    "jul",
    "aug",
    "sep sept",
    "oct okt",
    "nov",
    "dec dez",
)

#: May's names in full are three letters: a search of that word alone is on its way to "meijer" or
#: "mail" far more often than it asks for May, so it is read as a word (#1557). Beside a name or a
#: day it is the month: "albert mei".
_MAY_ALONE_IS_A_WORD = frozenset({"may", "mei", "mai"})

_MONTHS_IN_FULL = {name: n for n, names in enumerate(_MONTH_NAMES, 1) for name in names.split()}
_MONTHS = {
    **_MONTHS_IN_FULL,
    **{name: n for n, names in enumerate(_MONTH_SHORT_NAMES, 1) for name in names.split()},
}


def parse_amount(raw: str) -> tuple[Decimal, ...]:
    """The amounts a typed figure can mean — none when it is not a figure.

    `parseMoney` (#1331, `frontend/src/lib/money-input.ts`) read on the server: any letter makes it
    no figure, currency signs and spaces are noise, the minus this app prints (U+2212) is a minus,
    and the separator is read from the number — of two different ones the last divides, a repeated
    one groups. One shape the digits cannot settle, a single separator with exactly three digits
    after it: `parseMoney` asks the reader's language, which the server does not know, so a search
    takes both readings and "1.250" finds 1,250 and 1.25.
    """
    if any(ch.isalpha() for ch in raw):
        return ()
    cleaned = _AMOUNT_NOISE.sub("", raw.replace("\N{MINUS SIGN}", "-"))
    if not any(ch.isdigit() for ch in cleaned):
        return ()
    commas, points = cleaned.count(","), cleaned.count(".")
    decimals: tuple[str | None, ...]
    if commas and points:
        decimals = ("," if cleaned.rfind(",") > cleaned.rfind(".") else ".",)
    elif commas > 1 or points > 1:
        decimals = (None,)
    elif commas or points:
        separator = "," if commas else "."
        after = len(cleaned) - cleaned.rfind(separator) - 1
        decimals = (None, separator) if after == 3 else (separator,)
    else:
        decimals = (None,)
    readings: list[Decimal] = []
    for decimal in decimals:
        if decimal is None:
            normalised = cleaned.replace(",", "").replace(".", "")
        else:
            normalised = cleaned.replace("." if decimal == "," else ",", "").replace(decimal, ".")
        try:
            value = decimal_from_text(normalised)
        except ValueError:
            continue
        if abs(value) < _AMOUNT_REACH:
            readings.append(value)
    return tuple(readings)


def amount_starts(raw: str) -> tuple[tuple[Decimal, Decimal], ...]:
    """The amounts a figure is the start of, as the list prints them: ranges, the low end included.

    The reader types "4", then "45", and looks for 45,67 before the cents are in (#1557). "45"
    starts 45,xx, 450–459,xx, 4.500–4.599,xx and on; "1.234" starts 1.234,xx and 1.234.xxx,xx;
    "45," starts 45,00–45,99 and "45,6" 45,60–45,69, since a separator after the whole units ends
    them. In or out alike, read the way `parse_amount` reads a figure: of two different
    separators the last divides. A figure with both decimals, "45,67", starts nothing further: it
    is that amount, and `parse_amount` finds it.
    """
    if any(ch.isalpha() for ch in raw):
        return ()
    cleaned = _AMOUNT_NOISE.sub("", raw.replace("\N{MINUS SIGN}", "-"))
    if "," in cleaned and "." in cleaned:
        grouping = "." if cleaned.rfind(",") > cleaned.rfind(".") else ","
        cleaned = cleaned.replace(grouping, "")
    match = _AMOUNT_START.fullmatch(cleaned)
    if match is None:
        return ()
    whole, separator, decimal = match.groups()
    digits = whole.replace(",", "").replace(".", "")
    if separator is not None:
        if digits != whole:
            # "1.234.5": a group still being typed, in the separator the groups already use.
            return ()
        tenths = int(digits) * 10 + int(decimal or 0)
        return ((Decimal(tenths).scaleb(-1), Decimal(tenths + (1 if decimal else 10)).scaleb(-1)),)
    if digits.startswith("0"):
        # No amount the list prints goes on after a leading nought.
        return ((Decimal(0), Decimal(1)),) if digits == "0" else ()
    # Typed in groups, the whole units go on only by whole groups.
    step = 3 if digits != whole else 1
    return tuple(
        (Decimal(int(digits)).scaleb(more), Decimal(int(digits) + 1).scaleb(more))
        for more in range(0, _AMOUNT_START_DIGITS - len(digits) + 1, step)
    )


def read_date(words: Sequence[str]) -> tuple[str, str] | None:
    """The day or the month these words name, as a `strftime` pattern and what it prints.

    "25-09-2026", "25-9-2026", "2026-09-25" and "25 september 2026" are a day, "25 sep" that day
    in any year; "sep 2026" and "september 2026" are a month, and "september" alone that month in
    any year (#1557). The words may come in either order, "sep 25, 2026", and a point or a comma
    at a word's end is punctuation, "25. Sept.". None when they name no day the calendar has.
    """
    parts = [word.lower().strip(".,") for word in words]
    day: int | None = None
    month: int | None = None
    year: int | None = None
    if len(parts) == 1:
        if match := _DATE_DAY_FIRST.fullmatch(parts[0]):
            day, month, year = (int(group) for group in match.groups())
        elif match := _DATE_YEAR_FIRST.fullmatch(parts[0]):
            year, month, day = (int(group) for group in match.groups())
        else:
            month = _MONTHS_IN_FULL.get(parts[0])
    else:
        for part in parts:
            if month is None and part in _MONTHS:
                month = _MONTHS[part]
            elif day is None and re.fullmatch(r"[0-9]{1,2}", part):
                day = int(part)
            elif year is None and re.fullmatch(r"[0-9]{4}", part):
                year = int(part)
            else:
                return None
    if month is None:
        return None
    try:
        # A leap year stands in for a day without one, so 29 February is a day.
        date(2000 if year is None else year, month, 1 if day is None else day)
    except ValueError:
        return None
    if day is None:
        return ("%m", f"{month:02d}") if year is None else ("%Y-%m", f"{year:04d}-{month:02d}")
    if year is None:
        return ("%m-%d", f"{month:02d}-{day:02d}")
    return ("%Y-%m-%d", f"{year:04d}-{month:02d}-{day:02d}")


def search_words(search: str) -> list[str]:
    """The words of a search: what whitespace separates, less a word that is only punctuation.

    "€ 12,50" is the one word "12,50": the euro sign on its own would have to be found in the row
    as well, and no row holds it. A search of nothing but punctuation keeps it, and searches for it.
    """
    tokens = search.split()
    return [token for token in tokens if any(ch.isalnum() for ch in token)] or tokens


def _contains(word: str) -> str:
    """`%word%` for a LIKE, with the wildcards the reader typed escaped."""
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


async def _indexed_terms(db: AsyncSession, words: list[str]) -> dict[str, str]:
    """The words the FTS5 index answers, each with the prefix MATCH that answers it.

    Probed one by one, the way `_search_params` probed the whole search (#1161), so a term the
    index cannot read, or a database without the index (a test database, a build without FTS5),
    never reaches the list's own query. A word the index does not answer adds nothing here and is
    still found by every other column.
    """
    terms: dict[str, str] = {}
    for word in dict.fromkeys(words):
        token = _FTS5_SPECIAL.sub("", word)
        if not any(ch.isalnum() for ch in token):
            continue
        expression = f'"{token}"*'
        try:
            hit = (
                await db.execute(
                    text("SELECT 1 FROM transactions_fts WHERE transactions_fts MATCH :q LIMIT 1"),
                    {"q": expression},
                )
            ).first()
        except Exception:  # noqa: BLE001, S112 — the FTS5 table is not there (a test DB, a build without it)
            continue
        if hit is not None:
            terms[word] = expression
    return terms


@lru_cache(maxsize=16384)
def _phrases(name: str) -> frozenset[str]:
    """The phrases a counterparty name offers the merchant aliases — what the list matches on."""
    normalized = normalize_name(name)
    return frozenset(phrase_windows(normalized)) if normalized else frozenset()


async def _shop_names(db: AsyncSession, words: list[str]) -> dict[str, list[str]]:
    """Per word, the counterparty names in the ledger whose shop the list names with that word.

    The list shows a shop's own name — "Albert Heijn" over "AH TO GO 5864 AMSTERDAM" — when the
    bank's name carries one of the shop's aliases, and that name was not searchable: it is worked
    out when a page is drawn and not stored on the row. So the shops whose name holds the word are
    looked up here, and the names in the ledger that carry one of their aliases reach the query as
    a plain `counterparty_name IN (...)`. Any alias of such a shop counts, where the list shows the
    shop of the longest alias a name carries — looser only for a name that carries two shops.

    FROM THE LEDGER'S NAMES OUT, NOT FROM THE SHOPS IN (#1557): only the aliases the ledger's own
    names carry can count, an index lookup on `search_string` as the list resolves them.
    """
    wanted = [
        word
        for word in dict.fromkeys(words)
        if len(word) >= _SHOP_WORD_MIN and not parse_amount(word)
    ]
    if not wanted:
        return {}
    names = (
        (
            await db.execute(
                select(distinct(Transaction.counterparty_name)).where(
                    Transaction.counterparty_name.is_not(None)
                )
            )
        )
        .scalars()
        .all()
    )
    carried_by: dict[str, list[str]] = {}
    for name in names:
        if name:
            for phrase in _phrases(name):
                carried_by.setdefault(phrase, []).append(name)
    phrases = list(carried_by)
    carried: list[tuple[str, str]] = []
    for at in range(0, len(phrases), _PHRASE_BATCH):
        carried.extend(
            (string, unicode_fold(clean_name))
            for string, clean_name in (
                await db.execute(
                    select(MerchantAlias.search_string, Merchant.clean_name)
                    .join(Merchant, Merchant.id == MerchantAlias.merchant_id)
                    .where(
                        MerchantAlias.alias_type == "name",
                        MerchantAlias.search_string.in_(phrases[at : at + _PHRASE_BATCH]),
                    )
                )
            ).all()
            if clean_name
        )
    shops: dict[str, list[str]] = {}
    room = _SHOP_NAME_LIMIT
    for word in wanted:
        folded = unicode_fold(word)
        strings = {string for string, clean_name in carried if folded in clean_name}
        found = list(dict.fromkeys(name for string in strings for name in carried_by[string]))
        if found and len(found) <= room:
            shops[word] = found
            room -= len(found)
    return shops


async def search_params(db: AsyncSession, search: str | None) -> dict[str, Any]:
    """What `_apply_filters` needs to search, read once per request for every caller.

    The two lookups a word needs before the query can be written — does the index answer it, and
    which counterparty names are a shop called by it — are made here once, not per query: the
    summary applies the same filter four times. A search of nothing but whitespace is no search.
    """
    words = search_words(search or "")
    if not words:
        return {"search": None}
    return {
        "search": search,
        "fts_terms": await _indexed_terms(db, words),
        "shop_names": await _shop_names(db, words),
    }


def _exponent() -> ColumnElement[int]:
    """The decimals of a row's currency, as its twin's trigger read the code."""
    return case(_EXPONENTS, value=func.upper(Transaction.currency), else_=2)


def _amount_is(amounts: tuple[Decimal, ...]) -> ColumnElement[bool]:
    """A row of one of these amounts, in or out, exactly: its twin is the amount in minor units
    of its own currency. A reading with more decimals than a currency has is no amount of it."""
    size, exponent = func.abs(Transaction.amount_minor), _exponent()
    found: list[ColumnElement[bool]] = []
    for amount in amounts:
        for places in sorted({2, *_EXPONENTS.values()}):
            minor = abs(amount).scaleb(places)
            if minor == minor.to_integral_value():
                found.append(and_(exponent == places, size == int(minor)))
    return or_(false(), *found)


def _amount_starts(starts: tuple[tuple[Decimal, Decimal], ...]) -> ColumnElement[bool]:
    """A row whose amount, in or out, the list prints inside one of these ranges: on the twin, the
    low end in and the high end out, at each currency's decimals."""
    size, exponent = func.abs(Transaction.amount_minor), _exponent()
    return or_(
        *(
            and_(
                exponent == places,
                size >= math.ceil(low.scaleb(places)),
                size < math.ceil(high.scaleb(places)),
            )
            for low, high in starts
            for places in sorted({2, *_EXPONENTS.values()})
        )
    )


#: Past this many minor units no twin lies (a twin has at most sixteen digits), and a bound beyond
#: it would not fit the integer SQLite compares it as.
_TWIN_BOUND = 10**18
_EXACT = Context(prec=MAX_PREC, Emax=MAX_EMAX, Emin=MIN_EMIN)


def _in_minor_units(bound: Decimal, places: int, *, up: bool) -> int:
    """`bound` in minor units at `places`, rounded inward; checked against the twin bound first."""
    reach = Decimal(_TWIN_BOUND).scaleb(-places)
    if abs(bound) >= reach:
        return _TWIN_BOUND if bound > 0 else -_TWIN_BOUND
    scaled = bound.scaleb(places, context=_EXACT)
    return math.ceil(scaled) if up else math.floor(scaled)


def amount_within(least: Decimal | None, most: Decimal | None) -> ColumnElement[bool]:
    """Rows whose signed amount is at least `least` and at most `most`, exactly: the list's amount
    filter, on the twin at each currency's decimals (#1849)."""
    exponent = _exponent()
    each: list[ColumnElement[bool]] = []
    for places in sorted({2, *_EXPONENTS.values()}):
        bounds = [exponent == places]
        if least is not None:
            bounds.append(Transaction.amount_minor >= _in_minor_units(least, places, up=True))
        if most is not None:
            bounds.append(Transaction.amount_minor <= _in_minor_units(most, places, up=False))
        each.append(and_(*bounds))
    return or_(*each)


def size_at_least(least: Decimal) -> ColumnElement[bool]:
    """Rows whose SIZE, the amount without its sign, is at least `least`, exactly: the list's
    "High value" quick filter (#2825, TXN-4), money in and money out alike, on the twin at each
    currency's decimals like `amount_within`. The signed minimum found income only."""
    exponent = _exponent()
    return or_(
        *(
            and_(
                exponent == places,
                func.abs(Transaction.amount_minor) >= _in_minor_units(least, places, up=True),
            )
            for places in sorted({2, *_EXPONENTS.values()})
        )
    )


def _in_an_iban(word: str) -> ColumnElement[bool]:
    """The counterparty's IBAN holds this, or the reader's own account's — never a short number.

    The account's only for a piece of an IBAN (`_OWN_IBAN_PIECE`) with a digit in it: a word of
    letters, "ing" or "abna", names a bank or a shop in the text, and an amount's four digits
    stand in the reader's own IBAN by chance; through it either would find every row on that
    account. The account's is a subquery like its name in `_finds`, `correlate(None)` for the same
    reason.
    """
    if word.isascii() and word.isdigit() and len(word) < _IBAN_NUMBER_MIN:
        return false()
    like = _contains(word)
    theirs = Transaction.counterparty_iban.ilike(like, escape="\\")
    if not _OWN_IBAN_PIECE.fullmatch(word.lower()) or not any(ch.isdigit() for ch in word):
        return theirs
    return or_(
        theirs,
        Transaction.account_id.in_(
            select(Account.id).where(Account.iban.ilike(like, escape="\\")).correlate(None)
        ),
    )


def _holds(text_column: Any, word: str) -> ColumnElement[bool]:
    """The text holds the word in any case: SQLite's own `lower()` folds A to Z only (#2115)."""
    return func.unicode_lower(text_column).like(_contains(unicode_fold(word)), escape="\\")


def _names_it(word: str, shops: Mapping[str, list[str]]) -> ColumnElement[bool]:
    """The counterparty is called this: by the bank, by the reader's own label, or as a shop."""
    called: list[ColumnElement[bool]] = [
        _holds(Transaction.counterparty_name, word),
        _holds(Transaction.counterparty_label, word),
    ]
    if shops.get(word):
        called.append(Transaction.counterparty_name.in_(shops[word]))
    return or_(*called)


def _shown_in_english(word: str) -> list[str]:
    """The shipped categories whose English name holds the word, folded as `_holds` folds."""
    folded = unicode_fold(word)
    return [cid for cid, name in SHIPPED_ENGLISH_NAMES.items() if folded in unicode_fold(name)]


def _finds(word: str, params: Mapping[str, Any]) -> ColumnElement[bool]:
    """Where one word of a search may stand — any one of these is enough."""
    # Each tag as the reader typed it: the column's JSON text spells a letter past ASCII as \u00e9.
    tag = json_text_elements(Transaction.tags).table_valued("value")
    found: list[ColumnElement[bool]] = [
        _names_it(word, params.get("shop_names") or {}),
        _holds(Transaction.description, word),
        _holds(Transaction.original_description, word),
        _in_an_iban(word),
        _holds(Transaction.notes, word),
        select(tag.c.value).where(_holds(tag.c.value, word)).exists(),
        # The stored names, `correlate(None)` for a caller that joins the account (`account_iban`),
        # and a shipped category's English name, which the list shows for it on an English screen
        # by its id (`categoryNames.<id>`) while the stored one is Dutch (#2825, TXN-1).
        Transaction.category_id.in_(
            select(Category.id).where(_holds(Category.name, word)).correlate(None)
        ),
        Transaction.category_id.in_(_shown_in_english(word)),
        Transaction.account_id.in_(
            select(Account.id).where(_holds(Account.name, word)).correlate(None)
        ),
    ]
    indexed = (params.get("fts_terms") or {}).get(word)
    if indexed:
        found.append(
            Transaction.id.in_(
                select(_FTS.c.id).where(literal_column("transactions_fts").match(indexed))
            )
        )
    amounts = parse_amount(word)
    if amounts:
        found.append(_amount_is(amounts))
    starts = amount_starts(word)
    if starts:
        found.append(_amount_starts(starts))
    return or_(*found)


def _date_runs(words: list[str]) -> list[tuple[list[str], tuple[str, str] | None]]:
    """The words of a search, each run of them that names a date taken together (`read_date`).

    The longest run first, so "25 sep 2026" is one day, not "25 sep" and a "2026" that would have
    to stand somewhere in the row as well. A search of May's name alone is a word
    (`_MAY_ALONE_IS_A_WORD`).
    """
    if len(words) == 1 and words[0].lower() in _MAY_ALONE_IS_A_WORD:
        return [(words, None)]
    runs: list[tuple[list[str], tuple[str, str] | None]] = []
    at = 0
    while at < len(words):
        for size in (3, 2, 1):
            run, when = words[at : at + size], read_date(words[at : at + size])
            if when:
                break
        runs.append((run, when))
        at += len(run)
    return runs


def _as_one_figure(search: str) -> list[ColumnElement[bool]]:
    """A search of several words read whole as one figure: its amount, and the start of one.

    "1 234,56" is an amount with a space in it. Where the spaces are the groups, the way twelve of
    the languages print a figure (`_SPACE_GROUPED`), it is also the start of one: "1 234". Nothing
    when the whole is no figure. `search_condition` finds with it and `amount_first_order` ranks.
    """
    found: list[ColumnElement[bool]] = []
    amounts = parse_amount(search)
    if amounts:
        found.append(_amount_is(amounts))
    spaced = " ".join(search.split())
    if _SPACE_GROUPED.fullmatch(spaced):
        # The spaces are the groups: read them as the grouping sign the decimal is not.
        starts = amount_starts(spaced.replace(" ", "," if "." in spaced else "."))
        if starts:
            found.append(_amount_starts(starts))
    return found


def search_condition(params: Mapping[str, Any]) -> ColumnElement[bool]:
    """The rows a search finds: every word somewhere in the row, or all of it as an amount or IBAN.

    Words that name a date find the rows of that day or month, beside the rows that hold those
    words. The whole search is read as an amount beside its words, so a figure written with a
    space inside it, "1 234,56", still finds its rows — and as an IBAN, so one typed in its groups
    still finds its own although its last group, "00", is too short a number for an IBAN.
    """
    search = params.get("search") or ""
    words = search_words(search)
    if not words:
        return true()
    each: list[ColumnElement[bool]] = []
    for run, when in _date_runs(words):
        run_found = and_(*(_finds(word, params) for word in run))
        if when:
            pattern, printed = when
            run_found = or_(func.strftime(pattern, Transaction.booking_date) == printed, run_found)
        each.append(run_found)
    found = and_(*each)
    if len(search.split()) == 1:
        return found
    whole = _as_one_figure(search)
    # Read as one IBAN typed in its groups only when it starts like one or a group is four long:
    # "1 234" joined is "1234", the short-number noise the IBAN floor keeps out.
    compact = "".join(words)
    if (
        compact.isalnum()
        and any(ch.isdigit() for ch in compact)
        and (_OWN_IBAN_PIECE.match(compact.lower()) or any(len(word) >= 4 for word in words))
    ):
        whole.append(_in_an_iban(compact))
    return or_(found, *whole)


def best_match_order(params: Mapping[str, Any]) -> list[ColumnElement[Any]]:
    """The order `sort_by=best_match` asks for: the likeliest rows first, then newest first.

    Her answer of 25 September 2026: the list stays on the date, and best match is a choice in the
    sort. A row whose amount is a figure in the search ranks first; a row whose counterparty carries
    every other word — the bank's name, the reader's label or the shop the list shows — next; a row
    that is both, above either. Within each, newest first; without a search, the date's order.
    """
    newest: list[ColumnElement[Any]] = [Transaction.booking_date.desc(), Transaction.id.desc()]
    search = params.get("search") or ""
    words = search_words(search)
    amounts = [amount for word in words for amount in parse_amount(word)]
    if len(search.split()) > 1:
        amounts.extend(parse_amount(search))
    names = [word for word in words if not parse_amount(word)]
    if not amounts and not names:
        return newest
    shops = params.get("shop_names") or {}
    rank: ColumnElement[Any] = literal(0)
    if amounts:
        rank = rank + case((_amount_is(tuple(amounts)), 2), else_=0)
    if names:
        rank = rank + case((and_(*(_names_it(word, shops) for word in names)), 1), else_=0)
    return [rank.desc(), *newest]


def amount_first_order(params: Mapping[str, Any]) -> list[ColumnElement[Any]]:
    """The command palette's order (#1557): for a figure, the rows of its amount first.

    Her answer of 26 September 2026: only in the palette, and only when what was typed is a
    number, the rows whose amount it is or starts come before the rest, each newest first. The
    palette shows five of the rows it asks for, and by date alone "45" put newer rows holding
    "45" in their text above 45,67. A search is a figure when every word reads as one: a single
    word is read as `_finds` reads it, several whole, as `search_condition` reads them. Any other
    search, or none, is the date's order. The list's own orders do not change: the date, and
    best match, where only the exact amount ranks.
    """
    newest: list[ColumnElement[Any]] = [Transaction.booking_date.desc(), Transaction.id.desc()]
    search = params.get("search") or ""
    words = search_words(search)
    if not words or not all(parse_amount(word) for word in words):
        return newest
    hits: list[ColumnElement[bool]] = []
    if len(words) == 1:
        hits.append(_amount_is(parse_amount(words[0])))
        starts = amount_starts(words[0])
        if starts:
            hits.append(_amount_starts(starts))
    if len(search.split()) > 1:
        hits.extend(_as_one_figure(search))
    if not hits:
        return newest
    return [case((or_(*hits), 1), else_=0).desc(), *newest]
