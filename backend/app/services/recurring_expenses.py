"""
Fixed-cost / subscription overview (read-only analysis).

This module produces a **readable overview** of recurring expenses: per counterparty an estimated
cadence (weekly/monthly/quarterly/yearly, else unknown), the typical amount, the number of
observations, the last booking and the next expected debit.

Purely derived from existing transactions — no writes, no extra table.
Called by ``GET /api/v1/dashboard/recurring``.

Detection rules:
- Expenses only (``amount < 0``), no internal transfers.
- Group by counterparty key: normalized IBAN wins, otherwise normalized
  name (≥4 alphanumeric chars).
- At least ``_MIN_OCCURRENCES`` (3) bookings.
- Cadence from the median of the intervals between consecutive bookings.
  Too erratic (interval spread too large) → ``irregular`` and excluded.
- Amounts must be reasonably stable (spread ≤ ``_MAX_AMOUNT_DEVIATION``
  around the median) — absorbs energy-tariff/data-usage fluctuations.

EXACT, IN THE INSTALLATION'S BASE (#1849, ADR-0045). The debits are read as their ``amount_minor``
twins and each is taken into the base (``fx.get_base_currency``) as an exact fraction, at the ratio
``fx.to_base`` converts at (``fx.base_ratio``), never rounded: a row is not a figure. Every
DECISION — recurring or not (the amount spread), a known subscription's dominant cluster (its
five-unit bands), a level the amount settled on, the subscription and fixed-cost thresholds, the
year-ago level and the trend — is made on those exact values, so none of them turns on where a
rounding fell, and on the float code's ledgers they decide as it did
(``test_recurring_expenses_parity.py``). Each FIGURE — the typical amount, the last one, the monthly
equivalent (the cadence's exact ratio, ``_MONTHLY_RATIO``; a four-weekly charge's 13/12; an unknown
one's year over twelve), the annual cost (twelve monthly equivalents) and the year-ago monthly
level — is rounded ONCE, a half away from zero, into a ``Money`` of the base (``ExpenseFigures``), the group's only money. A row
whose currency has no figure in the base withholds its group's money, as before.
"""
from __future__ import annotations

import functools
import json
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any, Literal, NamedTuple, TypeVar, cast

from sqlalchemy import ColumnElement, not_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.orm.attributes import flag_modified

from app.core import write_stamp
from app.core.money import (
    Money,
    Unrounded,
    divide,
    from_minor,
    to_minor,
)
from app.core.timezone import local_date_of, today_local
from app.models.account import Account
from app.models.category import Category
from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.schemas.account import twin_code
from app.schemas.money import Ratio
from app.services import fx
from app.services.account_balances import converts_to_base
from app.services.card_balance import DEBT_KIND
from app.services.category_memory import normalize_iban, normalize_name
from app.services.report_scope import _excluded_category_clause, _external_counterparty_clause

_MIN_OCCURRENCES = 3
_MAX_AMOUNT_DEVIATION = 0.50

# How far back "a year ago" reaches for the year-over-year level. Eleven months rather than
# twelve: a monthly item bills on a moving day, so a hard 365 misses the twelfth payment for
# every item whose billing day drifted forward, and the figure would then be missing precisely
# for the ordinary case it exists to serve.
_YEAR_AGO_LOOKBACK_DAYS = 335

# Conservative chunk size for ``IN (...)`` / bulk UPDATE statements so we stay well
# under SQLite's default bound-parameter limit (historically 999).
_SQLITE_VAR_LIMIT = 900

# Expected intervals (days) per cadence, with tolerance window.
_CADENCE_BANDS: list[tuple[str, int, int]] = [
    ("weekly", 5, 10),
    ("monthly", 24, 38),
    ("quarterly", 80, 100),
    ("yearly", 330, 400),
]

# Normalized monthly-equivalent factor per cadence.
_MONTHLY_FACTOR: dict[str, float] = {
    "weekly": 52 / 12,
    "monthly": 1.0,
    "quarterly": 1 / 3,
    "yearly": 1 / 12,
}
# The same factors as the exact ratios they are written as (#1849): what a figure is made with.
_MONTHLY_RATIO: dict[str, Fraction] = {
    "weekly": Fraction(52, 12),
    "monthly": Fraction(1),
    "quarterly": Fraction(1, 3),
    "yearly": Fraction(1, 12),
}
_DAYS_PER_YEAR = 365
#: A monthly-band median of 28 days steps 28 days to its next date (a weekday, not a day of the month).
_FOUR_WEEKS_DAYS = 28
#: A charge every four weeks (``_every_four_weeks``, #2825, TIME-8) books 13 times a year, as a weekly
#: one books 52 (``_MONTHLY_RATIO["weekly"]``), never twelve.
_FOUR_WEEKLY_PER_MONTH = Fraction(13, 12)
# A known subscription's amounts are banded in fives of the base to find its dominant cluster.
_BAND_WIDTH = Fraction(5)

_SUBSCRIPTION_CATEGORY_HINTS = {
    "cat_subscriptions",
    "cat_entertainment",
    "cat_telecom",
    "cat_education",
    "cat_personal_care",
    "cat_fixed_costs",   # Fixed costs — contains many recurring direct debits
    "cat_sport",         # gym/fitness memberships
}
_NON_SUBSCRIPTION_CATEGORY_HINTS = {
    "cat_housing",
    "cat_energy",
    "cat_insurance",
    "cat_tax",
    "cat_home",
}
_HIGH_VARIANCE_FIXED_COST_CATEGORY_HINTS = {
    "cat_housing",
    "cat_loans",
    "cat_energy",
    "cat_insurance",
    "cat_telecom",    # telecom bills vary + one-off charges on same IBAN
    "cat_fixed_costs",  # fixed costs: mortgage, insurance, etc.
}
# SEPA recurring direct debit ("doorlopende incasso"): recurring mandate —
# strong subscription signal.
_SEPA_RECURRING_RE = re.compile(
    r"SEPA\s+Incasso\s+algemeen\s+doorlopend",
    re.IGNORECASE,
)
_GENERIC_COUNTERPARTY_LABELS = {
    "gemeente",
    "city",
}
_SUBSCRIPTION_LABEL_RE = re.compile(
    r"\b("
    # International
    r"netflix|spotify|disney|hbo|prime|icloud|dropbox|adobe|notion|canva|"
    r"youtube|patreon|office\s*365|microsoft\s*365|apple\s*one|viaplay|videoland|"
    r"strava|headspace|calm|podimo|storytel|audible|kindle|deezer|tidal|"
    r"duolingo|grammarly|lastpass|1password|nordvpn|expressvpn|"
    # Dutch telecoms & utilities
    r"kpn|t-mobile|t\s*mobile|vodafone|ziggo|odido|simpel|tele2|"
    r"xs4all|freedom|budget\s*mobiel|lebara|"
    # Dutch fitness / lifestyle
    r"basic.fit|basic\s*fit|onefit|sportcity|healthclub|david\s*lloyd|"
    r"nsx|nationaal\s*sportcentrum|"
    # Dutch media / news
    r"npo\s*plus|blendle|fd\.nl|volkskrant|telegraaf|nu\.nl|rtl\s*xl|"
    r"streamz|npo|nos"
    r")\b"
)

# Category-NAME signals (matched on the human label, not a canonical id) so the
# subscription/fixed-cost split works for user-defined categories too — most installs
# do not use the built-in `cat_*` ids the id-hint sets key off.
_FIXED_COST_NAME_RE = re.compile(
    r"verzeker|hypothe|\bhuur|energ|\bgas\b|water|licht|stroom|"
    r"belasting|toeslag|vaste\s*last|gemeente|waterschap|lease|aflossing|\bloan",
    re.IGNORECASE,
)
_SUBSCRIPTION_NAME_RE = re.compile(r"abonnement|streaming", re.IGNORECASE)

# Known fixed-cost providers (NL energy / water / health & general insurers), matched on
# the counterparty label so an energy or insurance charge lands as a fixed cost even when
# it is mis-categorised. Generic provider list, not data-specific — mirrors the
# subscription-brand list above (telecoms stay subscriptions and live in that one).
_FIXED_COST_LABEL_RE = re.compile(
    r"\b("
    # Energy
    r"eneco|essent|vattenfall|greenchoice|energiedirect|oxxio|vandebron|engie|nuon|"
    r"pure\s*energie|budget\s*energie|frank\s*energie|coolblue\s*energie|"
    # Water
    r"vitens|evides|pwn|dunea|oasen|brabant\s*water|waternet|waterbedrijf|wmd|"
    # Insurers / health insurers
    r"vgz|cz|zilveren\s*kruis|menzis|achmea|ohra|fbto|unive|univé|ditzo|interpolis|"
    r"centraal\s*beheer|nationale\s*nederlanden|aegon|\basr\b|allianz|klaverblad|"
    r"zorgverzeker|verzekering|inshared|hema\s*verzeker"
    r")\b",
    re.IGNORECASE,
)


def _looks_like_fixed_cost_label(label: str) -> bool:
    if not label:
        return False
    # normalize_name() may return None; guard it (mirrors _looks_like_subscription_label).
    normalized = normalize_name(label)
    return bool(
        (normalized and _FIXED_COST_LABEL_RE.search(normalized))
        or _FIXED_COST_LABEL_RE.search(label.lower())
    )


@dataclass(slots=True)
class _TxRow:
    """Lightweight projection of the Transaction columns the recurring-expense
    detector actually reads.

    ``detect_recurring_expenses`` only touches ~10 of the Transaction columns, so
    materialising full ORM rows (incl. the heavy ``raw_payload``/``splits``/``tags``
    JSON) for every debit in the 400-day window is wasteful. We column-select just
    these fields. ``raw_payload`` is hydrated lazily (a second query) only for rows
    that lack a persisted ``sepa_mandate_ref`` and may still need the structured-code
    / remittance fallback in :func:`_sepa_recurring_mandate`.
    """

    id: str
    #: The debit in the base, exactly (negative, as booked), at the ratio ``fx.to_base`` converts
    #: at (#1849). ``None`` when this row's currency has no figure in the base — carried, not
    #: dropped, so the group it belongs to knows its money is unanswerable instead of quietly
    #: averaging the rest.
    amount: Fraction | None
    currency: str
    booking_date: date
    counterparty_iban: str | None
    counterparty_name: str | None
    description: str | None
    category_id: str | None
    is_recurring_override: bool | None
    sepa_mandate_ref: str | None
    raw_payload: dict | None = None
    #: The same debit in its own currency (a code that names none on its twin's grid, #1886).
    paid: Money | None = None
    account_id: str | None = None


class ExpenseFigures(NamedTuple):
    """A group's money, exactly, in the installation's base (#1849), each figure rounded once."""

    average: Money
    last: Money
    monthly_equivalent: Money
    annual_cost: Money
    monthly_equivalent_year_ago: Money | None


#: The question about bills told apart under one payee, or the reader's answer to it (#2991).
DuplicateState = Literal["suspected", "same", "separate"]


@dataclass
class RecurringExpenseGroup:
    """A recurring charge that was detected — and, separately, what it costs.

    THE DATES AND THE MONEY ARE DIFFERENT KINDS OF FACT. That a charge repeats every month at this
    merchant is established by booking dates, and a missing exchange rate has no opinion about a
    calendar. What it costs in the base is a conversion, and without a rate there is no answer. So
    an unconvertible group is still a detected group — it keeps its cadence, its dates, its count
    and its label — and its ``figures`` are ``None`` with ``unconvertible_currency`` naming why.

    They used to be not-a-number, against which every comparison is False: the amount-stability
    gate passed without being applied, and the sort left the group where the database had it.
    """

    key_kind: str
    key_value: str
    label: str
    counterparty_iban: str | None
    category_id: str | None
    category_name: str | None
    cadence: str
    occurrences: int
    first_date: date
    last_date: date
    next_expected_date: date | None
    is_active: bool
    amount_trend: Ratio | None
    confidence: float
    is_subscription: bool
    is_fixed_cost: bool
    mandate_ref: str | None = None
    #: The currency this charge is billed in, when it has no rate. Set exactly when ``figures`` is
    #: ``None``.
    unconvertible_currency: str | None = None
    #: Every payment in this group as ``(booking_date, amount in its own currency, positive)``: a
    #: report converts a month's total per currency once, as every sum in the base (#1849).
    #:
    #: WHAT IT IS FOR: a group knows its monthly equivalent, which is a rate; a report block that
    #: draws fixed costs over time needs the actual payments, which is a series. Attaching them
    #: here rather than re-querying keeps one answer to "which rows are in scope" — a second scan
    #: with a second WHERE is a second chance to disagree with the first.
    #:
    #: KEPT WHEN THE GROUP IS UNCONVERTIBLE: its dates are facts, and a report withholds every
    #: month they fall in rather than draw those months without the bill.
    payments: tuple[tuple[date, Money], ...] = ()
    #: The group's money, exactly, in the base; ``None`` where it is withheld (#1849).
    figures: ExpenseFigures | None = None
    #: The account its last payment left: Safe to spend sets aside what leaves the buffer (#2006).
    account_id: str | None = None
    #: The day of the month it is due on when it steps by the calendar, else None (#2006).
    usual_day: int | None = None
    cadence_guessed: bool = False
    #: Bills to this one counterparty on days of their own (#2006), whose money the group adds up.
    parts: tuple[RecurringExpenseGroup, ...] = ()
    #: The same payments read as one bill (#2656), or as the days read them (#2664): the larger is due.
    as_one: RecurringExpenseGroup | None = None
    #: The one number of days every payment came apart, on a calendar cadence (#2656).
    every_days: int | None = None
    #: Only its one day let its amounts pass (#2656): set aside, but it names the group only if all are.
    amount_waived: bool = False
    #: Cut from a whole that did not pass (#2656), so no bill at all before the cut: the forecast's
    #: baseline takes none of its money out, whatever its fixed-cost flag says.
    whole_failed: bool = False
    #: Bills told apart by their rank in the month (#2664), the days' reading their ``as_one``.
    ranked: bool = False
    #: One plan read two ways about a cut beside a rise (#2784, `_higher_reading`): its part and its whole
    #: are two readings of the same bill, not two bills, so what is due is what `bills_due` sets aside.
    read_both_ways: bool = False
    #: Read both ways about its new price off its step (#3071, `_CutReading.rival`): the bills of either
    #: reading are this part's, to the card whose payment covers it. With nothing left to pay this month it
    #: is no bill a card covers, and the payee's other bills keep their own alerts (review of #3071).
    off_step: bool = False
    #: A plan whose new price is a run of payments off its step (`_new_prices_off_the_step`, #3082): its newest
    #: payment is its price (`_a_new_price`), as the run is no partial payment or discount. Priced at its
    #: average, a fall's run set aside the old price on each of its steps (45.00, 38.00, 52.00 after 67.48).
    new_price_run: bool = False
    #: After months collected at once (#2784), the plan's last day they paid for: its bills step on
    #: from there at the plan's price, not from the catch-up's or a fee's day at the catch-up's.
    paid_through: date | None = None
    #: With ``paid_through``, the plan's own last payment before the catch-up, in the base (#2784).
    plan_paid: Money | None = None
    #: A payment in it went to an own loan or mortgage (``loan_payments``, #2826, APP-6): its bill is
    #: the instalment, the typical amount, never an extra repayment that happened to come last.
    pays_a_loan: bool = False
    #: With ``pays_a_loan``, the last payment is the new instalment after a rate reset (#2859, item 4):
    #: above the typical amount, below twice it, on its step. Its bill is that payment.
    instalment_rose: bool = False
    #: With ``pays_a_loan``, the newest payment the reading took for an extra repayment while the plan's
    #: next instalment stays due, and the reader has not said what it was (#2953, #2962): the data cannot
    #: tell an instalment paid early from an extra, so the instalment stays set aside and the reader is
    #: asked. Its id, its day and its amount as paid.
    payment_in_doubt: tuple[str, date, Money | None] | None = None
    #: Bills told apart under one payee (`bills_told_apart`, two or more) that may be one plan read twice
    #: (#2991): ``"suspected"`` until the reader says, every bill set aside as before; ``"same"`` once the
    #: reader called them one bill, when `bills_due` sets aside the one reading that sets the most aside;
    #: ``"separate"`` once the reader kept them apart. None on a group of one bill.
    duplicate: DuplicateState | None = None


def recurring_key(
    counterparty_iban: str | None,
    counterparty_name: str | None,
) -> tuple[Literal["iban", "name"], str] | None:
    """Canonical recurring-group key: normalized IBAN wins, else normalized name.

    Single source of truth for the ``(key_kind, key_value)`` used to line up a
    detected recurring group with its stored ``SubscriptionProfile`` and
    ``RecurringTabOverride`` (and the transaction-level subscription flags).
    Returns ``None`` when neither counterparty field yields a usable key.
    """
    iban = normalize_iban(counterparty_iban)
    if iban:
        return ("iban", iban)
    name = normalize_name(counterparty_name)
    if name:
        return ("name", name)
    return None


def _looks_like_subscription_label(label: str) -> bool:
    # Check both the normalized form and the original (lowercased) so that
    # names like "KPN B.V." match even after normalization strips punctuation.
    normalized = normalize_name(label)
    original_lower = label.lower()
    return (
        bool(normalized and _SUBSCRIPTION_LABEL_RE.search(normalized))
        or bool(_SUBSCRIPTION_LABEL_RE.search(original_lower))
    )


_MANDATE_REF_RE = re.compile(r"machtiging[:\s]*([A-Za-z0-9][A-Za-z0-9./-]{3,39})", re.IGNORECASE)


def extract_sepa_mandate_ref(raw_payload: dict | None) -> str | None:
    """The SEPA mandate reference ("Machtiging: …") of a recurring direct debit, parsed
    from the bank remittance. Identifies the underlying contract across payments even when
    the counterparty name/IBAN representation drifts — used for contract tracking/dedup.
    Returns None when there is no mandate line (non-direct-debit transactions)."""
    if not isinstance(raw_payload, dict):
        return None
    rem = raw_payload.get("remittance_information")
    text = " ".join(str(x) for x in rem) if isinstance(rem, list) else str(rem or "")
    match = _MANDATE_REF_RE.search(text)
    return match.group(1).strip() if match else None


def _sepa_recurring_mandate(tx: _TxRow) -> bool:
    """True when the bank's own SEPA metadata marks this transaction as a RECURRING direct
    debit ("doorlopende incasso"). This is a deterministic signal present from the FIRST
    payment — far stronger and earlier than inferring recurrence from a cluster of history.

    Reads the structured payload codes (``bank_transaction_code`` = "SDD-CREDITOR",
    ``reference_number_schema`` = "SDDM") and falls back to the remittance text for banks
    that only put the marker there ("SEPA Incasso algemeen doorlopend" / "Machtiging").
    A one-off ("eenmalig") direct debit is explicitly excluded.
    """
    # Fast path: a persisted mandate reference already proves a recurring direct debit.
    if getattr(tx, "sepa_mandate_ref", None):
        return True
    rp = tx.raw_payload if isinstance(tx.raw_payload, dict) else {}
    code = str((rp.get("bank_transaction_code") or {}).get("description") or "").upper()
    schema = str(rp.get("reference_number_schema") or "").upper()
    rem = rp.get("remittance_information")
    rem_text = " ".join(str(x) for x in rem) if isinstance(rem, list) else str(rem or "")
    low = f"{rem_text} {tx.description or ''}".lower()
    if "eenmalig" in low:
        return False
    # Structured: a creditor-initiated SEPA Direct Debit under a mandate schema is, in
    # practice, a recurring contract (insurance, utility, lease, telecom, subscription).
    if "SDD" in code or schema.startswith("SDD"):
        return True
    # Text fallback for providers without the structured codes.
    return "doorlopend" in low or bool(tx.description and _SEPA_RECURRING_RE.search(tx.description))


def _has_sepa_recurring_mandate(members: list[_TxRow]) -> bool:
    """True if any transaction in the group is a bank-confirmed recurring SEPA mandate."""
    return any(_sepa_recurring_mandate(tx) for tx in members)


def _subscription_signal_score(
    *,
    cadence: str,
    confidence: float,
    monthly_equivalent: Fraction | None,
    occurrences: int,
    category_id: str | None,
    category_name: str | None,
    label: str,
) -> int:
    """How likely a recurring group is a consumer subscription. Compared against the
    fixed-cost score to decide. Note: SEPA "doorlopende incasso" is NOT used — in the
    Netherlands nearly every recurring charge (insurance, energy, Netflix alike) is a
    SEPA direct debit, so it cannot tell the two apart."""
    score = 0

    if cadence in {"monthly", "quarterly", "yearly"}:
        score += 2
    elif cadence == "weekly":
        score += 1

    if confidence >= 0.75:
        score += 1
    if occurrences >= 6:
        score += 1

    # Subscriptions are small; a large monthly amount points to a fixed cost. The amount is the
    # exact one in the base, before its figure is rounded (#1849); a withheld one says neither.
    if monthly_equivalent is not None:
        if 0 < monthly_equivalent <= 75:
            score += 1
        elif monthly_equivalent > 150:
            score -= 2

    if category_id in _SUBSCRIPTION_CATEGORY_HINTS:
        score += 1
    if category_id in _NON_SUBSCRIPTION_CATEGORY_HINTS:
        score -= 2
    if category_name and _SUBSCRIPTION_NAME_RE.search(category_name):
        score += 2
    if category_name and _FIXED_COST_NAME_RE.search(category_name):
        score -= 2

    if _looks_like_subscription_label(label):
        score += 2
    if _looks_like_fixed_cost_label(label):
        score -= 2

    return score


