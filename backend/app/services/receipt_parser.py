from __future__ import annotations

"""Pure receipt parsing helpers for OCR output.

This module intentionally contains no database or network dependencies so it is
fully unit-testable. It extracts likely totals and dates from noisy OCR text.
"""

import re
from dataclasses import dataclass
from datetime import date as DateValue
from datetime import timedelta
from decimal import ROUND_HALF_EVEN, Decimal

from app.core.money import decimal_from_text, to_float_for_unconverted
from app.core.region import date_order
from app.core.timezone import today_local

_AMOUNT_TOKEN_RE = re.compile(
    r"""
    (?<!\d)
    (?:€|\$|eur|usd)?\s*
    [+-]?
    (?:\d{1,3}(?:[.,\s]\d{3})+|\d+)
    (?:[.,]\d{1,2})?
    (?!\d)
    """,
    re.IGNORECASE | re.VERBOSE,
)

_CURRENCY_RE = re.compile(r"(?:€|\$|\beur\b|\busd\b)", re.IGNORECASE)
#: The marks that name a currency, per currency (#1577). A dollar sign is read as USD.
_CURRENCY_MARKS = (
    ("EUR", re.compile(r"€|\beur\b", re.IGNORECASE)),
    ("USD", re.compile(r"\$|\busd\b", re.IGNORECASE)),
)
_NUMERIC_RE = re.compile(r"^\d+(?:\.\d+)?$")

_DATE_YYYY_MM_DD_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATE_DD_SEP_MM_SEP_YY_RE = re.compile(r"\b(\d{2})[-/](\d{2})[-/](\d{2}|\d{4})\b")
#: A dotted date (25.09.2026, the German and Nordic way, #1904), never a link in a longer chain of
#: dotted numbers: a French phone number (01.42.68.53.00) or a grouped amount is no date.
_DATE_DOTTED_RE = re.compile(r"(?<![\d.])(\d{2})\.(\d{2})\.(\d{2}|\d{4})(?!\.?\d)")

_TOTAL_KEYWORDS = (
    "total",
    "totaal",
    "te betalen",
    "amount due",
    "grand total",
    "bedrag",
)
#: A SUBTOTAL IS NO TOTAL. A Dutch receipt prices with VAT included, so the subtotal stands ABOVE the
#: total whenever a bonus, a coupon or a deposit return comes between them; counted as a total line it
#: tied with the real one and won on being the larger, and the receipt read as what was not paid. It
#: keeps half a total's weight, so where no total line is printed it still beats the cash handed over.
_SUBTOTAL_RE = re.compile(r"\bsub[\s-]*tota+l|\btussen\s*tota+l", re.IGNORECASE)


@dataclass(frozen=True)
class AmountCandidateDebug:
    amount: Decimal
    score: int
    has_decimals: bool
    has_currency: bool
    line_has_total_keyword: bool


@dataclass(frozen=True)
class ReceiptParseResult:
    amount: Decimal | None
    date: DateValue | None
    amount_candidates: list[Decimal]
    date_candidates: list[DateValue]
    amount_ranked_candidates: list[AmountCandidateDebug]
    #: The one currency the receipt shows, or None (`detect_currency`, #1577).
    currency: str | None = None


@dataclass(frozen=True)
class _AmountCandidate:
    value: Decimal
    has_decimals: bool
    has_currency: bool
    line_has_total_keyword: bool
    line_is_subtotal: bool = False


_CENT = Decimal("0.01")
_AMOUNT_CAP = 1_000_000


def _candidate_value(exact: Decimal) -> Decimal | None:
    """A token's amount as a candidate (#1852): its magnitude, exact as printed, or None past the
    million cap. Only a token with both separators can carry a third decimal (`1.234,567`); that
    one is taken to the cent as the float it was ranked as until #1852 rounded it, half to even on
    the binary value, so a receipt keeps the figure it was given before, at the cap's edge too."""
    magnitude = exact.copy_abs()
    exponent = magnitude.as_tuple().exponent
    if isinstance(exponent, int) and exponent >= -2:
        value = magnitude
    elif magnitude > 2 * _AMOUNT_CAP:
        # Far past the cap whatever the cent does, and short of a float's range in the step below.
        return None
    else:
        value = Decimal(to_float_for_unconverted(magnitude)).quantize(_CENT, ROUND_HALF_EVEN)
    return None if value > _AMOUNT_CAP else value