def _fixed_cost_signal_score(
    *,
    cadence: str,
    confidence: float,
    monthly_equivalent: Fraction | None,
    occurrences: int,
    category_id: str | None,
    category_name: str | None,
    label: str = "",
) -> int:
    """How likely a recurring group is a fixed cost (large, regular, obligatory:
    mortgage, rent, energy, insurance, taxes, lease) rather than a subscription. SEPA
    direct debit is deliberately not used — see _subscription_signal_score."""
    score = 0

    if cadence in {"monthly", "quarterly", "yearly"}:
        score += 2
    elif cadence == "weekly":
        score += 1

    if confidence >= 0.60:
        score += 1
    if occurrences >= 4:
        score += 1

    # High amount is the primary signal for fixed costs: the exact one in the base (#1849).
    if monthly_equivalent is not None and monthly_equivalent > 100:
        score += 1
    if monthly_equivalent is not None and monthly_equivalent > 300:
        score += 2

    if category_id in _HIGH_VARIANCE_FIXED_COST_CATEGORY_HINTS:
        score += 2
    if category_id in _SUBSCRIPTION_CATEGORY_HINTS:
        score -= 2
    if category_name and _FIXED_COST_NAME_RE.search(category_name):
        score += 2
    if category_name and _SUBSCRIPTION_NAME_RE.search(category_name):
        score -= 2
    if _looks_like_fixed_cost_label(label):
        score += 2

    return score


def _classify_cadence(median_interval_days: float) -> str | None:
    for name, low, high in _CADENCE_BANDS:
        if low <= median_interval_days <= high:
            return name
    return None


_CADENCE_MONTHS: dict[str, int] = {"monthly": 1, "quarterly": 3, "yearly": 12}
#: Days of the month this far apart are two bills' (#2006): more than a weekend and a holiday move.
_DAYS_APART = 5
#: Beside the weekend, the holidays banks close on (#2006): New Year's Day and the Christmas days.
_CLOSED = frozenset({(1, 1), (12, 25), (12, 26)})