def _parse_amount_token_exact(token: str) -> Decimal | None:
    """An OCR token's amount read into a `Decimal`, exactly (#1848), or None when it holds none.

    With one kind of separator, the last one is the decimal mark when one or two digits follow it,
    and groups thousands when three do (#1861): `12,3` is 12.30 and `0.1` is 0.10, `1.234` is 1234.
    A thousands separator always groups three digits, so one digit behind a separator cannot be
    one; reading it as tens of cents is what the figure says, where the old thousands reading made
    `12,3` a hundred and twenty-three and `0.1` one. A receipt prints two decimals or none, so a
    single one is most often a lost trailing zero, and still a figure worth offering: it does not
    count as a printed two-decimal amount in the ranking (`_token_has_decimals`).
    """
    cleaned = _CURRENCY_RE.sub("", token.lower())
    cleaned = cleaned.replace("\u00a0", "").replace(" ", "")
    if not cleaned:
        return None

    negative = cleaned.startswith("-")
    cleaned = cleaned.lstrip("+-")

    if "," in cleaned and "." in cleaned:
        # Decimal separator is whichever appears last.
        last_comma = cleaned.rfind(",")
        last_dot = cleaned.rfind(".")
        decimal_sep = "," if last_comma > last_dot else "."
        thousands_sep = "." if decimal_sep == "," else ","
        normalized = cleaned.replace(thousands_sep, "").replace(decimal_sep, ".")
    elif "," in cleaned:
        left, right = cleaned.rsplit(",", 1)
        if len(right) in (1, 2):
            normalized = left.replace(",", "") + "." + right
        else:
            normalized = cleaned.replace(",", "")
    elif "." in cleaned:
        left, right = cleaned.rsplit(".", 1)
        if len(right) in (1, 2):
            normalized = left.replace(".", "") + "." + right
        else:
            normalized = cleaned.replace(".", "")
    else:
        normalized = cleaned

    if not _NUMERIC_RE.match(normalized):
        return None

    try:
        value = decimal_from_text(normalized)
    except ValueError:
        # `\d` matches the digits of another script too, which `float()` read.
        return None
    # `copy_negate`, not `-`: the minus of a Decimal rounds to its context's precision.
    return value.copy_negate() if negative else value


def _token_has_decimals(token: str) -> bool:
    return bool(re.search(r"[.,]\d{2}\b", token))


def _extract_amount_candidates_detailed(text: str) -> list[_AmountCandidate]:
    candidates: list[_AmountCandidate] = []
    seen: set[tuple[Decimal, bool, bool, bool, bool]] = set()

    for line in text.splitlines():
        lower = line.lower()
        line_is_subtotal = bool(_SUBTOTAL_RE.search(lower))
        line_has_total_keyword = not line_is_subtotal and any(keyword in lower for keyword in _TOTAL_KEYWORDS)
        line_has_currency = bool(_CURRENCY_RE.search(line))

        for token in _AMOUNT_TOKEN_RE.findall(line):
            exact = _parse_amount_token_exact(token)
            abs_value = _candidate_value(exact) if exact is not None else None
            if abs_value is None:
                continue

            candidate = _AmountCandidate(
                value=abs_value,
                has_decimals=_token_has_decimals(token),
                has_currency=bool(_CURRENCY_RE.search(token)) or line_has_currency,
                line_has_total_keyword=line_has_total_keyword,
                line_is_subtotal=line_is_subtotal,
            )
            key = (
                candidate.value,
                candidate.has_decimals,
                candidate.has_currency,
                candidate.line_has_total_keyword,
                candidate.line_is_subtotal,
            )
            if key in seen:
                continue
            seen.add(key)
            candidates.append(candidate)

    return candidates


def extract_amount_candidates(text: str) -> list[Decimal]:
    """Extract normalized monetary values from OCR text, exactly (#1852)."""
    results: list[Decimal] = []
    seen: set[Decimal] = set()
    for candidate in _extract_amount_candidates_detailed(text):
        if candidate.value in seen:
            continue
        seen.add(candidate.value)
        results.append(candidate.value)
    return results


def _safe_date(year: int, month: int, day: int) -> DateValue | None:
    try:
        return DateValue(year, month, day)
    except ValueError:
        return None


def extract_date_candidates(text: str) -> list[DateValue]:
    """Extract candidate dates: YYYY-MM-DD, and two numbers and a year (10-09-2026, 10/09/26,
    10.09.2026).

    TWO NUMBERS AND A YEAR ARE READ IN THE INSTALLATION'S ORDER (#1904), not day first always: on an
    American installation `10/09/2026` is 9 October and `09/25/2026` a date at all. A country that
    writes the year first says nothing of the order and reads day first. A date that does not exist
    in the installation's order is read day first, and never in a third way. Unlike a CSV's date
    column (#1831) a receipt is free text, so its other numbers never vote on the order: an article
    number such as 05-40-12 would turn a whole receipt month first.
    """
    results: list[DateValue] = []
    seen: set[DateValue] = set()

    for year_raw, month_raw, day_raw in _DATE_YYYY_MM_DD_RE.findall(text):
        candidate = _safe_date(int(year_raw), int(month_raw), int(day_raw))
        if candidate and candidate not in seen:
            seen.add(candidate)
            results.append(candidate)

    month_first = date_order() == "mdy"
    two_way = [*_DATE_DD_SEP_MM_SEP_YY_RE.findall(text), *_DATE_DOTTED_RE.findall(text)]
    for first_raw, second_raw, year_raw in two_way:
        year = int(year_raw)
        if len(year_raw) == 2:
            year = 2000 + year if year < 70 else 1900 + year
        first, second = int(first_raw), int(second_raw)
        day_first = _safe_date(year, second, first)
        candidate = (_safe_date(year, first, second) or day_first) if month_first else day_first
        if candidate and candidate not in seen:
            seen.add(candidate)
            results.append(candidate)

    return results


def _rank_amount_candidates(candidates: list[_AmountCandidate]) -> list[AmountCandidateDebug]:
    if not candidates:
        return []

    has_any_decimal_candidate = any(candidate.has_decimals for candidate in candidates)

    def _score(candidate: _AmountCandidate) -> int:
        score = 0

        if candidate.line_has_total_keyword:
            score += 4
        elif candidate.line_is_subtotal:
            score += 2
        if candidate.has_currency:
            score += 3
        if candidate.has_decimals:
            score += 3
        else:
            score -= 2

        # If OCR found at least one decimal amount, penalize integer-only tokens
        # (often order numbers or IDs, e.g. "202") to avoid false totals.
        if has_any_decimal_candidate and not candidate.has_decimals:
            score -= 3

        if candidate.value >= 100 and not candidate.has_decimals and not candidate.has_currency:
            score -= 2

        return score

    ranked = sorted(
        candidates,
        key=lambda candidate: (
            _score(candidate),
            candidate.line_has_total_keyword,
            candidate.has_decimals,
            candidate.has_currency,
            candidate.value,
        ),
        reverse=True,
    )

    return [
        AmountCandidateDebug(
            amount=candidate.value,
            score=_score(candidate),
            has_decimals=candidate.has_decimals,
            has_currency=candidate.has_currency,
            line_has_total_keyword=candidate.line_has_total_keyword,
        )
        for candidate in ranked
    ]


def _pick_best_amount(
    text: str,
    all_candidates: list[Decimal],
) -> tuple[Decimal | None, list[AmountCandidateDebug]]:
    if not all_candidates:
        return None, []

    detailed = _extract_amount_candidates_detailed(text)
    if not detailed:
        # The candidates are already magnitudes to the cent (`_candidate_value`).
        fallback = max(value.copy_abs() for value in all_candidates)
        return fallback, [
            AmountCandidateDebug(
                amount=fallback,
                score=0,
                has_decimals=False,
                has_currency=False,
                line_has_total_keyword=False,
            )
        ]

    ranked = _rank_amount_candidates(detailed)
    if not ranked:
        return None, []
    return ranked[0].amount, ranked


def detect_currency(text: str) -> str | None:
    """The one currency a receipt shows (#1577): EUR for € or EUR, USD for $ or USD. None when it
    shows neither, or both: a receipt that does not say is never taken for either."""
    shown = {code for code, mark in _CURRENCY_MARKS if mark.search(text)}
    return shown.pop() if len(shown) == 1 else None


def parse_receipt_text(text: str) -> ReceiptParseResult:
    """Parse OCR text into a best-effort amount/date extraction result."""
    amount_candidates = extract_amount_candidates(text)
    date_candidates = extract_date_candidates(text)

    amount, amount_ranked_candidates = _pick_best_amount(text, amount_candidates)
    # THE DAY IT WAS PAID, NEVER ONE STILL TO COME: the latest date the receipt prints, of those not
    # after tomorrow (a receipt from a zone ahead of the installation's may say tomorrow). A return or
    # coupon deadline ("Ruilen tot", "Geldig t/m", "Return by") is later than the purchase, and read as
    # the receipt's date it hid the payment from the match, which looks three days around that date.
    latest_paid = today_local() + timedelta(days=1)
    paid_days = [day for day in date_candidates if day <= latest_paid]
    parsed_date = max(paid_days) if paid_days else None

    return ReceiptParseResult(
        amount=amount,
        date=parsed_date,
        amount_candidates=amount_candidates,
        date_candidates=date_candidates,
        amount_ranked_candidates=amount_ranked_candidates,
        currency=detect_currency(text),
    )