# THE DATE HELPERS BELOW ARE MEMOISED: they read nothing but their arguments, and a detection run
# asks them the same dates over and over (`_by_day_of_month` every booked date against every day of
# the month a counterparty was seen on, `_paid_days` all 31 days for every booking). A five-year
# ledger of twenty accounts asked `_paid_for` about a million times for 12,393 distinct answers, and
# an uncached detection took 707-778 ms memoised against 1,511-1,640 ms, the same groups.
# `_forget_dates` empties the memos once a run has stored its answer; the few dates the readers
# outside a run ask (`bills_due`, the insights, recurring income) stay until the next run.
@functools.cache
def _months_on(day: date, months: int, on: int) -> date:
    """The ``on``-th of the month ``months`` after ``day``'s, clamped to that month's last day."""
    year, month = divmod(day.month - 1 + months, 12)
    year += day.year
    month += 1
    last_day = (date(year + (month // 12), (month % 12) + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(on, last_day))


def _next_on_the_calendar(
    last: date, cadence: str, median_interval_days: float, day: int | None = None
) -> date:
    """The next booking: the same day a month, quarter or year on, or one median interval if weekly.

    Calendar cadences step by calendar months, clamped to the month's last day (#405, #1639): rent
    on the 28th is due on the 28th, not a rounded 30 days on. From a bill's usual ``day`` (#2006),
    the booking read as the payment due on the nearest such day.
    """
    months = _CADENCE_MONTHS.get(cadence)
    if months is None:
        return last + timedelta(days=round(median_interval_days))
    if day is None:
        return _months_on(last, months, last.day)
    return _months_on(_nearest(last, day), months, day)


@functools.cache
def _nearest(booking: date, day: int) -> date:
    """The ``day`` of the month nearest a booking: in its month, the one before or the one after."""
    return min(
        (_months_on(booking, shift, day) for shift in (-1, 0, 1)),
        key=lambda on: (abs((on - booking).days), on),
    )


def _closed(day: date) -> bool:
    return day.weekday() >= 5 or (day.month, day.day) in _CLOSED


@functools.cache
def _paid_for(booking: date, day: int) -> bool:
    """Whether a booking pays the nearest ``day`` of the month (#2006): on it, or on the working day
    a weekend, New Year's Day or Christmas moved it to, as Friday 30 May 2025 paid Sunday 1 June."""
    due = _nearest(booking, day)
    late = (booking - due).days
    moved = range(late) if late > 0 else range(late + 1, 1)
    return late == 0 or (
        not _closed(booking) and all(_closed(due + timedelta(days=n)) for n in moved)
    )


def _forget_dates() -> None:
    """Empty the date helpers' memos: what one detection run worked out is not kept past it."""
    for memo in (_months_on, _nearest, _paid_for):
        memo.cache_clear()


def _usual_day(dates: Sequence[date]) -> int:
    """The day of the month a bill is due on (#2006): the one most of its last six bookings, the
    last included, were paid for (`_paid_for`; a month's last day also stands for the 31st). Else
    the last booking's day, as a bill that moved its day and a charge every 30 days keep."""
    recent = sorted(dates)[-6:]
    last = recent[-1]
    gaps = {(b - a).days for a, b in zip(recent, recent[1:], strict=False)}
    if len(recent) > 2 and len(gaps) == 1:
        return last.day
    month_ends = {31 for d in recent if (d + timedelta(days=1)).day == 1}
    days = sorted({d.day for d in recent} | month_ends)
    votes = {day: sum(_paid_for(d, day) for d in recent) for day in days}
    usual = max(days, key=lambda day: (votes[day], day == last.day))
    return usual if 2 * votes[usual] > len(recent) and _paid_for(last, usual) else last.day


def _every_four_weeks(intervals: list[int], interval_days: list[float]) -> bool:
    """Whether payments come every four weeks (#2826, APP-13; a charge's price, #2825, TIME-8): at least four gaps that average 27.5 to
    28.5 days, every one but an outlier at each end (``interval_days``) 26 to 30, a payday a holiday
    moved included. Thirteen a year, the Dutch "4-wekelijks" salary, and two of them in one month a
    year.

    A monthly pay is not this: a fixed day of the month averages the year's 30.4 days. Over two or
    three gaps a pay on a working day of the month (Jan 7, Feb 5, Mar 5) can average 28, so fewer
    than four gaps read as the monthly band, which a median of 28 falls in; the mean is over every
    gap, the outliers too, and a gap of five weeks, a month's, is never one of them.
    """
    return (
        len(intervals) >= 4
        and 27.5 <= statistics.fmean(intervals) <= 28.5
        and all(26 <= v <= 30 for v in interval_days)
        # Five weeks is a month's, never four weeks' (a missed pay leaves eight).
        and not any(33 <= v <= 50 for v in intervals)
    )


_YEARLY_BAND_DAYS = next(high for name, _low, high in _CADENCE_BANDS if name == "yearly")


def _with_the_year_before(txs: list[_TxRow], window_start: date) -> list[_TxRow]:
    """The rows from ``window_start`` on, and for a counterparty seen there once, its latest booking
    before the window when that lies a yearly cadence before (TIME-4).

    Two yearly payments are 365 days apart, so a 400-day window held both for only 35 days after
    the second: for the other eleven months a yearly plan was in no list, and its renewal was not
    set aside, announced or offered for cancelling in time. With the year before it the plan reads
    as it did right after its payment, by the same occurrence floor; a counterparty seen in the
    window more than once, or a year apart from nothing, reads exactly as before. The reader's
    recurring mark on the year before does not count: no mark outside the window does."""
    seen: dict[tuple[str, str], list[_TxRow]] = defaultdict(list)
    before: dict[tuple[str, str], _TxRow] = {}
    for tx in txs:
        key = recurring_key(tx.counterparty_iban, tx.counterparty_name)
        if key is None:
            continue
        if tx.booking_date >= window_start:
            seen[key].append(tx)
        elif key not in before or tx.booking_date > before[key].booking_date:
            before[key] = tx
    year_before = {
        id(earlier)
        for key, earlier in before.items()
        if len(seen.get(key, ())) == 1
        and _classify_cadence((seen[key][0].booking_date - earlier.booking_date).days) == "yearly"
    }
    return [
        tx if tx.booking_date >= window_start else replace(tx, is_recurring_override=None)
        for tx in txs
        if tx.booking_date >= window_start or id(tx) in year_before
    ]


def _interval_days(dates: list[date]) -> list[int]:
    ordered = sorted(dates)
    return [(b - a).days for a, b in zip(ordered, ordered[1:], strict=False) if (b - a).days > 0]


def _collected_at_once(paid: Fraction, level: Fraction, days: int, step_days: float) -> bool:
    """Months collected at once (#2770, #2777): a whole number of the plan's price, within a twentieth,
    nearer that many steps after the plan's last payment than one step fewer."""
    times = round(paid / level) if level > 0 else 0
    return (
        times >= 2
        and abs(paid - times * level) * 20 <= level
        and days * 2 >= step_days * (times * 2 - 1)
    )


def _steps_paid_at_once(paid: Fraction, level: Fraction, days: int, step_days: float) -> int:
    """How many of the plan's steps months collected at once paid (#2784): as many as the price goes
    into them, when they land nearer that many steps after the plan's last payment than one step
    fewer, and more than a quarter step and three days before the step after them. Later than half a
    step past the last of them, they paid that step late (#2794); nearer the next step they may have
    paid it early. 0 when they are no catch-up, or one that lands that near its next step or past it."""
    times = round(paid / level) if level > 0 else 0
    ahead = step_days * (times + 1) - days
    return times if ahead * 4 > step_days and ahead > 3 and _collected_at_once(paid, level, days, step_days) else 0


def _beside_a_rise(
    tx: _TxRow,
    paid: Fraction,
    since: date,
    step_days: float,
    level: Fraction,
    debits: Sequence[tuple[_TxRow, Fraction]],
    spread: Fraction,
    cuts: _CutReading,
) -> bool:
    """A purchase beside a rise (#2777): `_rise_beside` finds the rise."""
    return _rise_beside(tx, paid, since, step_days, level, debits, spread, cuts) is not None


def _rise_beside(
    tx: _TxRow,
    paid: Fraction,
    since: date,
    step_days: float,
    level: Fraction,
    debits: Sequence[tuple[_TxRow, Fraction]],
    spread: Fraction,
    cuts: _CutReading,
) -> _TxRow | None:
    """The rise ``tx`` is a purchase beside (#2777), read on a fixed price only: a bill whose own
    payments stray from its price by more than a twentieth (``spread``) keeps the plain reading. The
    rise is a debit past double the price and at most three times it, on the plan's step after
    ``since``, not months collected at once, nearer the plan's day than ``tx``. ``tx`` is under the
    plan's price (from two thirds up to the price it may also be the plan at a cut paid late; the
    bookings do not say which, so the higher reading, the rise, is set aside within the limits below,
    #2784; within a twentieth of the price or
    above it is the plan's payment, at a new price or late, and keeps the plain reading) and follows the rise by less than three
    quarters of a step or precedes it by at most a quarter (#2784: 5.00 four days before a rise on the
    plan's day), on the plan's day or not; or, more than a quarter step and three days from the plan's
    day (nearer, it may be the plan's payment at a new price), past three times the price (#2784: 50.00
    two weeks after a rise to 17.99 on the plan's day) and after the rise. None when it is neither. ``cuts``
    says how a debit in the cut band is read, once a rise beside it is found (`_CutReading`)."""
    off_day = abs((tx.booking_date - since).days - step_days)
    near_day = off_day * 4 <= step_days or off_day <= 3
    cut = _in_the_cut_band(paid, level)
    small = paid * 3 < level * 2 or cut
    if spread * 20 > level or not (small or (paid > level * 3 and not near_day)):
        return None
    return next(
        (
            rise
            for rise, rise_paid in debits
            if rise is not tx
            and level * 2 < rise_paid <= level * 3
            and (rise.booking_date - since).days * 4 >= step_days * 3
            and (-step_days if small else 0) <= (tx.booking_date - rise.booking_date).days * 4 < step_days * 3
            and abs((rise.booking_date - since).days - step_days) < off_day
            and not _collected_at_once(rise_paid, level, (rise.booking_date - since).days, step_days)
            and not (cut and cuts.plans(tx, since, step_days, rise, before_a_purchase=False))
        ),
        None,
    )


def _in_the_cut_band(paid: Fraction, level: Fraction) -> bool:
    """From two thirds of the plan's price to a twentieth under it (within a twentieth it is the price
    itself, as `_own_price` reads it): a cut paid late or a purchase beside a rise, the bookings do not
    say which (#2784)."""
    return paid * 3 >= level * 2 and paid * 20 < level * 19


def _cut_is_the_plans(tx: _TxRow, since: date, step_days: float, rise: _TxRow | None) -> bool:
    """Whether a debit from two thirds of the price up stays the plan's payment rather than a purchase beside ``rise``
    (#2784): within a quarter step or three days of the next step's day it is that step's payment, and
    beside a rise more than a third of a step from the plan's day (which reads as the next step paid
    early) it is too. Elsewhere the higher reading, the rise, is set aside. With no ``rise``, only the
    debit's own day is judged. A step under four weeks leaves no room between a rise and the next
    payment to tell them apart (weekly, a rise read as the last payment made the plan look lapsed a week
    on), so there it stays the plan's."""
    if step_days < 28:
        return True
    days = (tx.booking_date - since).days
    if days * 4 >= step_days * 7 or days + 3 >= step_days * 2:
        return True
    return rise is not None and abs((rise.booking_date - since).days - step_days) * 3 > step_days


@dataclass(slots=True)
class _CutReading:
    """How one reading of a plan takes a debit from two thirds of the price up beside a rise (#2784): a cut
    paid late or a purchase beside the rise, which the bookings often do not tell apart. The first
    reading goes by the debit's place (`_cut_is_the_plans`). Where that read a lone such debit as a
    purchase, or judged one between the rise and a purchase beside it (``doubt``), the plan is read once
    more as the readings before #2784's limits did (``first`` names the first reading, ``group`` holds
    what it found): a lone one as the plan's payment (#2777), one before a purchase the other way from
    its place (a purchase as #2985 read it, or the payment as #2777 did). The higher of the two is set aside
    (`_higher_reading`, the owner's rule of 16 November 2026). A lone one its place reads as the plan's
    was read so by every reading before, and is read once."""

    first: _CutReading | None = None
    doubt: bool = False
    group: RecurringExpenseGroup | None = None
    #: The reading of the same plan before its new price off its step joined it (#3071): this one is read
    #: as a first reading, and the higher of the two is set aside as with ``first``.
    rival: _CutReading | None = None

    def plans(self, tx: _TxRow, since: date, step_days: float, rise: _TxRow, *, before_a_purchase: bool) -> bool:
        """Whether ``tx``, from two thirds of the price up beside ``rise``, is the plan's payment in this
        reading; ``before_a_purchase`` when a purchase beside the rise follows it."""
        answer = _cut_is_the_plans(tx, since, step_days, rise)
        if self.first is not None:
            return not answer if before_a_purchase else True
        self.doubt = self.doubt or before_a_purchase or not answer
        return answer


def _higher_reading(
    first: RecurringExpenseGroup, second: RecurringExpenseGroup, today: date
) -> RecurringExpenseGroup:
    """A plan read both ways about a debit in the cut band beside a rise (`_CutReading`), as one bill: the
    reading still running where the other has lapsed, so no plan drops while either expects a payment;
    both running, the reading that sets more aside for the rest of the month (of two alike, the one at the
    higher price), as its own one part, with the other as the whole beside it, so that on each day it is
    asked it sets aside what the reading that sets more aside then does (`bills_due`, a whole beside its
    parts, #2656), and a reader who looks at its part (an upcoming-bill alert) sees the reading this
    month's figure is. Read alike, the first reading as it is."""
    if not (first.is_active and second.is_active):
        return second if second.is_active else first
    if _bill_as_due(first) == _bill_as_due(second):
        return first
    month_end = (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    high = max(
        first,
        second,
        key=lambda group: (
            _set_aside(bills_due(group, today=today, until=month_end), has_profile=False, counts=None),
            _price_minor(group),
        ),
    )
    return replace(high, parts=(high,), as_one=second if high is first else first, read_both_ways=True)


def _bill_as_due(group: RecurringExpenseGroup) -> tuple[object, ...]:
    """What `bills_due` and `projected_bill` read of a bill."""
    return (
        group.next_expected_date,
        group.last_date,
        group.paid_through,
        group.cadence,
        group.usual_day,
        group.every_days,
        group.figures,
        group.plan_paid,
        group.pays_a_loan,
        group.instalment_rose,
    )


def _price_minor(group: RecurringExpenseGroup) -> int:
    """A bill's price as set aside, in minor units, a withheld one lowest."""
    price = projected_bill(group, has_profile=False)
    return -1 if price is None else to_minor(price)


def _purchases_beside_a_rise(
    run: Sequence[_TxRow],
    since: date,
    step_days: float,
    level: Fraction,
    debits: Sequence[tuple[_TxRow, Fraction]],
    spread: Fraction,
    cuts: _CutReading,
) -> bool:
    """Whether every booking of ``run``, oldest first, is a purchase beside a rise (#2777): by
    `_rise_beside`, or (#2784) a debit under the price that follows the rise a later booking of the run
    is a purchase beside, further from the plan's day than that rise, and from two thirds of the price up
    held to `_cut_is_the_plans`. The rise paid the plan's step, so of 6.00 and then 5.00 after a rise to
    17.99, the 6.00 is no cut paid late either."""
    rises: list[_TxRow | None] = [
        _rise_beside(tx, -tx.amount, since, step_days, level, debits, spread, cuts)
        if tx.amount is not None and tx.amount < 0
        else None
        for tx in run
    ]
    for i, tx in enumerate(run):
        if rises[i] is not None:
            continue
        rise = next((later for later in rises[i + 1 :] if later is not None), None)
        if (
            rise is None
            or tx.amount is None
            or not 0 < -tx.amount < level
            or tx.booking_date < rise.booking_date
            or abs((rise.booking_date - since).days - step_days) >= abs((tx.booking_date - since).days - step_days)
            or (-tx.amount * 3 >= level * 2 and cuts.plans(tx, since, step_days, rise, before_a_purchase=True))
        ):
            return False
    return True


def _rise_in_place(
    cluster: Sequence[_TxRow],
    least: int,
    today: date,
    debits: Sequence[tuple[_TxRow, Fraction]],
    cuts: _CutReading,
) -> tuple[int, _TxRow] | None:
    """How many of the cluster's newest bookings are purchases beside a rise, and the rise, where peeling
    them would leave fewer than ``least`` payments but at least two (#2784): measured from the step and
    the price of the payments before them, as the peel measures from their price. None otherwise."""
    for n in range(max(len(cluster) - least + 1, 1), len(cluster) - 1):
        before = cluster[:-n]
        gaps = _interval_days([tx.booking_date for tx in before])
        paid = [abs(tx.amount) for tx in before if tx.amount is not None]
        newest = cluster[-1]
        if not gaps or not paid or newest.amount is None or newest.amount >= 0:
            continue
        step = statistics.median(gaps)
        since = before[-1].booking_date
        if (today - since).days * 4 < step * 5:
            continue
        price, spread = _own_price(before, statistics.median(paid))
        rise = _rise_beside(newest, -newest.amount, since, step, price, debits, spread, cuts)
        if rise is not None and _purchases_beside_a_rise(cluster[-n:], since, step, price, debits, spread, cuts):
            return n, rise
    return None


def _own_price(members: Sequence[_TxRow], level: Fraction) -> tuple[Fraction, Fraction]:
    """A plan's own price and how far its payments stray from it, ``members`` oldest first: the cluster's
    ``level`` and the largest distance from it, or, where that strays more than a twentieth but the
    cluster holds its prices in runs (#2784), the newest price and the largest distance from it in its
    run. A run is three or more payments, each within a twentieth of the one before: a price change
    between runs, and at most one payment off by more than a twentieth from both neighbours while those
    two agree, leave the price fixed. A bill whose payments vary keeps its level."""
    paid = [abs(tx.amount) for tx in members if tx.amount is not None]
    spread = max((abs(amount - level) for amount in paid), default=Fraction(0))
    if spread * 20 <= level:
        return level, spread

    def off(amount: Fraction, other: Fraction) -> bool:
        return abs(amount - other) * 20 > other

    strays = [
        i for i in range(1, len(paid) - 1)
        if off(paid[i], paid[i - 1]) and off(paid[i], paid[i + 1]) and not off(paid[i + 1], paid[i - 1])
    ]
    runs: list[list[Fraction]] = []
    for i, amount in enumerate(paid):
        if i in strays:
            continue
        if runs and not off(amount, runs[-1][-1]):
            runs[-1].append(amount)
        else:
            runs.append([amount])
    if len(strays) <= 1 and runs and all(len(run) >= 3 for run in runs):
        newest = runs[-1][-1]
        return newest, max(abs(amount - newest) for amount in runs[-1])
    return level, spread


def _cadence_of(members: Sequence[_TxRow]) -> str | None:
    """The cadence the median interval fits, when the intervals are as steady as the detector asks."""
    return _cadence_of_steps(_interval_days([tx.booking_date for tx in members]))


def _cadence_of_steps(intervals: Sequence[int]) -> str | None:
    if not intervals:
        return None
    median = statistics.median(intervals)
    sample = _trim_extremes([float(days) for days in intervals])
    steady = len(sample) < 2 or (max(sample) - min(sample)) / median <= 1.0
    return _classify_cadence(median) if steady else None


def _missed_counted_out(intervals: list[int]) -> list[int]:
    """Each step with its missed cycles counted out (#2656): 31, 61, 30 is a bill that skipped a month."""
    shortest = min(intervals, default=1)
    return [round(days / max(round(days / shortest), 1)) for days in intervals]


def _cadence_past_a_miss(members: Sequence[_TxRow]) -> str | None:
    """`_cadence_of`, with a missed cycle counted out: the cadence of a bill among bills (#2656)."""
    return _cadence_of_steps(_missed_counted_out(_interval_days([tx.booking_date for tx in members])))


def _gaps_between(days: list[int]) -> list[int]:
    """The steps between sorted days of the month, around the month."""
    return [later - day for day, later in zip(days, days[1:], strict=False)] + [days[0] + 31 - days[-1]]


def _part_of_day(days: list[int], cuts: list[int]) -> dict[int, int]:
    """Each day's part, the days cut after the indices in ``cuts``, around the month."""
    part_of: dict[int, int] = {}
    part = 0
    for step in range(len(days)):
        i = (cuts[0] + 1 + step) % len(days)
        part_of[days[i]] = part
        if i in cuts:
            part += 1
    return part_of


class _DayReading(NamedTuple):
    """How one counterparty's debits read by their days of the month."""

    bills: list[list[_TxRow]]
    #: Each part keeps to one day, so an odd payment drops none of them at the amount check (#2656).
    days_decide: bool = False
    #: The group read whole beside its parts (#2656): the parts may set more aside, never less.
    as_one: list[_TxRow] | None = None
    #: The days' reading beside the bills by rank in the month (#2664), read as it always was.
    beside: _DayReading | None = None
    #: A plan of ``bills`` read once more with its new price off its step (`_new_prices_off_the_step`, #3071):
    #: the plan's index and its payments with that price's; the higher reading is set aside.
    again: tuple[tuple[int, list[_TxRow]], ...] = ()
    #: The indexes of ``bills`` whose plan took its new price off its step as a run (#3082): their bills are
    #: marked ``new_price_run``, as the plans read once more in ``again`` are.
    ran: frozenset[int] = frozenset()


def _by_day_of_month(members: list[_TxRow]) -> _DayReading:
    """One counterparty's debits as the bills they are (#2006), as 120 on the 20th and 300 on the
    28th: its days of the month cut ``_DAYS_APART`` apart, around the month, when each part has a
    calendar cadence. A booking a weekend moved counts on the day it paid (#2656).

    The 1st and the 25th step 24, 7, 24 days, which reads as monthly, so a monthly whole does not
    settle it (#2656). The months say what they can, counted so that the 25th and the 1st after it
    fall in one: a bill that pays once in each stays whole. A cut of the days as booked, where the
    whole has no cadence, stands as it always did. Any other cut keeps the whole beside its parts and
    `bills_due` answers the larger, because Safe to spend may set a bill aside twice but must not lose
    one. Where the whole has no cadence, one part must keep to a day of its own for that cut to stand,
    and the amount check is waived only for parts that each keep to one."""
    whole = _DayReading([members])
    seen = Counter(tx.booking_date.day for tx in members)
    cadence = _cadence_of(members)
    if len(seen) < 2 or cadence not in (None, "monthly"):
        return whole
    if cadence and len(set(_interval_days([tx.booking_date for tx in members]))) == 1:
        return whole  # A charge every 24 days walks over the month: one steady charge.
    paid_on = {
        booked: max(
            (day for day in seen if _paid_for(booked, day)),
            key=lambda day: (seen[day], day == booked.day),
        )
        for booked in {tx.booking_date for tx in members}
    }

    def on_one_day(bills: list[list[_TxRow]]) -> bool:
        return all(
            3 * max(Counter(paid_on[tx.booking_date] for tx in each).values()) >= 2 * len(each)
            for each in bills
        )

    # The days as booked: a day that bridges a gap once the moves count must not cost the split.
    booked_days = sorted(seen)
    booked_cuts = [i for i, gap in enumerate(_gaps_between(booked_days)) if gap >= _DAYS_APART]
    if cadence is None and len(booked_cuts) >= 2:
        booked_part = _part_of_day(booked_days, booked_cuts)
        as_booked = [
            [tx for tx in members if booked_part[tx.booking_date.day] == n] for n in range(len(booked_cuts))
        ]
        if all(_cadence_of(each) in _CADENCE_MONTHS for each in as_booked):
            return _DayReading(as_booked, days_decide=on_one_day(as_booked))
    days = sorted(set(paid_on.values()))
    if len(days) < 2:
        return whole
    gaps = _gaps_between(days)
    cuts = [i for i, gap in enumerate(gaps) if gap >= _DAYS_APART]
    # The 28th and the 1st lie closer than that, and only the months can say they are two bills.
    close = len(cuts) == 1
    if close:
        cuts.append(max((i for i in range(len(gaps)) if i != cuts[0]), key=gaps.__getitem__))
    if len(cuts) < 2:
        return whole
    part_of = _part_of_day(days, cuts)
    parts: list[list[_TxRow]] = [[] for _ in cuts]
    on_the_date: Counter[date] = Counter()
    for tx in members:
        # Two rows on one date, 28 February paying the 28th and the 30th, are one for each bill.
        booked = tx.booking_date
        bills = {part_of[day] for day in days if _paid_for(booked, day)}
        claimed = sorted(bills, key=lambda n: n != part_of[paid_on[booked]])
        parts[claimed[on_the_date[booked] % len(claimed)]].append(tx)
        on_the_date[booked] += 1
    each_steady = all(_cadence_of(each) in _CADENCE_MONTHS for each in parts)
    if not each_steady and not all(
        _cadence_of(each) in _CADENCE_MONTHS or _cadence_past_a_miss(each) in _CADENCE_MONTHS for each in parts
    ):
        return whole
    if cadence is None and not any(on_one_day([each]) for each in parts):
        return whole  # Fuel every 12 to 18 days at like amounts: no part keeps to a day of its own.
    if cadence is None and each_steady and not close:
        return _DayReading(parts, days_decide=on_one_day(parts), as_one=members)
    month_starts = days[(max(range(len(gaps)), key=gaps.__getitem__) + 1) % len(days)]

    def month_of(booked: date) -> int:
        due = _nearest(booked, paid_on[booked])
        return due.year * 12 + due.month - (paid_on[booked] < month_starts)

    months = [{month_of(tx.booking_date) for tx in each} for each in parts]
    if sum(map(len, months)) == len(set.union(*months)):
        return _DayReading([members], days_decide=each_steady and not close and on_one_day(parts))
    return _DayReading(parts, days_decide=on_one_day(parts), as_one=members)


#: How far one plan's price keeps from its lowest (#3060): a level of prices, which a plan's small rise
#: stays in. Prices further apart are another level.
_LEVEL_SPREAD = Fraction(6, 5)


def _by_price_level(members: list[_TxRow]) -> list[list[_TxRow]] | None:
    """`_price_levels`' plans, or None."""
    found = _price_levels(members)
    return None if found is None else found[0]


def _price_levels(members: list[_TxRow]) -> tuple[list[list[_TxRow]], frozenset[int]] | None:
    """A counterparty's debits as two or more plans side by side, each at a price and on a step of its
    own (#3060): 67.48 and 15.00 every four weeks to one IBAN walk over the month together, so their days
    cannot cut them, a month holds one, two or three of them, so no rank can, and read whole their prices
    fail the amount check: neither bill was found, and nothing was set aside.

    Only where the whole's prices spread past `_MAX_AMOUNT_DEVIATION`, and with the whole kept beside the
    plans (`_read_bills`): a bill the detector lets through whole at a wider spread is set aside as before,
    or the plans where they set more aside. The prices are cut into levels (sorted, a level keeps within
    ``_LEVEL_SPREAD`` of its lowest); a level of at least ``_MIN_OCCURRENCES`` debits on a calendar cadence
    is a plan. Any other debit (fewer at a price, or a level with no cadence of its own whose every debit
    joins a plan, #3071) is a plan's new price where each is higher and lands on its next step, else a
    one-off beside them (a purchase), set aside by no reading; where the plans were not read before #3071,
    only where that plan's price is at least as near its own as any other's (`_nearest_in_price`). A new price off the step is read by
    `_new_prices_off_the_step`. A newest payment in no plan leaves the plans read where it is a one-off
    (#3071), with the days' reading beside them; where it, or another payment in no plan after a plan's last,
    is on a plan's step or from two thirds of the price of the plan nearest its own up, or two of them are a
    plan's step apart at one level, it may be that plan's payment, and the days' reading stands, as it does where a plan's last payment may be a one-off
    (`_a_last_payment_in_doubt`; also beside a level with no cadence). Two plans must have run side by side: a rise that ends
    one price before the next starts is one plan, which the days read as before, and an old price beside
    two plans is a stopped part that sets nothing aside. With the whole beside them, telling apart only
    adds bills to set aside; the reader is asked whether they are one (#2991)."""
    if len(members) < 2 * _MIN_OCCURRENCES or any(tx.amount is None for tx in members):
        return None
    prices = _trim_extremes([abs(cast(Fraction, tx.amount)) for tx in members])
    middle = statistics.median(prices)
    if middle <= 0 or (max(prices) - min(prices)) / middle <= Fraction(_MAX_AMOUNT_DEVIATION):
        return None
    levels: list[list[_TxRow]] = []
    for tx in sorted(members, key=lambda tx: abs(cast(Fraction, tx.amount))):
        if levels and abs(cast(Fraction, tx.amount)) <= abs(cast(Fraction, levels[-1][0].amount)) * _LEVEL_SPREAD:
            levels[-1].append(tx)
        else:
            levels.append([tx])
    # A level with no calendar cadence is no plan of its own (#3071): a plan's new price paid three times
    # with a step another price took between them (50.00, then 75.00, 75.00, 61.00 and 75.00) left the
    # payee with no reading at all. Its payments may still join a plan, each as the plan's new price; where
    # one does not, the days' reading stands, as before.
    dated = [sorted(level, key=lambda tx: tx.booking_date) for level in levels]
    plans = [level for level in dated if len(level) >= _MIN_OCCURRENCES and _cadence_of(level) in _CADENCE_MONTHS]
    if len(plans) < 2:
        return None
    unsteady = [tx for level in dated if len(level) >= _MIN_OCCURRENCES and all(level is not plan for plan in plans) for tx in level]
    placed = {id(tx) for plan in plans for tx in plan}
    # A new price is a plan's when it lands on the plan's next step after its last payment (review of
    # #3060: a rise to 82.00 paid twice was taken for a one-off, and the plan judged stopped).
    steps = [statistics.median(_interval_days([tx.booking_date for tx in plan])) for plan in plans]
    rest = sorted((tx for tx in members if id(tx) not in placed), key=lambda tx: tx.booking_date)

    def join(nearest: bool) -> list[list[_TxRow]]:
        joined = [list(plan) for plan in plans]
        for tx in rest:
            off = [
                (abs((tx.booking_date - plan[-1].booking_date).days - step), n)
                for n, (plan, step) in enumerate(zip(joined, steps, strict=True))
                if plan[-1].booking_date < tx.booking_date
            ]
            near = min(off, default=None)
            # Only a price above the plan's: a lower one-off before its step is no rise, and taken for the
            # plan's price it would set the plan aside at too little (review of #3060).
            if (
                near is not None
                and near[0] <= _DAYS_APART
                and abs(cast(Fraction, tx.amount)) > min(abs(cast(Fraction, p.amount)) for p in joined[near[1]])
                and (not nearest or _nearest_in_price(abs(cast(Fraction, tx.amount)), near[1], joined, steps, tx, tie=True))
            ):
                joined[near[1]].append(tx)
        return joined

    joined = join(nearest=False)
    # Whether the plans are read only since #3071: before it, a level with no cadence, or the newest payment in
    # no plan, left the days' reading alone.
    fresh = bool(unsteady) or max(tx.booking_date for tx in members) > max(plan[-1].booking_date for plan in joined)
    if fresh:
        # Where the plans were not read before #3071 (a level with no cadence, or the newest payment in none), a
        # debit on a plan's step joins it only where that plan's price is at least as near the debit's as any
        # other plan's (review of #3071): 133.45 four days before a 5.15 plan's step, beside a plan at 65.50, was
        # read as the 5.15's new price and set aside on each of its steps. Where they were read, as before.
        joined = join(nearest=True)
    plans = joined
    # The plans that took a run of their new price off their step (#3082).
    ran: frozenset[int] = frozenset()
    if any(all(tx is not paid for plan in plans for paid in plan) for tx in unsteady):
        return None
    if fresh:
        # The plans read only since #3071 (a level with no cadence, or the newest payment in no plan). The days'
        # reading stays beside the plans, so they only add to what is set aside. A plan's last payment that may
        # be a one-off leaves the days' reading as it was (review of #3071).
        if _a_last_payment_in_doubt(plans, steps):
            return None
        if max(tx.booking_date for tx in members) > max(plan[-1].booking_date for plan in plans):
            # The newest payment in no plan (#3071). A new price off a plan's step is that plan's from its first
            # payment: the step it took was paid, and the plan read at its old price would set aside a step nobody
            # owes. The payments of a run that is no plan's, or does not yet say whose it is, stay in no plan, and
            # two of them a step apart leave the days' reading as it was (below).
            found = _new_prices_off_the_step(members, plans) or ()
            for n, run in found:
                plans[n].extend(run)
            ran = frozenset(n for n, _ in found)
        # A payment in no plan after a plan's last may be a plan's: on a plan's step (its payment at a lower
        # price, which a plan's reading would leave owed), or from two thirds of the price of the plan nearest
        # its own up (that plan's new price, a rise or a fall paid once off its step, which the plan's old price
        # would be set aside for on a step nobody owes: 55.00 eighteen days before a 67.48 plan's step). There
        # the days' reading stands, as before. Under two thirds of its nearest plan's price and off every step
        # it is a one-off, as a plan's payment is read from two thirds of its price up (`_CutReading`). Of the
        # plans that may still pay it (one that missed a whole step before it has stopped), else of all.
        in_plans = {id(tx) for plan in plans for tx in plan}
        since = min(plan[-1].booking_date for plan in plans)
        loose = sorted((tx for tx in members if tx.booking_date > since and id(tx) not in in_plans), key=lambda tx: tx.booking_date)
        # Two of them a plan's step apart at one level may be that plan's new price off its step (review of #3071:
        # 67.90 paid twice four weeks apart after a 106.04 plan's last, under two thirds of its price): read as
        # one-offs, the 106.04 was set aside on a step nobody owes. The days' reading stands, as before.
        if any(
            abs(cast(Fraction, b.amount)) <= abs(cast(Fraction, a.amount)) * _LEVEL_SPREAD
            and abs(cast(Fraction, a.amount)) <= abs(cast(Fraction, b.amount)) * _LEVEL_SPREAD
            and any(abs((b.booking_date - a.booking_date).days - step) <= _DAYS_APART for step in steps)
            for i, a in enumerate(loose)
            for b in loose[i + 1 :]
        ):
            return None
        for tx in loose:
            lows = [
                min(abs(cast(Fraction, p.amount)) for p in plan)
                for plan, step in zip(plans, steps, strict=True)
                if (tx.booking_date - plan[-1].booking_date).days <= 2 * step + _DAYS_APART
            ] or [min(abs(cast(Fraction, p.amount)) for p in plan) for plan in plans]
            paid = abs(cast(Fraction, tx.amount))
            if (paid <= 0 or min(lows) <= 0 or paid * 3 >= min(lows, key=lambda low: max(paid / low, low / paid)) * 2) or any(
                abs((tx.booking_date - plan[-1].booking_date).days - step) <= _DAYS_APART
                for plan, step in zip(plans, steps, strict=True)
            ):
                return None
    if not any(
        max(a[0].booking_date, b[0].booking_date) < min(a[-1].booking_date, b[-1].booking_date)
        for i, a in enumerate(plans)
        for b in plans[i + 1 :]
    ):
        return None
    return plans, ran


def _a_last_payment_in_doubt(plans: list[list[_TxRow]], steps: list[float]) -> bool:
    """Whether a plan's last payment may be a one-off rather than the plan's (review of #3071): off the plan's
    step (69.22 eleven days after a 62.02 plan's payment, in its price level), or a price the plan paid only
    then (a rise: 107.90 on a 66.53 plan's step, 149.97 on a 138.09 plan's; a fall: 33.28 after 34.61, set
    aside at 34.61 as a fall paid once is). Read as the plan's, its price was set aside on a step the plan
    does not take, or at a price it does not ask. Where the plans were not read before #3071 the bookings do
    not say which, and the days' reading stands, as before."""
    for plan, step in zip(plans, steps, strict=True):
        last, before = plan[-1], plan[-2]
        if abs((last.booking_date - before.booking_date).days - step) > _DAYS_APART:
            return True
        if last.amount != before.amount and all(tx.amount != last.amount for tx in plan[:-1]):
            return True
    return False


def _new_prices_off_the_step(
    members: list[_TxRow], plans: list[list[_TxRow]]
) -> tuple[tuple[int, list[_TxRow]], ...] | None:
    """Plans of `_by_price_level` whose new price started off the plan's step (#3071): each such plan's index
    and its payments at that price. A 67.48 plan rose to 82.00, paid ten days after its last 67.48 and again a
    step on: no 82.00 lands on the plan's step, so none joined it, and once the 67.48 had missed its step
    the payee's 82.00 was set aside nowhere. The new price is a run of at least three debits in no plan, a
    step apart (``_DAYS_APART``), at one level (``_LEVEL_SPREAD``), the first after the plan's last payment
    and before its next step is past, at a price nearer the plan's lowest than that of any other plan that
    may still pay it (one that missed a whole step before it has stopped; `_nearest_in_price`). A debit is in
    one run only. A run as near another plan's price, or nearer, is no plan's: it may be either's, the one's
    fall or the other's rise (20.00 between plans at 10.00 and 40.00), and read as either it sets aside a step
    the other reading says nobody owes (review of #3071). None where a run has two debits only: they do not
    yet say whose new price they are (round 7 of #3071), and the plans are read as before. One alone is a
    purchase, as before."""
    placed = {id(tx) for plan in plans for tx in plan}
    rest = sorted((tx for tx in members if id(tx) not in placed), key=lambda tx: tx.booking_date)
    steps = [statistics.median(_interval_days([tx.booking_date for tx in plan])) for plan in plans]
    # A debit is in one run only (review of #3071): 20.00 paid twice, as far from a 10.00 plan as from a 40.00
    # one, joined both, and the same payments were set aside twice.
    claimed: set[int] = set()
    runs: list[tuple[int, list[_TxRow]]] = []
    for n, step in enumerate(steps):
        for i, first in enumerate(rest):
            if id(first) in claimed or not 0 < (first.booking_date - plans[n][-1].booking_date).days <= step + _DAYS_APART:
                continue
            price = abs(cast(Fraction, first.amount))
            run = [first]
            for tx in rest[i + 1 :]:
                paid = abs(cast(Fraction, tx.amount))
                if (
                    id(tx) not in claimed
                    and paid <= price * _LEVEL_SPREAD
                    and price <= paid * _LEVEL_SPREAD
                    and abs((tx.booking_date - run[-1].booking_date).days - step) <= _DAYS_APART
                ):
                    run.append(tx)
            if len(run) < 2:
                continue
            if len(run) < 3:
                # Two payments a step apart do not say whose new price they are (round 7 of #3071): a monthly
                # plan's whose day a weekend, a holiday or a drift moved reads as a four-weekly plan's, and set
                # aside a bill nobody owes. From three payments on the run is read; with two, as before #3071.
                return None
            if not _nearest_in_price(price, n, plans, steps, first, tie=False):
                continue
            prices = [abs(cast(Fraction, tx.amount)) for tx in run]
            if max(prices) < min(abs(cast(Fraction, tx.amount)) for tx in plans[n]) and prices[-1] < max(prices[1:-1]) > prices[0]:
                # A fall that rose inside its run and fell again (review of #3082: 69.49, then 35.24, 41.67 and
                # 29.84) reads its newest payment as a cut beside a rise (#2784), and set aside the 41.67 as owed
                # and due where the payments call for 29.84. The days' reading stands, as before.
                return None
            if not _on_the_plans_days(run, n, plans, steps):
                # On days of its own (round 3 of #3071): 196.73 on 5 November and 5 December after 115.80 on the
                # 26th kept the plan's 26th, and 33.24 on 1 April and 1 May after 54.49 every four weeks its four
                # weeks, so a bill nobody owes was set aside before the new price's next day. The days' reading
                # stands, as before.
                return None
            runs.append((n, run))
            claimed |= {id(tx) for tx in run}
            break
    return tuple(runs)


def _on_the_plans_days(run: list[_TxRow], n: int, plans: list[list[_TxRow]], steps: list[float]) -> bool:
    """Whether a new price's run keeps plan ``n``'s days (round 3 of #3071): on a calendar cadence each payment is
    paid near the plan's usual day of the month (`_usual_day`, within ``_DAYS_APART``); every four weeks each gap
    of the run is nearer 28 days than the calendar month it spans, and no plan on a calendar cadence that may
    still pay the run is beside it. Other steps keep no day to hold."""
    plan, step = plans[n], steps[n]
    if round(step) == _FOUR_WEEKS_DAYS:
        # A run a month apart is a monthly plan's, whatever moved its day (a weekend, 1 May, a day's drift), and
        # 28 days across February fits both (reviews of rounds 3 and 4 of #3071). Beside a monthly plan that may
        # still pay it, two payments a step apart cannot say whose they are: 33.24 on Monday 3 August and Tuesday
        # 1 September beside 20.12 on the 16th joined a 54.49 four-weekly plan (review of round 5). Read as the
        # four-weekly plan's, a bill nobody owes was set aside on its next four-weekly step, and the monthly
        # plan's old price on its days. In both, the days' reading stands, as before.
        first = run[0].booking_date

        def calendar_rival(k: int) -> bool:
            before = [tx.booking_date for tx in plans[k] if tx.booking_date < first]
            return (
                k != n
                and round(steps[k]) != _FOUR_WEEKS_DAYS
                and _classify_cadence(steps[k]) in _CADENCE_MONTHS
                and bool(before)
                and (first - max(before)).days <= 2 * steps[k] + _DAYS_APART
            )

        return not any(calendar_rival(k) for k in range(len(plans))) and all(
            abs((b.booking_date - a.booking_date).days - _FOUR_WEEKS_DAYS)
            < abs((b.booking_date - a.booking_date).days - (_months_on(a.booking_date, 1, a.booking_date.day) - a.booking_date).days)
            for a, b in zip(run, run[1:], strict=False)
        )
    if _classify_cadence(step) not in _CADENCE_MONTHS:
        return True
    day = _usual_day([tx.booking_date for tx in plan])
    return all(abs((tx.booking_date - _nearest(tx.booking_date, day)).days) <= _DAYS_APART for tx in run)


def _nearest_in_price(
    price: Fraction, n: int, plans: list[list[_TxRow]], steps: list[float], tx: _TxRow, *, tie: bool
) -> bool:
    """Whether plan ``n``'s lowest price is nearer ``price``, by ratio, than that of every other plan that may
    still pay ``tx`` (with ``tie``, at least as near): one paid before it that has not missed a whole step by
    then, whether or not it paid again after it (#3071)."""
    lows = [min(abs(cast(Fraction, p.amount)) for p in plan) for plan in plans]
    if price <= 0 or min(lows) <= 0:
        return False

    def apart(low: Fraction) -> Fraction:
        return max(price / low, low / price)

    def pays(plan: list[_TxRow], step: float) -> bool:
        before = [p.booking_date for p in plan if p.booking_date < tx.booking_date]
        return bool(before) and (tx.booking_date - max(before)).days <= 2 * step + _DAYS_APART

    return all(
        apart(low) > apart(lows[n]) or (tie and apart(low) == apart(lows[n]))
        for k, (plan, step, low) in enumerate(zip(plans, steps, lows, strict=True))
        if k != n and pays(plan, step)
    )


def _read_bills(members: list[_TxRow]) -> _DayReading:
    """`_by_day_of_month`'s reading, or the bills by rank in the month with it ``beside`` them (#2664).
    Where neither tells bills apart, plans side by side at prices of their own (`_by_price_level`, #3060)."""
    reading = _by_day_of_month(members)
    bills = _by_rank_in_month(members)
    # Not where the days kept one bill to its day (`days_decide`, #2656): that whole is waived through the
    # amount check, which no reading beside it may take away (review of #3060).
    if bills is None and len(reading.bills) == 1 and reading.as_one is None and not reading.days_decide:
        levels = _price_levels(members)
        if levels is not None:
            plans, ran = levels
            # The whole beside them (review of #3060): a bill the amount check lets through whole at a
            # wider spread (energy, a subscription's name) is still due as before, and `bills_due`
            # answers the larger; a whole that fails the check is cut from as always (`whole_failed`).
            # A plan whose new price started off its step, beside its newest payment's plan, is read both
            # ways (#3071): the bookings do not say whether the plan moved or a second plan began beside it,
            # and the higher reading is set aside (`_higher_reading`, `_CutReading.rival`). A run that may be
            # another plan's too is no plan's: the plans are read as before (review of #3071). Read only since
            # #3071, the plans hold their runs already (`_price_levels`), and no reading before stands for the
            # plan's old price (round 3 of #3071): there no run is left to read.
            found = _new_prices_off_the_step(members, plans) or ()
            again = tuple((n, [*plans[n], *run]) for n, run in found)
            return _DayReading(plans, as_one=members, again=again, ran=ran)
    if bills is None or ({tuple(map(id, bill)) for bill in bills} == {
        tuple(map(id, sorted(bill, key=lambda tx: tx.booking_date))) for bill in reading.bills
    }):
        return reading
    return _DayReading(bills, beside=reading)


def _paid_days(booked: date) -> set[int]:
    return {day for day in range(1, 32) if _paid_for(booked, day)}


def _by_rank_in_month(members: list[_TxRow]) -> list[list[_TxRow]] | None:
    """A counterparty's debits as the bills each month holds the same number of, two or more (#2664):
    each month's first, second and so on, by amount, else by day. None unless every month holds a debit,
    none more, and each bill reads monthly on one day of the month or moved once (not a shop)."""
    if len(members) < 6 or any(tx.amount is None for tx in members):
        return None
    days = sorted({tx.booking_date.day for tx in members})
    gaps = _gaps_between(days)
    widest = sorted(range(len(gaps)), key=lambda i: -gaps[i])
    for i in [n for n in widest if gaps[n] > 1] or widest[:1]:
        bills = _ranked_from(members, days[(i + 1) % len(days)])
        if bills is not None:
            return bills
    return None


def _ranked_from(members: list[_TxRow], starts: int) -> list[list[_TxRow]] | None:
    """`_by_rank_in_month` with each month starting on day ``starts``."""
    by_month: dict[int, list[_TxRow]] = defaultdict(list)
    for tx in members:
        booked = tx.booking_date
        by_month[booked.year * 12 + booked.month - (booked.day < starts)].append(tx)
    count = max(map(len, by_month.values()))
    full = sorted(month for month, rows in by_month.items() if len(rows) == count)
    first, last = min(by_month), max(by_month)
    if count < 2 or len(full) < 3 or len(by_month) != last - first + 1 or len(full) != full[-1] - full[0] + 1:
        return None

    def paid(tx: _TxRow) -> Fraction:
        return abs(tx.amount or Fraction(0))

    def place(tx: _TxRow) -> int:
        return (tx.booking_date.day - starts) % 31

    # Amounts part two bills where every month's n-th smallest is below every month's next.
    ranked = [sorted(by_month[month], key=lambda tx: (paid(tx), tx.booking_date)) for month in full]
    tier = [0]
    for n in range(count - 1):
        apart = max(paid(rows[n]) for rows in ranked) < min(paid(rows[n + 1]) for rows in ranked)
        tier.append(tier[-1] + apart)
    ranked = [
        [tx for _n, tx in sorted(enumerate(rows), key=lambda ranked: (tier[ranked[0]], ranked[1].booking_date))]
        for rows in ranked
    ]
    bills: list[list[_TxRow]] = [[rows[n] for rows in ranked] for n in range(count)]
    within = {
        t: (min(paid(tx) for n in range(count) if tier[n] == t for tx in bills[n]),
            max(paid(tx) for n in range(count) if tier[n] == t for tx in bills[n]))
        for t in set(tier)
    }
    centres = [Fraction(statistics.median(place(tx) for tx in bill)) for bill in bills]
    for month in set(by_month) - set(full):
        free = list(range(count))
        for tx in sorted(by_month[month], key=lambda tx: tx.booking_date):

            def distance(n: int, tx: _TxRow = tx) -> tuple[Fraction, Fraction]:
                low, high = within[tier[n]]
                return max(low - paid(tx), paid(tx) - high, Fraction(0)), abs(place(tx) - centres[n])

            nearest = min(free, key=distance)
            free.remove(nearest)
            bills[nearest].append(tx)
    for bill in bills:
        bill.sort(key=lambda tx: tx.booking_date)
        runs, on = 0, set[int]()
        for tx in bill:
            here = _paid_days(tx.booking_date)
            if not on & here:
                runs += 1
            on = on & here or here
        if _cadence_of(bill) not in _CADENCE_MONTHS or runs > 2:
            return None
    return bills


_Measure = TypeVar("_Measure", float, Fraction)


def _trim_extremes(values: Sequence[_Measure]) -> list[_Measure]:
    """Drop one low/high outlier when we have enough observations."""
    if len(values) < 5:
        return list(values)
    ordered = sorted(values)
    return ordered[1:-1]


def _figure(value: Fraction, base: str) -> Money:
    """An exact amount of the base as its figure: rounded once, a half away from zero, by the money
    core (#1849)."""
    return divide(Unrounded(Decimal(value.numerator), base), value.denominator)


def _clean_display_label(value: str | None) -> str:
    if not value:
        return ""

    from app.services.merchant_lookup import strip_payment_metadata

    cleaned = strip_payment_metadata(value)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,-;")
    return cleaned


def _derive_display_label(tx: _TxRow, fallback: str) -> str:
    name_label = _clean_display_label(tx.counterparty_name)
    description_label = _clean_display_label(tx.description)

    if name_label:
        name_normalized = normalize_name(name_label)
        description_word_count = len(re.findall(r"[A-Za-z0-9]+", description_label))
        if (
            description_label
            and name_normalized in _GENERIC_COUNTERPARTY_LABELS
            and description_word_count >= 2
        ):
            return description_label
        return name_label

    if description_label:
        return description_label
    if tx.counterparty_iban:
        return tx.counterparty_iban
    return fallback

# ── Process-level result cache (keyed by database, date, window and scope; good until a write) ─
# Avoids re-running the full 400-day table scan on every /forecast request. An entry is filed under
# the database's write stamp (#2827, F2) and is good until the next write, however long the reader
# was away; only a database the stamp cannot watch keeps the 10-minute clock.
_RECURRING_CACHE_TTL_SECONDS = 600


#: The statuses a reader gives a subscription that charges nothing more (#2825, TIME-3). A pending
#: cancellation still charges until its contract ends, so it is not one of them.
STOPPED_STATUSES = frozenset({"paused", "canceled"})


async def stopped_by_reader(
    session: AsyncSession, groups: Sequence[RecurringExpenseGroup]
) -> set[tuple[str, str]]:
    """The keys of the bills among ``groups`` whose reader said they stopped: paused or canceled.

    A STOPPED BILL IS NOT DUE (#2825, TIME-3). The subscription drawer lets the reader say a charge
    was canceled or paused, and every place that sets a bill aside or announces it (``bills_due``'s
    readers, the upcoming-bill alert) kept counting it until detection saw a whole cadence missed:
    a month of a monthly plan, a year of a yearly one. The reader's word holds until the bank books
    the charge again after it was given (the profile's ``updated_at``, which only a change of status
    moves while the bill is stopped, `keep_the_stop_stamp`): a cancellation that did not take, or a
    pause that ended, is a bill again, as the bank says, without a second edit.
    """
    rows = (
        await session.execute(
            select(
                SubscriptionProfile.key_kind, SubscriptionProfile.key_value, SubscriptionProfile.updated_at
            ).where(SubscriptionProfile.status.in_(STOPPED_STATUSES))
        )
    ).all()
    # The local day the reader said it, as booking dates are local (`updated_at` is naive UTC).
    said = {(kind, value): local_date_of(saved) for kind, value, saved in rows}
    return {
        (g.key_kind, g.key_value)
        for g in groups
        # A bill read two ways (`_higher_reading`) was booked again when either reading's last payment was.
        if (on := said.get((g.key_kind, g.key_value))) is not None
        and _latest_payment(g) <= on
    }


def _latest_payment(group: RecurringExpenseGroup) -> date:
    """A bill's last payment; of a bill read two ways (#2784), the later of its two readings'."""
    if group.read_both_ways and group.as_one is not None:
        return max(group.last_date, group.as_one.last_date)
    return group.last_date


def keep_the_stop_stamp(profile: SubscriptionProfile, *, status_before: str, stamp: datetime) -> None:
    """While a profile stays paused or canceled, a write that leaves its status alone keeps its
    ``updated_at`` (#2825, TIME-3): the stamp is then the day the reader stopped the bill, which
    ``stopped_by_reader`` weighs a later charge against. A notice period typed in, or a cycle the
    sync fills in, moved it past a charge that had brought the bill back, and hid it again."""
    if profile.status == status_before and profile.status in STOPPED_STATUSES:
        profile.updated_at = stamp
        flag_modified(profile, "updated_at")


def projected_bill(group: RecurringExpenseGroup, *, has_profile: bool) -> Money | None:
    """What a recurring bill still due this month is expected to cost, in the base, or None.

    ONE RULE FOR THE TWO PLACES THAT SAY IT (#1334): the Safe-to-spend card's "upcoming bills" and
    the copilot's answer to "which bills are still coming". The copilot used the average while the
    card used the last amount when it rose or when the reader keeps a profile for the charge, so
    the same bill had two prices on two surfaces. None when the amount could not be converted: a
    bill the reader still owes is withheld, never counted as zero. The last amount also where a plan's new
    price is a run off its step (`_a_new_price`, #3082): the average set aside a price the plan no longer asks.
    """
    figures = group.figures
    if figures is None:
        return None
    if group.pays_a_loan:
        # An extra repayment is no new price (#2826, APP-6): the instalment is the typical amount,
        # unless a new instalment took the last one's place (a rate reset, #2859, item 4).
        return figures.last if group.instalment_rose else figures.average
    # Months collected at once are no new price (#2784): the plan's own last payment stands for the last.
    paid = figures.last if group.paid_through is None else group.plan_paid
    if paid is None:
        return figures.average
    last = to_minor(paid)
    if last > 0 and (has_profile or last > to_minor(figures.average) or _a_new_price(group)):
        return paid
    return figures.average


def _a_new_price(group: RecurringExpenseGroup) -> bool:
    """Whether the plan's newest payment is its price where it fell (#3082): its new price is a run off its step
    (``new_price_run``), which is no partial payment or discount. The average set aside the old price for each
    step of the run's (45.00, 38.00 and 52.00 after 67.48, set aside at 67.48 a step)."""
    # After months collected at once the last payment is the catch-up's, no price of the plan's (#2784).
    return group.new_price_run and group.paid_through is None


def bills_due(
    group: RecurringExpenseGroup,
    *,
    today: date,
    until: date,
    has_profile: bool = False,
    counts: Callable[[RecurringExpenseGroup], bool] | None = None,
) -> list[tuple[RecurringExpenseGroup, date]]:
    """Each payment a detected bill has still to make on or before ``until``: the bill and its day.

    ONE ANSWER FOR EVERY PLACE THAT SETS A BILL ASIDE (#1608): the Safe-to-spend card's bills, the
    forecast's upcoming list and its fixed costs, an envelope's planned charges and the copilot's
    bills. EACH DAY (#2006), as ``recurring_income.paydays_until`` counts a pay's: a bill every
    Monday is due four times in a month with four Mondays to come, where one answer per bill set 50
    aside for 200. A group of ``parts`` answers for each part, or as the whole it read before the
    parts (``as_one``, #2656; beside bills by rank, the days' reading, #2664) when that sets more
    aside at the price the reader will see, which ``has_profile`` says as it says to `projected_bill`,
    over the bills that reader goes on to count, which ``counts`` says: a reader that drops a part after this answer would lose the whole with it.

    A booking that matches the bill becomes ``last_date`` and moves ``next_expected_date`` a cadence
    on, so a predicted day that has come means nothing has booked since: the bill is still owed, for
    less than one ``due - last_date`` past its day (``paid_through`` for ``last_date`` after months
    collected at once, #2784). A charge that missed a whole cadence is taken to
    have stopped; ``is_active`` drops it a day later at the earliest.

    Bills the reader called one (``duplicate == "same"``, #2991) answer as the one bill, or the whole
    read as one, that sets the most aside: never two of them. Until the reader says, each is set aside.
    """
    if group.duplicate == "same" and len(bills_told_apart(group)) > 1:
        readings = (*bills_told_apart(group), *(bills_told_apart(group.as_one) if group.as_one else ()))
        return max(
            (bills_due(bill, today=today, until=until, has_profile=has_profile, counts=counts) for bill in readings),
            key=lambda due: _set_aside(due, has_profile=has_profile, counts=counts),
        )
    if group.parts:
        due_parts = sorted(
            (due for part in group.parts for due in bills_due(part, today=today, until=until)),
            key=lambda due: due[1],
        )
        if group.as_one is None:
            return due_parts
        return max(
            due_parts,
            bills_due(group.as_one, today=today, until=until, has_profile=has_profile, counts=counts),
            key=lambda due: _set_aside(due, has_profile=has_profile, counts=counts),
        )
    day = group.next_expected_date
    if day is None:
        return []
    paid = group.paid_through or group.last_date
    step = (day - paid).days
    months, usual = _CADENCE_MONTHS.get(group.cadence), group.usual_day
    # However long the month, a bill stays owed up to its next day (#2656).
    owed_to_its_next = months and usual and today <= _months_on(day, months, usual)
    if step <= 0 or ((today - day).days >= step and not owed_to_its_next):
        return []
    due: list[tuple[RecurringExpenseGroup, date]] = []
    while day <= until:
        due.append((group, day))
        day = _months_on(day, months, usual) if months and usual else day + timedelta(days=step)
    if group.every_days:
        # A charge every 24 days lands twice in a month its calendar reading sees once (#2656).
        steps = range(1, (until - paid).days // group.every_days + 1)
        return max(due, [(group, paid + timedelta(days=group.every_days * n)) for n in steps], key=len)
    return due


#: How far a debit dated ahead may lie from the day of the bill it pays (#2826, APP-7): the days a
#: bank's pending row and its booking may lie apart (`same_booking.PENDING_WINDOW_DAYS`), which
#: holds a weekend and a holiday beside it.
PAID_AHEAD_DAYS = 5


def without_paid_ahead(
    due: list[tuple[RecurringExpenseGroup, date]],
    paid: Sequence[tuple[tuple[str, str], date, str | None, int | None]],
    *,
    has_profile: bool,
    base: str,
) -> list[tuple[RecurringExpenseGroup, date]]:
    """``due`` without the days a debit dated ahead has already paid (#2826, APP-7). ``paid`` holds
    (bill key, day, currency, minor units) of each debit dated ahead that the buffer has already
    lost (`buffer.debits_paid_ahead`). Each pays ONE day: the due day of a bill under its key, of its
    price within the drift a pending amount may book at (a fifth, `same_booking`), nearest its own
    day (of two as near, the one nearest its amount) and no more than `PAID_AHEAD_DAYS` from it. A
    debit in another currency than the base, or a bill whose price is withheld, pays nothing. Nothing else about the bill moves: its next day,
    its last payment and its other days stay as the detector read them, so next month's rent typed
    today pays no bill of this month. ``due`` is one group's (the detector gives each key one
    group), so a debit counts once in each reading of it and the reader keeps one reading."""
    from app.services.same_booking import PENDING_DRIFT_SHARE

    left = list(due)
    for key, day, currency, minor in paid:
        if minor is None or (currency or base).upper() != base.upper():
            continue
        near = []
        for i, (bill, on) in enumerate(left):
            price = projected_bill(bill, has_profile=has_profile)
            if (
                (bill.key_kind, bill.key_value) == key
                and abs((on - day).days) <= PAID_AHEAD_DAYS
                and price is not None
                and abs(to_minor(price) - abs(minor)) <= PENDING_DRIFT_SHARE * abs(minor)
            ):
                # Two days as near: the one of its own amount (review of APP-7: a pending 100 on
                # the 11th between a 115 on the 10th and a 100 on the 12th pays the 100).
                near.append((abs((on - day).days), abs(to_minor(price) - abs(minor)), on, i))
        if near:
            del left[min(near)[3]]
    return left


def as_the_days_read(group: RecurringExpenseGroup) -> RecurringExpenseGroup | None:
    """The group as the days of the month read it, before any bills by rank (#2664), or None."""
    return group.as_one if group.ranked else group


def monthly_as_read_whole(group: RecurringExpenseGroup) -> tuple[RecurringExpenseGroup, ...]:
    """The bills of a group whose monthly figures say what its reader pays anyway (#2656): the whole
    where the days cannot tell, else what passed the amount check. A bill counted twice, a wild amount
    the waiver let in or a bill only the cut found is no fixed cost to take out of what else is spent."""
    if group.whole_failed:
        return ()
    if group.as_one is not None and not group.read_both_ways:
        # The days' reading kept beside the bills by rank answers as it did (#2664). A bill read two ways
        # (#2784) answers as its part, the reading that sets more aside.
        return monthly_as_read_whole(group.as_one)
    return tuple(bill for bill in group.parts or (group,) if not bill.amount_waived)


def _set_aside(
    due: list[tuple[RecurringExpenseGroup, date]],
    *,
    has_profile: bool,
    counts: Callable[[RecurringExpenseGroup], bool] | None,
) -> tuple[bool, int]:
    """What one reading of a bill sets aside for its reader (#2656); a withheld amount outweighs any figure."""
    amounts = [
        projected_bill(bill, has_profile=has_profile)
        for bill, _day in due
        if counts is None or counts(bill)
    ]
    return (None in amounts, sum(to_minor(amount) for amount in amounts if amount is not None))


def _together(
    parts: list[RecurringExpenseGroup], as_one: RecurringExpenseGroup | None = None
) -> RecurringExpenseGroup:
    """The parts `_by_day_of_month` told apart as the one group its key names (#2006): their whole
    history, and the cost, cadence and next day of the parts still running. With no part running the
    whole they were cut from (#2656) is all that is left to answer for. Name, category and the
    subscription and fixed-cost flags stay the whole's, or else those of the parts that passed the
    amount check, which a card's payee is matched on. With no whole that passed and every part waived
    they are a waived part's, and that group makes no profile. A waived part adds to the figures and
    keeps the group active; flags can be a stopped part's, so they alone do not say to make a profile."""
    ordered = sorted(parts, key=lambda part: part.last_date)
    if as_one is not None and not any(p.is_active for p in ordered):
        return as_one
    live = [p for p in ordered if p.is_active] or ordered
    passed = [p for p in ordered if not p.amount_waived] or ordered
    judged = [p for p in passed if p.is_active] or passed
    known = [p.figures for p in live if p.figures is not None]
    ago = [
        f.monthly_equivalent_year_ago for f in known if f.monthly_equivalent_year_ago is not None
    ]

    def total(amounts: list[Money]) -> Money:
        return sum(amounts[1:], amounts[0])

    figures = (
        None
        if len(known) < len(live)
        else ExpenseFigures(
            average=total([f.average for f in known]),
            last=total([f.last for f in known]),
            monthly_equivalent=total([f.monthly_equivalent for f in known]),
            annual_cost=total([f.annual_cost for f in known]),
            monthly_equivalent_year_ago=None if len(ago) < len(known) else total(ago),
        )
    )
    fixed = as_one.is_fixed_cost if as_one else any(p.is_fixed_cost for p in judged)
    subscription = as_one.is_subscription if as_one else not fixed and any(p.is_subscription for p in judged)
    return replace(
        as_one or passed[-1],
        cadence=min((p.cadence for p in live), key=_CADENCE_MONTHS.__getitem__),
        occurrences=sum(p.occurrences for p in ordered),
        first_date=min(p.first_date for p in ordered),
        next_expected_date=min(
            (p.next_expected_date for p in live if p.next_expected_date), default=None
        ),
        is_active=any(p.is_active for p in ordered),
        amount_trend=None,
        confidence=min(p.confidence for p in live),
        is_subscription=subscription,
        is_fixed_cost=fixed,
        unconvertible_currency=next(
            (p.unconvertible_currency for p in live if p.unconvertible_currency), None
        ),
        payments=tuple(sorted((pay for p in ordered for pay in p.payments), key=lambda pay: pay[0])),
        figures=figures,
        usual_day=None,
        parts=tuple(live),
        as_one=as_one,
        read_both_ways=False,
        off_step=False,
        new_price_run=False,
    )


@dataclass
class _CacheEntry:
    result: list[RecurringExpenseGroup]
    expires_at: datetime
    #: The quotes and the coins' prices it was priced at: other rates are another answer (#1999).
    rates: tuple[Mapping[str, Decimal], Mapping[str, Decimal]]
    #: The write stamp it was worked out under (#2827, F2); None where the database is not watched.
    stamp: write_stamp.Stamp | None = None


#: Keyed on the SCOPE as well as the window: a report that excludes the business account would
#: otherwise answer from an entry computed over every account. And on the DATABASE and its base: a
#: process that read two ledgers answered the second from the first (#1849). An entry priced
#: at rates since refreshed is not served (#1999).
_recurring_cache: dict[tuple[int, str, str, date, int, str], _CacheEntry] = {}


#: The reader's own reading of a loan's payments (#2953, #2962), a reader preference: a JSON object of
#: transaction id to ``"instalment"`` or ``"extra"``.
LOAN_PAYMENT_MARKS_KEY = "loans.payment-marks"
LOAN_PAYMENT_MARKS = ("instalment", "extra")


async def loan_payment_marks(session: AsyncSession) -> dict[str, str]:
    """The reader's marks on loan payments, transaction id to mark; anything else in the value is no mark."""
    from app.models.reader_preference import ReaderPreference

    raw = await session.scalar(select(ReaderPreference.value).where(ReaderPreference.key == LOAN_PAYMENT_MARKS_KEY))
    try:
        parsed = json.loads(raw) if raw else {}
    except (ValueError, RecursionError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {tx_id: mark for tx_id, mark in parsed.items() if isinstance(tx_id, str) and mark in LOAN_PAYMENT_MARKS}


DUPLICATE_CHOICES_KEY = "recurring.duplicate-choices"
DUPLICATE_CHOICES: tuple[DuplicateState, ...] = ("same", "separate")


def bills_told_apart(group: RecurringExpenseGroup) -> tuple[RecurringExpenseGroup, ...]:
    """The bills a group adds up under its one payee (#2991): its parts' own bills, else the group. A bill
    read two ways (#2784) is one bill."""
    if not group.parts or group.read_both_ways:
        return (group,)
    return tuple(bill for part in group.parts for bill in bills_told_apart(part))


def bills_set_aside(group: RecurringExpenseGroup) -> int:
    """How many bills a group is under its payee (#3060): one once the reader called its bills one
    (``duplicate == "same"``, #2991), else one per part (#2006), and one without parts. A card's payments
    to its issuer are counted against it."""
    if group.duplicate == "same" and len(bills_told_apart(group)) > 1:
        return 1
    return max(1, len(group.parts))


def duplicate_streams(group: RecurringExpenseGroup) -> str:
    """What the reader's answer about a group's bills answers for (#2991): each bill's cadence, day, step,
    mandate and price in minor units ("-" when withheld), sorted. A bill that comes or goes, or a price that
    moves, changes it, so an answer about other bills is asked again (review of #2991: a walking plan's
    bills have no day and no step, and a new plan to the payee left the shape alone)."""

    def price(bill: RecurringExpenseGroup) -> str:
        amount = projected_bill(bill, has_profile=False)
        return "-" if amount is None else str(to_minor(amount))

    return ",".join(
        sorted(
            f"{bill.cadence}:{bill.usual_day or 0}:{bill.every_days or 0}:{bill.mandate_ref or ''}:{price(bill)}"
            for bill in bills_told_apart(group)
        )
    )


async def duplicate_choices(session: AsyncSession) -> dict[tuple[str, str], tuple[str, DuplicateState, date]]:
    """The reader's answers about bills told apart under one payee (#2991): (key_kind, key_value) to
    (the bills it answered for, ``"same"`` or ``"separate"``, the day it was given). Anything else in the
    value is no answer."""
    from app.models.reader_preference import ReaderPreference

    raw = await session.scalar(select(ReaderPreference.value).where(ReaderPreference.key == DUPLICATE_CHOICES_KEY))
    try:
        parsed = json.loads(raw) if raw else []
    except (ValueError, RecursionError):
        return {}
    if not isinstance(parsed, list):
        return {}
    answers: dict[tuple[str, str], tuple[str, DuplicateState, date]] = {}
    for entry in parsed:
        if isinstance(entry, list) and len(entry) == 5 and all(isinstance(part, str) for part in entry):
            choice = next((known for known in DUPLICATE_CHOICES if known == entry[3]), None)
            try:
                given = date.fromisoformat(entry[4])
            except ValueError:
                continue
            if choice is not None:
                answers[(entry[0], entry[1])] = (entry[2], choice, given)
    return answers


#: The fewest days one plan of a cadence lets pass between two payments (#2991): four weeks for a month,
#: so a plan every four weeks that the days read as monthly still fits.
_ONE_PLAN_STEP_DAYS: dict[str, int] = {"weekly": 7, "monthly": 28, "quarterly": 84, "yearly": 336}


def _merged_plan_step(bills: Sequence[RecurringExpenseGroup]) -> int | None:
    """The step in days of the plan bills called one are set aside as (#3060): `bills_due` sets aside the
    one reading that sets the most, at the dearest bill's days and price, so the dearest bill's cadence;
    of two as dear, and where a price is withheld, the longest cadence of them. Never shorter than the
    shortest cadence, which it replaced (review of #2991: a weekly bill beside a monthly one let a step a
    week pass, so the count said almost nothing): a longer step lets fewer payments pass, and an answer
    that no longer holds sets every bill aside. None for a cadence it does not know."""
    steps = [_ONE_PLAN_STEP_DAYS.get(bill.cadence) for bill in bills]
    if not steps or None in steps:
        return None
    prices = [projected_bill(bill, has_profile=False) for bill in bills]
    known = [to_minor(price) for price in prices if price is not None]
    dearest = max(known) if len(known) == len(prices) else None
    return max(
        cast(int, step)
        for step, price in zip(steps, prices, strict=True)
        if dearest is None or (price is not None and to_minor(price) == dearest)
    )


def _one_plan_since(group: RecurringExpenseGroup, bills: Sequence[RecurringExpenseGroup], since: date) -> bool:
    """Whether the payee's payments since ``since`` are as many as one plan can make (#2991): no more
    than one per step of the plan they were called (`_merged_plan_step`, #3060), and one more. More than
    that is a bill the reader was not asked about, which the detector may read into a bill the answer was
    about (review of #2991: a second plan's 15.99 joined the 29.99 bill, and its shape and price stayed).
    A cadence it does not know holds no answer."""
    step = _merged_plan_step(bills)
    if step is None:
        return False
    paid = sum(1 for booked, _amount in group.payments if booked > since)
    return paid <= (max(group.last_date, since) - since).days // step + 1


def with_duplicate_choice(
    group: RecurringExpenseGroup, choices: dict[tuple[str, str], tuple[str, DuplicateState, date]]
) -> RecurringExpenseGroup:
    """The group with the reader's answer about its bills (#2991), or ``"suspected"`` while there is none
    for the bills it has now: none was given, it was about other bills, a bill's first payment in the
    reading came after the answer (a bill the reader was not asked about; a reading whose oldest payment
    slid past the answer asks again too), or more payments came since than one plan makes. Bills called one carry it into the whole read as one too,
    which Safe to spend weighs beside them (#2664)."""
    bills = bills_told_apart(group)
    if len(bills) < 2:
        return group
    answer = choices.get((group.key_kind, group.key_value))
    holds = (
        answer is not None
        and answer[0] == duplicate_streams(group)
        and all(bill.first_date <= answer[2] for bill in bills)
        and _one_plan_since(group, bills, answer[2])
    )
    state: DuplicateState = answer[1] if holds and answer is not None else "suspected"

    def marked(read: RecurringExpenseGroup) -> RecurringExpenseGroup:
        as_one = read.as_one
        if state == "same" and as_one is not None and len(bills_told_apart(as_one)) > 1:
            as_one = marked(as_one)
        return replace(read, duplicate=state, as_one=as_one)

    return marked(group)


def invalidate_recurring_cache() -> None:
    """Clear the recurring-expense result cache: after a sync or an import, and after an account
    is hidden or restored (#1621)."""
    _recurring_cache.clear()

async def tab_overrides(db: AsyncSession) -> dict[tuple[str, str], str]:
    """The reader's own tab choices, keyed like a group: (key_kind, key_value) -> tab."""
    from app.models.recurring_tab_override import RecurringTabOverride

    rows = (await db.execute(select(RecurringTabOverride))).scalars().all()
    return {(row.key_kind, row.key_value): row.tab for row in rows}


def effective_tab(group: object, overrides: dict[tuple[str, str], str]) -> str:
    """The tab a recurring group is filed under: ``"subscriptions"`` or ``"fixed"`` (#1338).

    ONE RULE FOR EVERY READER, the subscriptions card's: the reader's own choice first, then the
    detector's fixed-cost flag, then its subscription flag, and what is neither is a fixed cost. The
    card applied it; the report and the copilot read the two flags alone, so a group the reader had
    moved kept its old family there, and a group with neither flag was in no family at all.
    """
    chosen = overrides.get((getattr(group, "key_kind", ""), getattr(group, "key_value", "")))
    if chosen in ("subscriptions", "fixed"):
        return chosen
    if getattr(group, "is_fixed_cost", False):
        return "fixed"
    if getattr(group, "is_subscription", False):
        return "subscriptions"
    return "fixed"


async def detect_recurring_expenses(
    session: AsyncSession,
    *,
    lookback_days: int = 400,
    reference: date | None = None,
    active_only: bool = False,
    scope_conditions: Sequence[Any] = (),
    scope_key: str = "",
    every_account: bool = False,
    loan_payments: bool = False,
) -> list[RecurringExpenseGroup]:
    """Detect recurring expenses and return a sorted list of groups.

    ``lookback_days`` sets the analysis window (default ~13 months so annual
    subscriptions appear at least once). Result is sorted by monthly equivalent
    (most expensive first). ``active_only`` drops groups whose last payment is older
    than 2× their cadence (cancelled/lapsed charges), and one booking the reader did not pin
    (#2006) — use it for "what do I pay now" totals, which neither may inflate.

    ``scope_conditions`` are spliced into the WHERE and ``scope_key`` identifies them in the
    cache. They exist so a REPORT can ask this question with the report filter applied (§23): a
    block reading an unscoped detector on a filtered report would be the one block on the page
    counting something else. Passing neither — which every caller outside the report planner does —
    gives the default query and its cache entry, which leave out the three kinds that scope leaves
    out (#1714): excluded categories, bookings left out of the totals, payments to an own account.

    ``loan_payments`` (#2826, APP-6, the owner's ruling of 14 November 2026) also reads a payment to
    an own account of the loan kind (`card_balance.DEBT_KIND`: a loan or a mortgage kept as an
    account), by its IBAN, by the row on the loan it was paired with, or by the hand-kept loan it
    moved, whether or not it carries the transfer mark: money that leaves the buffer for good, which
    Safe to spend sets aside once as a bill. Every other reader keeps #1714's rule, a payment to an
    own account is no bill, and a move between own accounts stays out for every reader.

    ``every_account`` also reads the bookings of an account the reader hid, which no figure
    does (#1621). Its one caller is the transaction list's own flags on such a row
    (`_refresh_flags`), and it keeps a cache entry of its own.

    Results are cached per (database, base, reference date, lookback_days, scope) until the
    database's next write (`core/write_stamp`, #2827 F2), or for
    ``_RECURRING_CACHE_TTL_SECONDS`` (10 minutes) where it is not watched, to avoid repeated
    full-table scans when the forecast and recurring endpoints are called in quick succession. A
    session holding a write it has not committed neither reads an entry nor files one.
    """
    # Read before any row: a commit that lands while this runs moves it, and the entry it files is
    # then not served again.
    stamp = await write_stamp.memo_stamp(session)
    today = reference or today_local()
    # Take each transaction into the base up front (by its own currency), exactly (#1849), so
    # every recurring figure — median/typical, monthly_equivalent, annual_cost — and the
    # subscription/fixed-cost thresholds below are in the base. A foreign-currency recurring
    # charge must never be summed 1:1 into base totals (forecast, safe-to-spend, subscriptions
    # card, insights, alerts, the assistant, ...). An amount in the base is taken as it is.
    base = await fx.get_base_currency(session)

    # Check cache.
    engine = session.get_bind().engine
    cache_key = (
        id(engine),
        str(engine.url),
        base,
        today,
        lookback_days,
        (f"{scope_key}|every account" if every_account else scope_key) + ("|loan payments" if loan_payments else ""),
    )
    now_utc = datetime.now(UTC)
    quotes = await fx.load_quotes(session)
    coin_prices = await fx.load_coin_prices(session)
    cached = _recurring_cache.get(cache_key)
    if (
        stamp != write_stamp.PENDING
        and cached is not None
        and cached.rates == (quotes, coin_prices)
        and (cached.stamp == stamp if stamp is not None else cached.stamp is None and cached.expires_at > now_utc)
    ):
        return [g for g in cached.result if g.is_active] if active_only else cached.result

    window_start = today - timedelta(days=lookback_days)
    # One yearly cadence further back, for `_with_the_year_before` only (TIME-4).
    reach_start = window_start - timedelta(days=_YEARLY_BAND_DAYS)

    not_a_transfer: ColumnElement[bool] = Transaction.is_internal_transfer.is_(False)
    external: ColumnElement[bool] = _external_counterparty_clause()
    if loan_payments:
        loans = select(Account.id).where(Account.manual_account_kind == DEBT_KIND)
        leg = aliased(Transaction)
        to_a_loan = or_(
            Transaction.counterparty_iban.in_(
                select(Account.iban).where(
                    Account.is_own_account.is_(True),
                    Account.iban.is_not(None),
                    Account.manual_account_kind == DEBT_KIND,
                )
            ),
            Transaction.moved_manual_account_id.in_(loans),
            Transaction.matched_transfer_id.in_(select(leg.id).where(leg.account_id.in_(loans))),
        )
        not_a_transfer = or_(not_a_transfer, to_a_loan)
        external = or_(external, to_a_loan)
        loan_rows: set[str] = set(
            (
                await session.scalars(
                    select(Transaction.id).where(
                        Transaction.amount < 0, Transaction.booking_date >= reach_start, to_a_loan
                    )
                )
            ).all()
        )
    else:
        loan_rows = set()
    # Column-select only the ~10 fields the detector reads, instead of materialising
    # full ORM rows (which would also pull the heavy raw_payload/splits/tags JSON for
    # every debit in the window). raw_payload is hydrated lazily below.
    result = await session.execute(
        select(
            Transaction.id,
            Transaction.amount_minor,
            Transaction.currency,
            Transaction.booking_date,
            Transaction.counterparty_iban,
            Transaction.counterparty_name,
            Transaction.description,
            Transaction.category_id,
            Transaction.is_recurring_override,
            Transaction.sepa_mandate_ref,
            Transaction.account_id,
        ).where(
            # The debit by its own sign, so a row whose twin is missing is carried and withholds its
            # group's money, as a currency without a rate does, never dropped (#1999).
            Transaction.amount < 0,
            not_a_transfer,
            Transaction.duplicate_of_id.is_(None),
            Transaction.booking_date >= reach_start,
            # A BOOKING DATED AHEAD IS NOT EVIDENCE YET (#911): as `last_tx` it read as freshly paid
            # and put the next bill a cadence past month-end, out of every bill total. `today` is
            # the caller's `reference`, at or after the end of the period it asks about.
            Transaction.booking_date <= today,
            # A payment from an account the reader hid is no evidence of a bill (#1621): it counts
            # nowhere, the subscriptions, the fixed costs and every bill total included. Only the
            # transaction list's own flags on such a row read it (`every_account`).
            *(() if every_account else (Account.booking_counts_in_totals(),)),
            # THE THREE KINDS THE REPORT'S SPEND SCOPE LEAVES OUT (#1714, the owner's decision of
            # 28 September 2026): a category excluded from cash flow, a booking left out of the
            # totals, and a payment to an own account — also one the reader marked no transfer,
            # which keeps its own counterparty. The fixed-costs and subscriptions blocks left them
            # out while `/recurring`, the subscriptions card, Safe to spend's bills and the health
            # score counted them. The scope's own clauses, so the two cannot drift.
            _excluded_category_clause(),
            Transaction.excluded_from_reports.is_(False),
            external,
            *scope_conditions,
        )
    )
    def in_base(minor: int | None, currency: str | None) -> Fraction | None:
        """A row's amount in the base, exactly; ``None`` where its currency has no figure there or
        its twin is missing."""
        code = (currency or base).upper()
        if minor is None or not converts_to_base(code, base, quotes, coin_prices):
            return None
        ratio = fx.base_ratio(code, base, quotes, coin_prices)
        return None if ratio is None else Fraction(from_minor(minor, code).amount) * ratio

    def own(minor: int | None, currency: str | None) -> Money | None:
        return None if minor is None else from_minor(minor, twin_code(currency or base))

    txs: list[_TxRow] = [
        _TxRow(
            id=row.id,
            amount=in_base(row.amount_minor, row.currency),
            paid=own(row.amount_minor, row.currency),
            currency=row.currency,
            booking_date=row.booking_date,
            counterparty_iban=row.counterparty_iban,
            counterparty_name=row.counterparty_name,
            description=row.description,
            category_id=row.category_id,
            is_recurring_override=row.is_recurring_override,
            sepa_mandate_ref=row.sepa_mandate_ref,
            account_id=row.account_id,
        )
        for row in result.all()
    ]
    txs = _with_the_year_before(txs, window_start)
    # WHAT THE READER SAID A LOAN PAYMENT WAS (#2953, #2962). The data cannot tell an instalment paid
    # early from an extra repayment, so the reading keeps the instalment due and asks. In the plan's
    # forward reading an extra the reader marked pays no step and sets no price; an instalment the
    # reader marked pays the plan's next step, read on its due day. The groups are formed as before,
    # so a mark never takes a loan out of the detection. Only a loan's payments take a mark.
    marks = {tx_id: mark for tx_id, mark in (await loan_payment_marks(session)).items() if tx_id in loan_rows} if loan_rows else {}

    # Lazily hydrate raw_payload only for rows without a persisted mandate reference:
    # _sepa_recurring_mandate short-circuits on sepa_mandate_ref and only falls back to
    # the structured codes / remittance text (both inside raw_payload) when it is absent.
    _needs_payload = {tx.id: tx for tx in txs if not tx.sepa_mandate_ref}
    if _needs_payload:
        _payload_ids = list(_needs_payload.keys())
        for _chunk_start in range(0, len(_payload_ids), _SQLITE_VAR_LIMIT):
            _chunk = _payload_ids[_chunk_start : _chunk_start + _SQLITE_VAR_LIMIT]
            payload_rows = await session.execute(
                select(Transaction.id, Transaction.raw_payload).where(
                    Transaction.id.in_(_chunk)
                )
            )
            for _pid, _payload in payload_rows.all():
                _needs_payload[_pid].raw_payload = _payload

    # Category names (by id) up front, so the subscription/fixed-cost classifier can use
    # the human label — most installs use custom category ids, not the canonical cat_*.
    _tx_cat_ids = {tx.category_id for tx in txs if tx.category_id}
    cat_name_by_id: dict[str, str] = {}
    if _tx_cat_ids:
        cat_name_by_id = dict((
                await session.execute(select(Category.id, Category.name).where(Category.id.in_(_tx_cat_ids)))
            ).all())

    # Respect is_recurring_override: True forces include, False forces exclude.
    # Build sets of keys that are explicitly forced or excluded.
    _forced_keys: set[tuple[str, str]] = set()
    _excluded_keys: set[tuple[str, str]] = set()
    for tx in txs:
        if tx.is_recurring_override is None:
            continue
        key = recurring_key(tx.counterparty_iban, tx.counterparty_name)
        if key is None:
            continue
        if tx.is_recurring_override is True:
            _forced_keys.add(key)
        else:
            _excluded_keys.discard(key)  # forced takes precedence
            if key not in _forced_keys:
                _excluded_keys.add(key)

    # Also load force_detect=True overrides from RecurringTabOverride.
    # These pin a counterparty into the recurring list regardless of detection.
    from app.models.recurring_tab_override import RecurringTabOverride as _TabOverride
    pin_rows = (
        await session.execute(
            select(_TabOverride).where(_TabOverride.force_detect.is_(True))
        )
    ).scalars().all()
    _pin_labels: dict[tuple[str, str], str | None] = {}
    for pin in pin_rows:
        pin_key = (pin.key_kind, pin.key_value)
        _forced_keys.add(pin_key)
        _pin_labels[pin_key] = pin.label

    groups: dict[tuple[str, str], list[_TxRow]] = defaultdict(list)
    for tx in txs:
        key = recurring_key(tx.counterparty_iban, tx.counterparty_name)
        if key is not None:
            groups[key].append(tx)

    detected: list[RecurringExpenseGroup] = []
    tops = {key: _read_bills(members) for key, members in groups.items()}
    split = [
        (key, bill, reading, _CutReading())
        for key, top in tops.items()
        for reading in ([top, top.beside] if top.beside else [top])
        for bill in ([*reading.bills, reading.as_one] if reading.as_one else reading.bills)
    ]
    # A plan with its new price off its step, read once more beside the plan as it was (#3071).
    split += [
        (key, again, top, _CutReading(rival=next(cuts for _, bill, _, cuts in split if bill is top.bills[n])))
        for key, top in tops.items()
        for n, again in top.again
    ]
    # What each reading found, its parts and the whole beside them, apart (#2664).
    read_as_one: dict[int, RecurringExpenseGroup] = {}
    found_in: dict[int, list[RecurringExpenseGroup]] = defaultdict(list)
    # A plan read a second time (`_CutReading`) is appended to ``split`` and so read in this same loop.
    for (kind, value), members, reading, cuts in split:
        group_key = (kind, value)
        if group_key in _excluded_keys:
            continue
        is_forced = group_key in _forced_keys

        # A bank-confirmed recurring SEPA mandate ("doorlopende incasso") is recurring by
        # definition, so detect it from the FIRST payment instead of waiting for 2-3
        # occurrences of statistical evidence. A subscription-category hint still lowers
        # the bar to 2 (e.g. for annual charges). ``lenient`` then skips the interval /
        # cadence regularity checks that a single occurrence cannot satisfy.
        sepa_recurring = _has_sepa_recurring_mandate(members)
        last_tx_category = members[-1].category_id if members else None
        has_strong_hint = sepa_recurring or last_tx_category in _SUBSCRIPTION_CATEGORY_HINTS
        effective_min = 1 if sepa_recurring else (2 if has_strong_hint else _MIN_OCCURRENCES)
        lenient = is_forced or sepa_recurring

        if not is_forced and len(members) < effective_min:
            continue

        dates = [tx.booking_date for tx in members]
        intervals = _interval_days(dates)
        if len(reading.bills) > 1 and members is not reading.as_one and _cadence_of(members) is None:
            # A bill among bills that missed a month is still that bill (#2656).
            intervals = _missed_counted_out(_interval_days(dates))
        if not lenient and len(intervals) < max(effective_min - 1, 1):
            continue

        median_interval_days = statistics.median(intervals) if intervals else 30.0
        cadence = _classify_cadence(median_interval_days)
        if cadence is None and not lenient and len(dates) > 3 and any(m.id in loan_rows for m in members):
            # A loan's payments off its day are no steps of it (#2962): an early and a late one halved a
            # quarterly loan's steps. Its steps are measured between the payments on the day most paid on.
            plan_day = max(sorted({d.day for d in dates}), key=lambda day: sum(_paid_for(d, day) for d in dates))
            on_its_day = [d for d in dates if _paid_for(d, plan_day)]
            if len(on_its_day) > 2 and 2 * len(on_its_day) > len(dates):
                its_steps = _interval_days(on_its_day)
                if _cadence_of_steps(its_steps) in _CADENCE_MONTHS:
                    intervals, median_interval_days = its_steps, statistics.median(its_steps)
                    cadence = _classify_cadence(median_interval_days)
        if not lenient and cadence is None:
            continue
        cadence_guessed = cadence is None or not intervals
        if cadence is None:
            cadence = "monthly"

        # Interval stability: skip erratic patterns.
        if not lenient and median_interval_days > 0:
            interval_sample = _trim_extremes([float(days) for days in intervals])
            interval_spread = (
                (max(interval_sample) - min(interval_sample)) / median_interval_days
                if len(interval_sample) > 1
                else 0.0
            )
            if interval_spread > 1.0:
                continue

        ordered = sorted(members, key=lambda t: t.booking_date)
        last_tx = ordered[-1]

        # ONE DECISION, MADE HERE, FOR THE WHOLE GROUP. Everything below this line that touches an
        # amount is a comparison, and every comparison against not-a-number is False — so an
        # unconvertible group used to slip past each gate in turn without any of them running. The
        # amount-stability gate is the one that matters: it decides whether this is a recurring
        # charge at all, and it was evaluating to 0.0 and passing untested.
        unconvertible_currency = next((tx.currency for tx in ordered if tx.amount is None), None)
        measurable = unconvertible_currency is None

        # Exact amounts in the base (#1849): each comparison below is made before anything is
        # rounded. A withheld group has no median, and its spread is no evidence either way.
        amounts = [abs(tx.amount) for tx in members if tx.amount is not None]
        median_amount: Fraction | None = statistics.median(amounts) if measurable else None
        if median_amount is not None and median_amount <= 0:
            continue
        amount_sample = _trim_extremes(amounts) if measurable else []
        amount_spread: Fraction = (
            (max(amount_sample) - min(amount_sample)) / statistics.median(amount_sample)
            if len(amount_sample) > 1 and statistics.median(amount_sample) > 0
            else Fraction(0)
        )

        max_deviation = _MAX_AMOUNT_DEVIATION
        if last_tx.category_id in _HIGH_VARIANCE_FIXED_COST_CATEGORY_HINTS:
            max_deviation = 0.8
        # Known subscription providers often mix recurring + one-off charges on
        # the same IBAN (e.g. device purchase, roaming). Isolate the dominant
        # recurring cluster by finding the modal amount bucket and keeping only
        # transactions close to it, then filtering out interval outliers.
        effective_members = members
        # When the group key is an IBAN, also check the counterparty name for
        # subscription label matching (e.g. KPN/Odido group by IBAN, not name).
        _name_for_label = last_tx.counterparty_name or ""
        _is_subscription_label = _looks_like_subscription_label(value) or _looks_like_subscription_label(_name_for_label)
        # A provider no brand list names, its bills filed under a subscription category, mixes a
        # one-off in just the same (#2270, case 7): most of its bookings in such a category run the
        # cluster too. Fixed costs stay out: rent, loans and energy are read whole, as before.
        _in_subscription_category = (
            sum(tx.category_id in _SUBSCRIPTION_CATEGORY_HINTS - {"cat_fixed_costs"} for tx in members) * 2
            > len(members)
        )
        if (_is_subscription_label or _in_subscription_category) and len(members) >= effective_min:
            # Find the modal amount: bucket amounts into bands of five of the base and pick the
            # most populated bucket as the subscription base amount (exact, #1849).
            debits = [-tx.amount for tx in members if tx.amount is not None and tx.amount < 0]
            if len(debits) >= effective_min:
                from collections import Counter as _Counter
                buckets: _Counter[int] = _Counter(int(debit / _BAND_WIDTH) for debit in debits)
                modal_bucket = buckets.most_common(1)[0][0]
                modal_center = (modal_bucket + Fraction(1, 2)) * _BAND_WIDTH
                # Keep transactions within 30% of the modal center
                tolerance = max(modal_center * Fraction(3, 10), _BAND_WIDTH)
                amount_cluster = [
                    tx for tx in members
                    if tx.amount is not None and abs(abs(tx.amount) - modal_center) <= tolerance
                ]
                # Step 2: filter interval outliers (restart chain on large gaps)
                if len(amount_cluster) >= 2:
                    c_ordered = sorted(amount_cluster, key=lambda t: t.booking_date)
                    c_intervals = _interval_days([t.booking_date for t in c_ordered])
                    if c_intervals:
                        c_med_int = statistics.median(c_intervals)
                        clean: list[_TxRow] = [c_ordered[0]]
                        for i in range(1, len(c_ordered)):
                            gap = (c_ordered[i].booking_date - c_ordered[i - 1].booking_date).days
                            if gap <= c_med_int * 3:
                                clean.append(c_ordered[i])
                            else:
                                clean = [c_ordered[i]]
                        if len(clean) >= effective_min:
                            amount_cluster = clean
                if not _is_subscription_label and amount_cluster:
                    # On the category alone the cluster sets aside only true one-offs (#2270, case 7):
                    # a few debits each under half or past double the cluster's level, and no two of
                    # them at about one amount, like a 600 device charge beside a 30 bill. A new price
                    # (twice at a level of its own), a bill that varies, a booking the interval step
                    # left out or an unconvertible one keeps the group read whole.
                    c_level = statistics.median(abs(tx.amount) for tx in amount_cluster if tx.amount is not None)
                    c_ids = {id(tx) for tx in amount_cluster}
                    c_outside = [tx for tx in members if id(tx) not in c_ids]
                    if len(c_outside) * 4 > len(members) or not all(
                        tx.amount is not None and tx.amount < 0
                        and (-tx.amount * 2 < c_level or -tx.amount > c_level * 2)
                        for tx in c_outside
                    ) or any(
                        abs(a.amount - b.amount) * 10 <= abs(a.amount) * 3
                        for i, a in enumerate(c_outside) for b in c_outside[i + 1 :]
                        if a.amount is not None and b.amount is not None
                    ):
                        amount_cluster = []
                if amount_cluster and len(amount_cluster) >= effective_min:
                    effective_members = amount_cluster
        plan_payments = ordered
        own_day = False
        collected_times, collected_from, collected_after = 0, last_tx.booking_date, last_tx.amount
        collected_on = last_tx.booking_date
        if effective_members is not members:
            measured = effective_members
            eff_ordered = sorted(effective_members, key=lambda t: t.booking_date)
            # The last payment, the next date, the label, the category and the trend come from the
            # cluster the price comes from: a one-off beside the plan is not its last payment (#2750,
            # #2759). A debit outside the cluster is the plan's when it is at the plan's level (half to
            # double the cluster's median: a new price, a missed month collected twice) or at a level
            # of its own (another such debit at about its amount, about a step away: a rise past
            # double). After the cluster's last, the newest such debit is the last payment once one
            # lands on the plan's step (at least three quarters of it on), or once the plan's next
            # payment is a quarter of a step overdue without it (a new price on an earlier day, its
            # own day then the next date). Overdue, the newest debit on the step at any level is the
            # plan's too (a rise past double, months collected at once), but on a fixed price a debit
            # under the price beside such a rise (at most three times the price), further from the
            # plan's day, is a purchase beside it, in the cluster's band or not (#2777, #2784;
            # `_rise_beside` says when). Anything else -- a purchase, a refund, one-offs between
            # payments while the plan's day has not passed -- is a one-off: the cluster's last stays the
            # last payment and the trend leaves it out.
            eff_intervals = _interval_days([t.booking_date for t in eff_ordered])
            plan_last = eff_ordered[-1]
            step = statistics.median(eff_intervals) if eff_intervals else None
            last_tx, plan_payments = plan_last, eff_ordered
            if step is None:
                # One booking in the cluster has no step to measure by: two or more after it keep the
                # newest, as before.
                if sum(tx.booking_date > plan_last.booking_date for tx in ordered) >= 2:
                    last_tx, plan_payments = ordered[-1], ordered
            else:
                level = statistics.median(abs(tx.amount) for tx in effective_members if tx.amount is not None)
                outgoing = [(tx, -tx.amount) for tx in ordered if tx.amount is not None and tx.amount < 0]
                peel = next(
                    (
                        n for n in range(1, len(eff_ordered) - max(effective_min, 2) + 1)
                        if (today - eff_ordered[-n - 1].booking_date).days * 4 >= step * 5
                        and all(
                            _purchases_beside_a_rise(
                                eff_ordered[-n:], eff_ordered[-n - 1].booking_date, step, own[0], outgoing, own[1], cuts
                            )
                            for own in [_own_price(eff_ordered[:-n], level)]
                        )
                    ),
                    0,
                )
                peeled = {id(tx) for tx in eff_ordered[len(eff_ordered) - peel :]} if peel else set()
                swap = None if peel else _rise_in_place(eff_ordered, max(effective_min, 2), today, outgoing, cuts)
                if swap is not None:
                    # Peeled, the plan would hold fewer payments than it needs to be read (#2784, box 3):
                    # the rise the purchases stand beside takes their place, the plan's payment of its step.
                    peel, rise = swap
                    peeled = {id(tx) for tx in eff_ordered[-peel:]}
                    # The amounts the gates below measure stay the cluster's: the swap changes the reading,
                    # never whether the plan is read at all.
                    measured = list(effective_members)
                    eff_ordered = effective_members = [*eff_ordered[:-peel], rise]
                    eff_intervals = _interval_days([t.booking_date for t in eff_ordered])
                    plan_last = last_tx = rise
                    step = statistics.median(eff_intervals)
                    level = statistics.median(abs(tx.amount) for tx in effective_members if tx.amount is not None)
                elif peel:
                    eff_ordered = effective_members = measured = eff_ordered[:-peel]
                    eff_intervals = _interval_days([t.booking_date for t in eff_ordered])
                    plan_last = last_tx = eff_ordered[-1]
                    step = statistics.median(eff_intervals) if eff_intervals else step
                    level = statistics.median(abs(tx.amount) for tx in effective_members if tx.amount is not None)
                in_cluster = {id(tx) for tx in effective_members}
                overdue = (today - plan_last.booking_date).days * 4 >= step * 5
                price, spread = _own_price(eff_ordered, level)
                # Overdue, a purchase beside a rise is a one-off at any level (#2777).
                others = [
                    (tx, paid) for tx, paid in outgoing
                    if id(tx) not in in_cluster
                    and id(tx) not in peeled
                    and not (overdue and _beside_a_rise(tx, paid, plan_last.booking_date, step, price, outgoing, spread, cuts))
                ]
                plans = [
                    tx for tx, paid in others
                    if (level <= paid * 2 and paid <= level * 2)
                    or any(
                        abs(other_paid - paid) * 10 <= paid * 3
                        and step * 3 <= abs((other.booking_date - tx.booking_date).days) * 4 <= step * 5
                        for other, other_paid in others
                        if other is not tx
                    )
                ]
                after = [tx for tx in plans if tx.booking_date > plan_last.booking_date]
                on_its_step = bool(after) and (after[-1].booking_date - plan_last.booking_date).days * 4 >= step * 3
                stray = [
                    tx for tx, _ in others
                    if tx.booking_date > plan_last.booking_date and all(tx is not plan for plan in plans)
                ]
                if after and (on_its_step or overdue):
                    # Overdue and off its step, the booking paid on a day of its own (#2759).
                    last_tx, own_day = after[-1], not on_its_step
                    if on_its_step and len(after) == 1 and last_tx.amount is not None:
                        # The one debit since the plan's last, twice its price: a missed month collected (#2784).
                        collected_times = _steps_paid_at_once(
                            -last_tx.amount, level, (last_tx.booking_date - plan_last.booking_date).days, step
                        )
                        collected_from, collected_after = plan_last.booking_date, plan_last.amount
                        collected_on = last_tx.booking_date
                elif overdue and (
                    on_step := [
                        tx for tx in stray
                        if (tx.booking_date - plan_last.booking_date).days * 4 >= step * 3
                    ]
                ):
                    # The plan's payment did not come, and a debit landed on its step: past double or
                    # below half, the newest is the plan's after all (a rise, months collected at once).
                    # A debit under half the plan's price is a fee or a purchase beside a rise, not the
                    # plan's (#2770): it is the newest only with no larger debit on the step (the plan
                    # stays owed) or after months collected at once (a whole number of the price, nearer
                    # that many steps after the plan's last than one step fewer: half a step early at
                    # most, #2777), as before.
                    paid = {id(tx): amount for tx, amount in others}
                    rises = [tx for tx in on_step if paid[id(tx)] * 2 >= level]
                    collected = bool(rises) and _collected_at_once(
                        paid[id(rises[-1])], level, (rises[-1].booking_date - plan_last.booking_date).days, step
                    )
                    newest = rises[-1] if rises and not collected else on_step[-1]
                    last_tx, after = newest, [newest]
                    if collected:
                        collected_times = _steps_paid_at_once(
                            paid[id(rises[-1])], level, (rises[-1].booking_date - plan_last.booking_date).days, step
                        )
                        collected_from, collected_after = plan_last.booking_date, plan_last.amount
                        collected_on = rises[-1].booking_date
                else:
                    after = []
                plan_payments = sorted(
                    [*eff_ordered, *(tx for tx in plans if tx.booking_date <= plan_last.booking_date), *after],
                    key=lambda t: t.booking_date,
                )
                if cuts.doubt:
                    # A cut beside a rise that the bookings do not tell from a purchase: the plan is read
                    # once more as before #2784's limits, and the higher reading is set aside (`_CutReading`).
                    split.append(((kind, value), members, reading, _CutReading(first=cuts)))
            amounts = [abs(tx.amount) for tx in measured if tx.amount is not None]
            median_amount = statistics.median(amounts)
            amount_sample = _trim_extremes(amounts)
            amount_spread = (
                (max(amount_sample) - min(amount_sample)) / statistics.median(amount_sample)
                if len(amount_sample) > 1 and statistics.median(amount_sample) > 0
                else Fraction(0)
            )
            if eff_intervals:
                median_interval_days = statistics.median(eff_intervals)
                cadence_guessed = cadence_guessed and _classify_cadence(median_interval_days) is None
                cadence = _classify_cadence(median_interval_days) or cadence
                interval_sample = _trim_extremes([float(days) for days in eff_intervals])
                interval_spread = (
                    (max(interval_sample) - min(interval_sample)) / median_interval_days
                    if len(interval_sample) > 1
                    else 0.0
                )
                if not is_forced and interval_spread > 1.0:
                    continue
        if _is_subscription_label:
            max_deviation = max(max_deviation, 0.9)

        # Only where there was something to measure. An unmeasurable group is admitted on its
        # CADENCE — that a charge lands every month at this merchant is established by booking
        # dates, and an exchange rate has no opinion about a calendar — and the interval gates
        # above did run. What it costs is a separate question, answered below with a dash.
        pays_a_loan = any(m.id in loan_rows for m in members)
        if pays_a_loan and median_amount is not None:
            # A LOAN'S EXTRAS ARE NO SPREAD (#2952): two extra repayments above about one and a half
            # instalments (500 on the 28th, 800 extra twice) put one of them past the trim, the spread
            # reached 0.6 and the loan was detected nowhere, so nothing was set aside for it. A loan's
            # spread is measured on its instalments: a payment further above the median than the gate
            # allows is an extra repayment, not a price.
            own_prices = _trim_extremes([a for a in amounts if (a - median_amount) / median_amount <= max_deviation])
            # Never above the spread measured over every payment: leaving one out can stop the trim.
            amount_spread = min(
                amount_spread,
                (max(own_prices) - min(own_prices)) / statistics.median(own_prices)
                if len(own_prices) > 1 and statistics.median(own_prices) > 0
                else Fraction(0),
            )
        amount_waived = measurable and not is_forced and amount_spread > max_deviation
        if amount_waived and not (reading.days_decide and members is not reading.as_one):
            continue

        # Current recurring level. The long-run median is stale once an amount has
        # stepped to a new level and stayed there (e.g. a mortgage that increased): the
        # bill that is actually due now is the recent level, not the all-history median.
        # Only adopt it when the most recent payments have SETTLED at a tight new level
        # (low spread) that differs from the median — a merely oscillating series (e.g.
        # an insurer alternating two amounts) stays on the robust median.
        typical_amount = median_amount
        recent_amounts = [
            abs(tx.amount)
            for tx in sorted(effective_members, key=lambda t: t.booking_date)[-3:]
            if tx.amount is not None
        ]
        if median_amount is not None and len(recent_amounts) >= 3:
            recent_level = statistics.median(recent_amounts)
            recent_stable = recent_level > 0 and (
                (max(recent_amounts) - min(recent_amounts)) / recent_level <= 0.05
            )
            recent_shifted = median_amount > 0 and (
                abs(recent_level - median_amount) / median_amount > 0.10
            )
            if recent_stable and recent_shifted:
                typical_amount = recent_level

        # A month of a cadence no band fits (#2164): the annual cost's twelfth, by the measured
        # median interval. One booking measures none and stays at one payment a month. A charge
        # every four weeks books thirteen times a year (#2825, TIME-8): 13/12 of one a month.
        # On the income side's evidence (`_every_four_weeks`): a median of 28 alone is also a monthly
        # bill's over a short history across February, or on the last Friday of each month.
        paid_gaps = _interval_days([tx.booking_date for tx in effective_members])
        four_weekly = (
            cadence == "monthly"
            and _classify_cadence(median_interval_days) == cadence
            and _every_four_weeks(paid_gaps, _trim_extremes([float(days) for days in paid_gaps]))
        )
        per_month = (
            Fraction(_DAYS_PER_YEAR, 12) / Fraction(median_interval_days)
            if cadence_guessed and intervals
            else _FOUR_WEEKLY_PER_MONTH
            if four_weekly
            else _MONTHLY_RATIO[cadence]
        )

        # What this same item cost a year ago, per month — the one figure the card's trend line
        # needs and the one it cannot derive. `amount_trend` above is NOT that figure: it compares
        # the first three payments with the last three, so its window is six months on one item
        # and three years on another. Calling either of those "a year ago" would be a number that
        # names a period it did not measure.
        #
        # Same cadence, price then: only the AMOUNT is taken from back there, because a cadence
        # change would be a different item rather than a price rise. At least two payments before
        # the cut, so one stray booking cannot become "the level"; `None` when the item is younger
        # than that, and a caller that cannot show a year-over-year line for an item must leave it
        # out of BOTH sides of its comparison rather than count it as unchanged.
        year_ago_cut = today - timedelta(days=_YEAR_AGO_LOOKBACK_DAYS)
        older = [m for m in ordered if m.booking_date <= year_ago_cut]
        # Exact (#1849): the level then times the same month's ratio.
        year_ago_exact: Fraction | None = None
        if measurable and typical_amount is not None and len(older) >= 2 and typical_amount > 0:
            level_then = statistics.median(
                sorted(abs(m.amount) for m in older[-3:] if m.amount is not None)
            )
            year_ago_exact = level_then * per_month

        # On the bill's usual day of the month (#1639, #2006), but a guessed cadence and a charge
        # every four weeks (a weekday) keep the median step. One booking predicts nothing (#2006).
        on_the_calendar = bool(intervals) and (
            _classify_cadence(median_interval_days) == cadence
            and round(median_interval_days) != _FOUR_WEEKS_DAYS
        )
        usual_day = (
            _usual_day([tx.booking_date for tx in effective_members]) if on_the_calendar else None
        )
        if own_day and usual_day is not None:
            usual_day = last_tx.booking_date.day
        # A BILL PAID LATE ONCE KEEPS ITS DAY (#2784). A phone bill due on the 25th, paid on 2 May for
        # 25 April, set a day of its own: the next date was 2 June, and Safe to spend set nothing aside
        # for 25 May. A last payment that paid the plan's day nearest it late, by less than half a step
        # and not by a weekend's move, keeps the day most of the six bookings before it paid, while the
        # step after it is to come; later than that the day moved, as before. A loan reads its
        # instalments forward (#2924), and months collected at once step from the steps they paid.
        plan_dates = sorted(tx.booking_date for tx in effective_members)
        if (
            usual_day is not None
            and not own_day
            and not pays_a_loan
            and not collected_times
            and cadence in _CADENCE_MONTHS
            and len(plan_dates) > 3
            and plan_dates[-1] == last_tx.booking_date
        ):
            before = plan_dates[-7:-1]
            kept = _usual_day(before)
            late = (last_tx.booking_date - _nearest(last_tx.booking_date, kept)).days
            if (
                kept != usual_day
                and 0 < late * 2 < median_interval_days
                and not _paid_for(last_tx.booking_date, kept)
                and 2 * sum(_paid_for(day, kept) for day in before) > len(before)
                and _next_on_the_calendar(last_tx.booking_date, cadence, median_interval_days, kept) >= today
            ):
                usual_day = kept

        # The due day a loan's last instalment paid, when it was paid early or late (#2962), and the due
        # day each such instalment of the plan paid.
        stepped_from: date | None = None
        payment_in_doubt: tuple[str, date, Money | None] | None = None
        paid_on: dict[int, date] = {}
        main_last: _TxRow | None = None
        # A LOAN'S EXTRA REPAYMENT IS NO INSTALMENT (#2904). Paid on the 28th, an extra on 3 June
        # was the last payment and moved the usual day to the 3rd, so the 28 June instalment was
        # due nowhere: every reader set aside nothing for June. A loan's newest payments, off the
        # plan's firm day and more than four days before its next instalment, are extras while
        # that instalment is less than a quarter of a step overdue: the plan's last payment stays
        # the last one and its day the usual day. Once it is overdue without a payment, the newest
        # took the instalment's place after all (a rate reset that moved the day earlier).
        # #2924: the plan is read FORWARD, payment by payment, each against the plan's payments
        # before it (its usual day, its price, its mandate), so an extra never sets the day or the
        # price a later payment is read against. A payment pays the plan's next step when it comes on
        # or after the due day; before it, within four days at the price (within 5% of the plan's
        # median, or of its last payment on a firm day); on the plan's day or the working day a
        # weekend moved it to, in the second half of the step, at the price or by the plan's mandate
        # (a rate reset); or at the price by the plan's own mandate in the second half of the step
        # (the instalment paid early, or on a day that moved). Anything else is an extra: off the
        # price up to the day before the due day, at the price by hand more than four days before it
        # (an extra paid by hand can match the price) -- unless the step's next paying payment is a
        # late one by hand: then the payment at the price was the instalment paid early, and the late
        # one is read against it (an extra, or the next step's instalment). With newer extras behind
        # it, the plan's last payment and day stay while the next step is less than a quarter
        # overdue, on a firm day or from a payment at the price. A newest payment that paid its step
        # late, by less than half a step and not by a weekend's move, keeps the plan's day when that
        # day is firm and the due day it paid is the plan's day nearest it (else the next step would
        # skip one), and while the step after it is to come; later than that it reads as a day that
        # moved. Under-reserving is the side never taken: a missed instalment stays set aside. #2962: a
        # second reading puts an instalment paid early beside a late one at the price, and one paid more
        # than four days late on a day three quarters of the last six bookings kept, on the due day it
        # paid; it is kept where its next day comes no later than the first reading's. #2954's price near
        # the due day is chosen the same way, against the reading without it.
        if (
            pays_a_loan
            and on_the_calendar
            and not own_day
            and collected_times == 0
            and last_tx is ordered[-1]
            and len(ordered) > 2
        ):

            def plan_reading(
                plan: list[_TxRow], cadence: str = cadence, step_days: float = median_interval_days
            ) -> tuple[int, date, list[Fraction], str | None, bool, list[Fraction]]:
                """The plan's usual day, next due day, prices, single mandate, whether its day is firm, and the
                prices a payment near the due day is held to."""
                days = [on_its_due(tx) for tx in plan[-6:]]
                plan_day = _usual_day(days)
                due = _next_on_the_calendar(days[-1], cadence, step_days, plan_day)
                firm = 2 * sum(_paid_for(day, plan_day) for day in days) > len(days)
                priced = [abs(tx.amount) for tx in plan[-6:] if tx.amount is not None]
                prices = [statistics.median(priced)] if len(priced) == len(days) else []
                if prices and firm and _paid_for(days[-1], plan_day):
                    prices.append(priced[-1])
                # Near the due day, a payment is held to the price of the payments that have a figure in
                # the base (#2954): with one of them missing, no price let any amount pass as the
                # instalment there; with none at all, none passes at the price.
                near = prices or ([statistics.median(priced)] if priced else [])
                mandates = {getattr(tx, "sepa_mandate_ref", None) for tx in plan[-6:]}
                return plan_day, due, prices, next(iter(mandates)) if len(mandates) == 1 else None, firm, near

            def at_price(tx: _TxRow, prices: list[Fraction]) -> bool:
                return tx.amount is not None and any(abs(abs(tx.amount) - p) * 20 <= p for p in prices)

            def pays(
                tx: _TxRow,
                plan: list[_TxRow],
                reading: tuple[int, date, list[Fraction], str | None, bool, list[Fraction]],
                step_days: float = median_interval_days,
                strict: bool = True,
            ) -> bool:
                """Whether ``tx`` pays the step after ``plan``'s last payment, as ``reading`` reads it;
                not ``strict``, near the due day any amount passes when the plan has no price (as before #2954)."""
                plan_day, due, prices, mandate, _firm, near = reading
                second_half = (tx.booking_date - on_its_due(plan[-1])).days * 2 >= step_days
                priced = at_price(tx, near) if strict else (not prices or at_price(tx, prices))
                by_the_mandate = mandate is not None and getattr(tx, "sepa_mandate_ref", None) == mandate
                return (
                    (due - tx.booking_date).days <= 0
                    or ((due - tx.booking_date).days <= 4 and priced)
                    or (_paid_for(tx.booking_date, plan_day) and second_half and (priced or by_the_mandate))
                    or (at_price(tx, prices) and by_the_mandate and second_half)
                )

            # An instalment paid early or late, read on the due day it paid (#2962): the plan's day and
            # its next step count from there, so a late one neither moves the day nor makes the next step
            # skip one.
            def on_its_due(tx: _TxRow, paid_on: dict[int, date] = paid_on) -> date:
                return paid_on.get(id(tx), tx.booking_date)

            def walk(
                keep_the_due: bool,
                strict: bool,
                ordered: list[_TxRow] = ordered,
                paid_on: dict[int, date] = paid_on,
                step_days: float = median_interval_days,
            ) -> tuple[list[_TxRow], tuple[int, date, list[Fraction], str | None, bool, list[Fraction]], bool, int, _TxRow | None]:
                """The plan read forward: its instalments, its reading, whether the last was late, the day
                before it and the payment at the price still waiting. ``keep_the_due`` reads an instalment
                paid early or late on the due day it paid (#2962); without it, as before."""
                paid_on.clear()
                plan = ordered[:1]
                read = plan_reading(plan)
                late, plan_day_before = False, read[0]
                # At the price by hand, early in the step: an extra, unless the step's next paying payment
                # is a late one by hand; then this is the instalment paid early, and that one is read again.
                early: _TxRow | None = None
                for tx in ordered[1:]:
                    if marks.get(tx.id) == "extra":
                        continue
                    if marks.get(tx.id) == "instalment" and not any(
                        later.booking_date > tx.booking_date
                        and marks.get(later.id) != "extra"
                        and (later.booking_date - read[1]).days >= -4
                        and (later.booking_date - read[1]).days * 2 < step_days
                        and (
                            not read[5]
                            or marks.get(later.id) == "instalment"
                            or (
                                later.amount is not None
                                and any(p * 19 <= abs(later.amount) * 20 < p * 40 for p in read[5])
                            )
                            or (read[3] is not None and getattr(later, "sepa_mandate_ref", None) == read[3])
                        )
                        for later in ordered
                    ):
                        # The reader said it is the instalment: it pays the plan's next step, on that
                        # step's due day, early or late, and a payment at the price waiting stays an extra.
                        # Not once a later payment the reader did not call an extra paid that step (one the
                        # instalment could be: at the price or up to a reset's rise, under twice it; by the
                        # plan's mandate; or one the reader called the instalment too), from four days before
                        # its due day to half a step after it: then that payment is the instalment, and the mark is overtaken (two
                        # answers never pay one step twice).
                        paid_on[id(tx)] = read[1]
                        plan, plan_day_before, early, late = [*plan, tx], read[0], None, False
                        read = plan_reading(plan)
                        continue
                    if not pays(tx, plan, read, strict=strict):
                        if early is None and read[2] and at_price(tx, read[2]):
                            early = tx
                        continue
                    plan_day, due, _prices, mandate, _firm, _near = read
                    if (
                        early is not None
                        and (due - tx.booking_date).days < 0
                        and not _paid_for(tx.booking_date, plan_day)
                        and not (mandate is not None and getattr(tx, "sepa_mandate_ref", None) == mandate)
                    ):
                        if keep_the_due and at_price(tx, read[2]):
                            # Only beside a late one at the price: an extra off it says nothing of the step.
                            paid_on[id(early)] = due
                        plan, plan_day_before, early = [*plan, early], plan_day, None
                        read = plan_reading(plan)
                        if not pays(tx, plan, read, strict=strict):
                            late = False
                            continue
                        plan_day, due = read[0], read[1]
                    lateness = (tx.booking_date - due).days
                    late = (
                        0 < lateness * 2 < step_days
                        and _nearest(tx.booking_date, plan_day) == due
                        and not _paid_for(tx.booking_date, plan_day)
                        and read[4]
                    )
                    # More than four days late (a day or two is a month's end or a weekend's move, read as
                    # before), on its due day, while three quarters of the plan's last six bookings came on
                    # its day: two late in a row are read so, a third no longer.
                    if (
                        keep_the_due
                        and lateness > 4
                        and not _paid_for(tx.booking_date, plan_day)
                        and sum(_paid_for(t.booking_date, plan_day) for t in plan[-6:]) * 4 >= len(plan[-6:]) * 3
                    ):
                        late = True
                        paid_on[id(tx)] = due
                    plan, plan_day_before, early = [*plan, tx], plan_day, None
                    read = plan_reading(plan)
                return plan, read, late, plan_day_before, early

            def settle(
                keep_the_due: bool,
                strict: bool,
                last_tx: _TxRow = last_tx,
                usual_day: int | None = usual_day,
                ordered: list[_TxRow] = ordered,
                paid_on: dict[int, date] = paid_on,
                cadence: str = cadence,
                median_interval_days: float = median_interval_days,
            ) -> tuple[_TxRow, int | None, date | None, date]:
                """The last payment, usual day and due day it paid that one walk reads, and its next day."""
                plan, read, late, plan_day_before, early = walk(keep_the_due, strict)
                stepped: date | None = None
                if id(plan[-1]) in paid_on:
                    # Read on its due day only until the step after it is a quarter of a step overdue (the
                    # safe side, #2953, as below), and after the payment itself (a payment more than a step
                    # late paid the step after too); else as before.
                    after_it = _next_on_the_calendar(on_its_due(plan[-1]), cadence, median_interval_days, read[0])
                    if not ((today - after_it).days * 4 < median_interval_days and after_it > plan[-1].booking_date):
                        plan, read, late, plan_day_before, early = walk(False, strict)
                plan_day, _due, prices, _mandate, firm, _near = read
                if plan[-1] is ordered[-1]:
                    # Kept until the step after it is a quarter of a step overdue: then the day the late
                    # payment came on reads the missed instalment, so a missed one is never read as a
                    # stopped loan sooner than it was before (February's paid on 1 March, then nothing:
                    # 1 April still owed on 16 April, where the plan's 15 March had lapsed). Not at once
                    # (#2953): the data cannot tell a day that moved for good from a second late
                    # instalment, so the old day stays set aside, where the moved one lay in the month after.
                    after_late = _next_on_the_calendar(on_its_due(plan[-1]), cadence, median_interval_days, plan_day_before)
                    if late and (today - after_late).days * 4 < median_interval_days:
                        usual_day, stepped = plan_day_before, paid_on.get(id(plan[-1]))
                    elif marks.get(plan[-1].id) == "instalment" and id(plan[-1]) in paid_on:
                        usual_day, stepped = plan_day, paid_on.get(id(plan[-1]))
                    elif not late and _next_on_the_calendar(plan[-1].booking_date, cadence, median_interval_days, plan_day) >= today:
                        # The plan's own day, read from its payments alone: extras in the last six (750 by
                        # hand on the 15th twice beside a 30th) moved the usual day off the plan's. Also
                        # only while its next day is to come, as for the late payment above.
                        usual_day = plan_day
                else:
                    waiting = (today - on_its_due(plan[-1])).days * 4 < median_interval_days * 5
                    if waiting and (firm or (bool(prices) and at_price(plan[-1], prices))):
                        last_tx, usual_day, stepped = plan[-1], plan_day, paid_on.get(id(plan[-1]))
                    elif early is not None and (today - early.booking_date).days * 4 < median_interval_days * 5:
                        # The plan's next step lapsed unpaid: a payment at its price since, itself less than
                        # a quarter of a step overdue, took its place, on the usual day read up to it (a
                        # weekend's move kept) as before #2924 -- not
                        # a newer extra, which would move the next day further out and leave the lapsed
                        # month set aside nowhere.
                        last_tx = early
                        usual_day = _usual_day([tx.booking_date for tx in ordered if tx.booking_date <= early.booking_date])
                return last_tx, usual_day, stepped, _next_on_the_calendar(
                    stepped or last_tx.booking_date, cadence, median_interval_days, usual_day
                )

            # The reading on the due days the instalments paid is taken where it sets the next instalment
            # aside no later than the reading before #2962 (the safe side): where the data cannot tell a
            # late payment from a day that moved, the earlier next day is kept.
            # The same for the price near the due day (#2954): the reading without it, main's, is the
            # last of four, and the earliest next day wins, the first of them on a tie.
            ways = [(True, True), (False, True), (True, False), (False, False)]
            nexts = [settle(*way)[3] for way in ways]
            main_last = settle(False, False)[0]
            last_tx, usual_day, stepped_from, _next = settle(*ways[nexts.index(min(nexts))])
            # The newest payment read as an extra before the instalment it may have paid, which stays
            # due (#2953, #2962): the reader is asked what it was, unless the reader already said. Only
            # one the instalment could be, at its price or up to the rise a rate reset makes (under twice it).
            newest = ordered[-1]
            if (
                newest is not last_tx
                and newest.id not in marks
                and newest.booking_date < _next
                and newest.amount is not None
                and last_tx.amount is not None
                and abs(last_tx.amount) * 19 <= abs(newest.amount) * 20 < abs(last_tx.amount) * 40
            ):
                payment_in_doubt = (
                    newest.id,
                    newest.booking_date,
                    None if newest.amount is None else _figure(abs(newest.amount), base),
                )

        # A step after the last step months collected at once paid, never before one after the last booking (#2784).
        # On the plan's day of the month, or when they paid that step more than half a step late, a step after that
        # step, but after the last booking: a step after the catch-up's own day, or a fee's, skipped the step after
        # theirs once their day lay nearer the next step's day than their own (#2794).
        paid_through: date | None = None
        next_expected: date | None = None
        if intervals:
            day = collected_from if collected_times else stepped_from or last_tx.booking_date
            from_its_step = False
            for n in range(collected_times + 1):
                if n and n == collected_times:
                    from_its_step = (on_the_calendar and cadence in _CADENCE_MONTHS) or (
                        (collected_on - day).days * 2 > median_interval_days
                    )
                    paid_through = day = day if from_its_step else max(day, last_tx.booking_date)
                day = (
                    _next_on_the_calendar(day, cadence, median_interval_days, usual_day)
                    if on_the_calendar
                    else day + timedelta(days=round(median_interval_days))
                )
            while from_its_step and day <= last_tx.booking_date:
                day = (
                    _next_on_the_calendar(day, cadence, median_interval_days, usual_day)
                    if on_the_calendar
                    else day + timedelta(days=round(median_interval_days))
                )
            next_expected = day
        steps = set(_interval_days([tx.booking_date for tx in effective_members]))
        every_days = steps.pop() if on_the_calendar and len(steps) == 1 and len(effective_members) > 2 else None
        label = _pin_labels.get(group_key) or _derive_display_label(last_tx, value)

        # is_active: last payment no more than 2× median interval ago, never sooner than two steps to
        # `next_expected` (#1639), and never on one booking the reader did not pin (#2006).
        is_active = (next_expected is not None or is_forced) and (
            today - last_tx.booking_date
        ).days <= 2 * max(
            round(median_interval_days),
            0 if next_expected is None else (next_expected - last_tx.booking_date).days,
        )

        # The exact monthly amount, what the two scores below compare with their thresholds.
        monthly_exact = None if typical_amount is None else typical_amount * per_month

        # amount_trend: compare first 3 vs last 3 of the plan's payments (≥6 required), a one-off
        # left out (#2759). A percentage, which may stay a float (ADR-0045): the exact ratio of the
        # two averages, then as before.
        amount_trend: Ratio | None = None
        first_three = [abs(m.amount) for m in plan_payments[:3] if m.amount is not None]
        last_three = [abs(m.amount) for m in plan_payments[-3:] if m.amount is not None]
        if len(plan_payments) >= 6 and len(first_three) == len(last_three) == 3:
            avg_first = sum(first_three, Fraction(0)) / 3
            avg_last = sum(last_three, Fraction(0)) / 3
            if avg_first > 0:
                amount_trend = round(((avg_last - avg_first) / avg_first) * 100.0, 1)

        # confidence: based on observations, amount stability and interval regularity.
        # nan-ok: a confidence score from an observation COUNT; len() is an integer, never a withheld amount
        occ_score = min(1.0, (len(members) - _MIN_OCCURRENCES) / 7.0 + 0.5)
        # nan-ok: a confidence score from a spread RATIO; `amount_spread` is zero unless the median is > 0 (the branch above), so it is finite
        amount_score = max(0.0, 1.0 - (amount_spread / _MAX_AMOUNT_DEVIATION))
        interval_spread_val = (max(intervals) - min(intervals)) / median_interval_days if intervals and median_interval_days > 0 else 1.0
        # nan-ok: a confidence score from a day-count ratio; `interval_spread_val` is 1.0 or a ratio of integer day gaps over a positive median
        interval_score = max(0.0, 1.0 - interval_spread_val)
        confidence = round((occ_score + amount_score + interval_score) / 3.0, 3)
        category_name = cat_name_by_id.get(last_tx.category_id) if last_tx.category_id else None
        subscription_score = _subscription_signal_score(
            cadence=cadence,
            confidence=confidence,
            monthly_equivalent=monthly_exact,
            occurrences=len(members),
            category_id=last_tx.category_id,
            category_name=category_name,
            label=label,
        )
        fixed_cost_score = _fixed_cost_signal_score(
            cadence=cadence,
            confidence=confidence,
            monthly_equivalent=monthly_exact,
            occurrences=len(members),
            category_id=last_tx.category_id,
            category_name=category_name,
            label=label,
        )
        # Decide by comparing the two scores rather than letting "subscription" win every
        # tie: a big SEPA bill (insurance, energy, lease) scores higher on fixed cost and
        # must land there, while small branded charges (Netflix, Spotify) win subscription.
        is_subscription = subscription_score >= 3 and subscription_score >= fixed_cost_score
        is_fixed_cost = fixed_cost_score >= 3 and fixed_cost_score > subscription_score

        # Each figure rounded once, into the base (#1849); the annual cost is twelve of the monthly
        # figure, thirteen payments for a four-weekly charge. Withheld when a row has no
        # figure there.
        figures: ExpenseFigures | None = None
        last_paid = last_tx.amount
        if (
            measurable
            and typical_amount is not None
            and monthly_exact is not None
            and last_paid is not None
        ):
            figures = ExpenseFigures(
                average=_figure(typical_amount, base),
                last=_figure(abs(last_paid), base),
                monthly_equivalent=_figure(monthly_exact, base),
                # TWELVE MONTHS OF THE MONTHLY FIGURE (#2270): 365 over the median interval made
                # a 10.00 monthly bill paid on the 1st (median 31 days) cost 117.74 a year, and one
                # of 30 days 121.67. A cadence no band fits is priced by its interval already.
                annual_cost=_figure(monthly_exact * 12, base),
                monthly_equivalent_year_ago=(
                    None if year_ago_exact is None else _figure(year_ago_exact, base)
                ),
            )

        # A RATE RESET IS A NEW INSTALMENT (#2859, item 4). A loan's last payment above its typical
        # amount took the instalment's place when the plan's payment before it came at least three
        # quarters of a step earlier, or came earlier and the plan's next instalment is a quarter of
        # a step overdue without a payment since (#2904: a reset that moved the day earlier); under
        # twice the typical amount it is no month collected twice and no lump sum. An extra
        # repayment beside an instalment, or of twice it, keeps the typical.
        price_rose: list[bool] = []
        for last, due_of in ((last_tx, paid_on), (main_last or last_tx, {})):
            before_last = [tx for tx in plan_payments if tx is not last and tx.booking_date <= last.booking_date]
            # The payment before it on the due day it paid, when it paid late (#2962): a late January then
            # February's new price on time is a reset, not a payment a fortnight after the one before.
            before_on = due_of.get(id(before_last[-1]), before_last[-1].booking_date) if before_last else None
            price_rose.append(
                pays_a_loan
                and paid_through is None
                and before_on is not None
                and (
                    (last.booking_date - before_on).days * 4 >= median_interval_days * 3
                    or (last is ordered[-1] and (today - before_on).days * 4 >= median_interval_days * 5)
                )
                and typical_amount is not None
                and last.amount is not None
                and typical_amount < abs(last.amount) < typical_amount * 2
            )
        instalment_rose = price_rose[0]
        if (
            main_last is not None
            and main_last is not last_tx
            and main_last.amount is not None
            and price_rose[1]
            and not (instalment_rose and last_paid is not None and abs(last_paid) >= abs(main_last.amount))
        ):
            # The reading before #2962 read a new price from its own last payment (500 by hand on 3 June,
            # then 520 on 10 July): the price set aside is never below that one.
            instalment_rose, last_paid = True, main_last.amount
            if figures is not None:
                figures = figures._replace(last=_figure(abs(main_last.amount), base))
        if (
            main_last is not None
            and paid_through is None
            and typical_amount is not None
            and last_tx.amount is not None
            and abs(last_tx.amount) * 20 < typical_amount * 19
            and getattr(last_tx, "sepa_mandate_ref", None) is None
        ):
            # AN INSTALMENT BY HAND BELOW ITS PRICE LEAVES A RESET READ AS AN EXTRA OPEN (#2953): 550 by hand
            # on the Friday before a Sunday due day reads as an extra, and 200 by hand on 3 July as June's late
            # instalment, but the 550 may have been June's instalment at a new price. The data cannot tell, so
            # the price set aside is never below a payment of a reset's size in the half step before the due
            # day paid. What a mandate collected is the price the lender asked.
            due_paid = stepped_from or last_tx.booking_date
            reset = max(
                (
                    tx
                    for tx in ordered
                    if tx is not last_tx
                    and marks.get(tx.id) != "extra"
                    and tx.amount is not None
                    and tx.booking_date < last_tx.booking_date
                    and 0 <= (due_paid - tx.booking_date).days * 2 < median_interval_days
                    and typical_amount < abs(tx.amount) < typical_amount * 2
                ),
                key=lambda tx: abs(tx.amount or Fraction(0)),
                default=None,
            )
            if reset is not None and reset.amount is not None and not (
                instalment_rose and last_paid is not None and abs(last_paid) >= abs(reset.amount)
            ):
                instalment_rose, last_paid = True, reset.amount
                if figures is not None:
                    figures = figures._replace(last=_figure(abs(reset.amount), base))
                if reset.id not in marks:
                    # Set aside at its size until the reader says whether it was an instalment or an extra.
                    payment_in_doubt = (reset.id, reset.booking_date, _figure(abs(reset.amount), base))

        detected.append(
            RecurringExpenseGroup(
                key_kind=kind,
                key_value=value,
                label=label,
                counterparty_iban=last_tx.counterparty_iban,
                category_id=last_tx.category_id,
                category_name=category_name,
                cadence="unknown" if cadence_guessed else cadence,
                unconvertible_currency=unconvertible_currency,
                occurrences=len(members),
                first_date=ordered[0].booking_date,
                last_date=last_tx.booking_date,
                next_expected_date=next_expected,
                is_active=is_active,
                amount_trend=amount_trend,
                confidence=confidence,
                is_subscription=is_subscription,
                is_fixed_cost=is_fixed_cost,
                mandate_ref=next(
                    (m.sepa_mandate_ref for m in reversed(members) if getattr(m, "sepa_mandate_ref", None)),
                    None,
                ),
                payments=tuple(
                    (m.booking_date, Money(abs(m.paid.amount), m.paid.currency))
                    for m in ordered
                    if m.paid is not None
                ),
                figures=figures,
                account_id=last_tx.account_id,
                usual_day=usual_day,
                cadence_guessed=cadence_guessed,
                every_days=every_days,
                paid_through=paid_through,
                plan_paid=(
                    None
                    if paid_through is None or collected_after is None or not measurable
                    else _figure(abs(collected_after), base)
                ),
                amount_waived=amount_waived,
                pays_a_loan=pays_a_loan,
                instalment_rose=instalment_rose,
                payment_in_doubt=payment_in_doubt,
            )
        )
        read = cuts.group = detected.pop()
        if cuts.rival is not None or any(members is reading.bills[n] for n in reading.ran):
            read = cuts.group = replace(read, new_price_run=True)
        earlier = cuts.first or cuts.rival
        first = earlier.group if earlier is not None else None
        if first is not None:
            read = _higher_reading(first, read, today)
            # Marked whichever reading is kept (review of #3071): the part is still the plan read both ways.
            if cuts.rival is not None:
                read = replace(read, off_step=True)
        if members is reading.as_one:
            read_as_one[id(reading)] = read
        elif earlier is not None and first is not None:
            found = found_in[id(reading)]
            found[next(i for i, part in enumerate(found) if part is first)] = read
            # A plan read a third time finds its part as it now stands (#3071).
            earlier.group = cuts.group = read
        else:
            found_in[id(reading)].append(read)

    def as_read(reading: _DayReading) -> RecurringExpenseGroup | None:
        found, whole = found_in.get(id(reading), []), read_as_one.get(id(reading))
        if not found:
            return whole
        if whole is not None and whole.pays_a_loan and whole.next_expected_date and whole.usual_day:
            # A loan's part on its plan's day takes the whole's next day where the whole read a payment of
            # another part as the plan's instalment (#2962): at its price, not another mandate's, nor a part paid before the plan's last.
            found = [
                replace(part, next_expected_date=whole.next_expected_date, is_active=part.is_active or whole.is_active)
                if part.pays_a_loan
                and part.usual_day == whole.usual_day
                and part.mandate_ref == whole.mandate_ref
                and whole.figures is not None
                and (price := projected_bill(part, has_profile=False)) is not None
                and abs(whole.figures.last.amount - price.amount) * 20 <= price.amount
                and part.last_date < whole.last_date
                and part.next_expected_date is not None
                and part.next_expected_date < whole.next_expected_date
                and all(o.first_date > part.last_date for o in found if o is not part and o.last_date > part.last_date)
                else part
                for part in found
            ]
        return replace(
            found[0] if len(found) == 1 and whole is None else _together(found, whole),
            whole_failed=reading.as_one is not None and whole is None,
        )

    def answer(top: _DayReading) -> RecurringExpenseGroup | None:
        if top.beside is None:
            return as_read(top)
        kept, found = as_read(top.beside), found_in.get(id(top), [])
        if not found:
            return kept
        if kept is None:
            return replace(found[0] if len(found) == 1 else _together(found), whole_failed=True, ranked=True)
        together = _together(found, kept)
        return kept if together is kept else replace(together, ranked=True)

    # Those with parts first, then those read only whole, as before.
    with_parts = {
        key: any(found_in.get(id(reading)) for reading in (top, top.beside) if reading)
        for key, top in tops.items()
    }
    # Bills told apart under one payee carry the reader's answer, or the question (#2991).
    choices = await duplicate_choices(session)
    detected = [
        with_duplicate_choice(group, choices)
        for key in sorted(tops, key=lambda key: not with_parts[key])
        if (group := answer(tops[key])) is not None
    ]
    # Largest first, by the exact monthly figure. An unmeasurable charge is not a cheap one: it
    # sorts last on an explicit key rather than wherever the store happened to leave it.
    detected.sort(
        key=lambda g: (
            g.figures is not None,
            to_minor(g.figures.monthly_equivalent) if g.figures is not None else 0,
        ),
        reverse=True,
    )

    _forget_dates()
    if stamp == write_stamp.PENDING:
        return [g for g in detected if g.is_active] if active_only else detected
    # Store in cache.
    _recurring_cache[cache_key] = _CacheEntry(
        result=detected,
        expires_at=now_utc + timedelta(seconds=_RECURRING_CACHE_TTL_SECONDS),
        rates=(quotes, coin_prices),
        stamp=stamp,
    )
    return [g for g in detected if g.is_active] if active_only else detected


async def _refresh_flags(
    session: AsyncSession,
    *,
    reference: date | None = None,
    lookback_days: int = 400,
) -> dict[str, int]:
    """Persist deterministic subscription AND fixed-cost flags on transactions.

    Both flags derive from the same recurring pattern analysis and the same
    per-transaction group key, so a single Transaction load and a single
    grouping pass set both ``is_subscription`` and ``is_fixed_cost``. ``recategorize_all`` runs it
    after a re-sort.
    """
    groups = await detect_recurring_expenses(
        session,
        lookback_days=lookback_days,
        reference=reference,
    )
    subscription_keys = {
        (group.key_kind, group.key_value)
        for group in groups
        if group.is_subscription
    }
    fixed_cost_keys = {
        (group.key_kind, group.key_value)
        for group in groups
        if group.is_fixed_cost
    }

    # Respect user-pinned tab overrides: keys explicitly pinned to a tab always
    # count for that tab regardless of the detection score.
    from app.models.recurring_tab_override import RecurringTabOverride as _TabOverride
    pin_rows = (
        await session.execute(
            select(_TabOverride).where(_TabOverride.tab.in_(("subscriptions", "fixed")))
        )
    ).scalars().all()
    for pin in pin_rows:
        if pin.tab == "subscriptions":
            subscription_keys.add((pin.key_kind, pin.key_value))
        else:
            fixed_cost_keys.add((pin.key_kind, pin.key_value))

    # A ROW ON AN ACCOUNT THE READER HID IS JUDGED OVER EVERY ACCOUNT (#1621). The detection
    # above reads only the accounts that count, as every figure does, so a row in view is
    # judged on them and a hidden account's payments decide nothing about it. The flags are
    # also the transaction list's — its subscription filter and the panel's two buttons read
    # them — and the list still shows a hidden account's rows, so such a row takes them from a
    # detection over every account, the reader's pins included, as before the hide: a bill
    # booked after the hide is flagged, and a pin set from the panel on that row shows on it.
    # With every account counted, one reading.
    list_subscription_keys, list_fixed_cost_keys = subscription_keys, fixed_cost_keys
    hidden = (
        await session.execute(select(Account.id).where(not_(Account.counts_in_totals())).limit(1))
    ).first()
    if hidden is not None:
        every = await detect_recurring_expenses(
            session, lookback_days=lookback_days, reference=reference, every_account=True
        )
        pinned = {(pin.key_kind, pin.key_value): pin.tab for pin in pin_rows}
        list_subscription_keys = {
            (group.key_kind, group.key_value) for group in every if group.is_subscription
        } | {key for key, tab in pinned.items() if tab == "subscriptions"}
        list_fixed_cost_keys = {
            (group.key_kind, group.key_value) for group in every if group.is_fixed_cost
        } | {key for key, tab in pinned.items() if tab != "subscriptions"}

    # Only the columns the flags are computed and diffed from, not full ORM rows for every row.
    result = await session.execute(
        select(
            Transaction.id,
            Transaction.amount,
            Transaction.is_internal_transfer,
            Transaction.counterparty_iban,
            Transaction.counterparty_name,
            Transaction.is_subscription,
            Transaction.is_fixed_cost,
            Account.booking_counts_in_totals().label("counts"),
        ).where(Transaction.duplicate_of_id.is_(None))
    )

    # Build the id-sets that must flip per flag/direction, then apply them with bulk
    # UPDATE statements instead of a per-row ORM attribute compare-and-set.
    sub_set_true: list[str] = []
    sub_set_false: list[str] = []
    fixed_set_true: list[str] = []
    fixed_set_false: list[str] = []
    for row in result.all():
        key: tuple[str, str] | None = None
        # A debit by its own sign, as the detector carries it: one without its twin keeps its key (#2106).
        if row.amount < 0 and not row.is_internal_transfer:
            key = recurring_key(row.counterparty_iban, row.counterparty_name)

        # A row in view is judged on the accounts that count, one the reader hid on every account.
        subscriptions, fixed_costs = (
            (subscription_keys, fixed_cost_keys)
            if row.counts
            else (list_subscription_keys, list_fixed_cost_keys)
        )
        should_be_subscription = bool(key and key in subscriptions)
        if row.is_subscription != should_be_subscription:
            (sub_set_true if should_be_subscription else sub_set_false).append(row.id)

        should_be_fixed_cost = bool(key and key in fixed_costs)
        if row.is_fixed_cost != should_be_fixed_cost:
            (fixed_set_true if should_be_fixed_cost else fixed_set_false).append(row.id)

    async def _apply(ids: list[str], **values: bool) -> None:
        for start in range(0, len(ids), _SQLITE_VAR_LIMIT):
            chunk = ids[start : start + _SQLITE_VAR_LIMIT]
            # synchronize_session=False: this is a terminal flag write (no caller reads
            # is_subscription/is_fixed_cost off the in-session ORM objects before the next
            # load), so we skip session synchronization — which otherwise expires loaded
            # objects and would fire a sync lazy-load (MissingGreenlet) on the async engine.
            await session.execute(
                update(Transaction)
                .where(Transaction.id.in_(chunk))
                .values(**values)
                .execution_options(synchronize_session=False)
            )

    await _apply(sub_set_true, is_subscription=True)
    await _apply(sub_set_false, is_subscription=False)
    await _apply(fixed_set_true, is_fixed_cost=True)
    await _apply(fixed_set_false, is_fixed_cost=False)

    subscription_updated = len(sub_set_true) + len(sub_set_false)
    fixed_cost_updated = len(fixed_set_true) + len(fixed_set_false)

    return {
        "groups_detected": len(groups),
        "subscription_groups": len(subscription_keys),
        "subscription_transactions_updated": subscription_updated,
        "fixed_cost_groups": len(fixed_cost_keys),
        "fixed_cost_transactions_updated": fixed_cost_updated,
    }


# The cycles the profile's check constraint accepts; any other detected cadence is "unknown".
_BILLING_CYCLES = {"weekly", "monthly", "quarterly", "yearly"}


async def sync_subscription_profiles(
    session: AsyncSession,
    *,
    reference: date | None = None,
    lookback_days: int = 400,
) -> int:
    """Auto-create a :class:`SubscriptionProfile` for each detected subscription.

    "Detect, then store": detection already carries the recurring key, first-payment
    date and cadence, so the profile row that every contract/cancel feature is gated
    on (the cancel-before-renewal alert, the subscriptions card's notice warning,
    contract dedup) exists without the user hand-typing it first. Only the
    recurrence-derived fields are auto-filled: ``start_date`` on the row it makes and never after
    (#2167), ``billing_cycle`` while empty or ``unknown`` (#2167) and no reader set it (an emptied
    cycle too, #2151); and ``contract_end_date``/``notice_period_days`` and a non-``active`` status
    (paused/pending_cancel/canceled) are never touched. Scoped to subscriptions (not fixed costs)
    to match the cancel alert's filter and keep the contract list clean, and to a group whose bills
    as read without the amount waiver and the cut (`monthly_as_read_whole`, #2656) still run: the
    whole beside its parts, else a part that passed the amount check. The caller commits.
    Returns the number of profiles created or backfilled.
    """
    groups = await detect_recurring_expenses(
        session, reference=reference, lookback_days=lookback_days, active_only=True
    )
    # A profile's last amount can lower what is set aside, and flags can be a waived or stopped bill's (#2656).
    subscriptions = [
        g for g in groups if g.is_subscription and any(bill.is_active for bill in monthly_as_read_whole(g))
    ]
    if not subscriptions:
        return 0

    existing_rows = (await session.execute(select(SubscriptionProfile))).scalars().all()
    existing = {(p.key_kind, p.key_value): p for p in existing_rows}

    changed = 0
    for g in subscriptions:
        # Bookings all on one day show no cadence, so the cycle waits; a guessed one is "unknown".
        cycle = (
            None
            if g.first_date == g.last_date
            else "unknown"
            if g.cadence_guessed or g.cadence not in _BILLING_CYCLES
            else g.cadence
        )
        profile = existing.get((g.key_kind, g.key_value))
        if profile is None:
            session.add(
                SubscriptionProfile(
                    key_kind=g.key_kind,
                    key_value=g.key_value,
                    start_date=g.first_date,
                    billing_cycle=cycle,
                    status="active",
                )
            )
            changed += 1
        elif (
            not profile.billing_cycle_by_reader
            and cycle is not None
            and profile.billing_cycle in (None, "unknown")
            and cycle != profile.billing_cycle
        ):
            stamp = profile.updated_at
            profile.billing_cycle = cycle
            keep_the_stop_stamp(profile, status_before=profile.status, stamp=stamp)
            changed += 1
    return changed
