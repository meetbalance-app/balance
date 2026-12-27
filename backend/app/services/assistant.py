"""Natural-language financial assistant (F1).

The assistant resolves a free-text question into a structured :class:`AssistantQuery`
and answers it by running deterministic aggregations over the local database. No
financial data ever leaves the host: when an optional LLM provider is configured it
is used *only* to translate the question into the same structured query (the question
text and an intent schema are the only things sent to the provider). The actual
numbers are always computed locally, so answers can never be hallucinated.
"""
from __future__ import annotations

import calendar
import difflib
import json
import math
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _categories_per_part,
    _eb_account_ids,
    _external_cashflow_filter,
    _net_worth_as_of_in_base,
    _own_ibans,
    build_month_forecast,
)
from app.core.currency_sign import sign_of
from app.core.money import (
    Money,
    divide,
    from_minor,
    minor_exponent,
    round_money,
    to_minor,
)
from app.core.month_bounds import elapsed_year_end, first_of_month, month_bounds_inclusive
from app.core.sql_functions import unicode_fold
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.schemas.assistant import (
    AnswerFigure,
    AssistantAnswer,
    AssistantQuery,
    AssistantRow,
    AssistantSuggestion,
)
from app.schemas.dashboard import SafeToSpend
from app.schemas.money import money_number
from app.services import (
    budget_envelopes,
    budget_rollover,
    card_balance,
    exact_figures,
    fx,
    money_agg,
    observed_months,
)
from app.services.budget_envelopes import (
    board_subtrees,
    month_key_for_date,
)
from app.services.exact_figures import Conversion
from app.services.forecast import _baseline_expenses_in_base
from app.services.recurring_expenses import RecurringExpenseGroup, detect_recurring_expenses

_TOP_LIMIT = 5

# MONEY OUT AND MONEY IN BY THE TWIN (#1852 PR3a): a booking's sign is its `amount_minor`'s. A row
# whose twin is missing (past the exact range) stays in both, so `money_agg` withholds a sum it
# cannot read rather than coming up short, as `same_booking`'s debit does (#1455).
_MONEY_OUT = or_(Transaction.amount_minor < 0, Transaction.amount_minor.is_(None))
_MONEY_IN = or_(Transaction.amount_minor > 0, Transaction.amount_minor.is_(None))

# Suggestions shown as quick-start chips in the UI (English source strings; the
# frontend localizes these from the intent key).
SUGGESTIONS: list[AssistantSuggestion] = [
    AssistantSuggestion(intent="financial_health", example="How am I doing financially?"),
    AssistantSuggestion(intent="month_summary", example="Summarize my month"),
    AssistantSuggestion(intent="explain_period", example="Why was last month so expensive?"),
    AssistantSuggestion(intent="save_tips", example="Where can I save money?"),
    AssistantSuggestion(intent="spend_by_category", example="How much did I spend on groceries last month?"),
    AssistantSuggestion(intent="recurring_cost", example="How much does my rent cost?"),
    AssistantSuggestion(intent="top_categories", example="Where did my money go this month?"),
    AssistantSuggestion(intent="top_merchants", example="Who did I pay the most this year?"),
    AssistantSuggestion(intent="income_total", example="How much did I earn last month?"),
    AssistantSuggestion(intent="cashflow", example="How much did I save this month?"),
    AssistantSuggestion(intent="net_worth", example="What is my net worth?"),
    AssistantSuggestion(intent="biggest_expense", example="What was my biggest expense this year?"),
    AssistantSuggestion(intent="subscriptions_total", example="How much do my subscriptions cost?"),
    AssistantSuggestion(intent="transaction_count", example="How many transactions did I make this month?"),
]


async def dynamic_suggestions(db: AsyncSession, today: date) -> list[AssistantSuggestion]:
    """The quick-start chips, built from THIS user's figures instead of fourteen fixed examples.

    Her rule for the assistant, and it is the same rule as everywhere else in the design: a chip
    that reads "How am I doing financially?" could sit on any install of any app, so it teaches
    the reader nothing about their own money and gives them no reason to press it. Hers name a
    figure or a name that only this database has: where a specific amount went, or which fixed
    cost has risen the most.

    The `example` stays a plain English question, because that is what gets SENT and parsed; the
    numbers ride along in `params` and land in the localized chip label. Every figure comes from a
    helper this module already has -- no new aggregation, no new query shape, and FX conversion
    stays where it was tested.

    Falls back to `SUGGESTIONS` when a fresh install has nothing to name yet: a chip promising a
    figure it cannot fill is worse than a generic one.
    """
    month_start = today.replace(day=1)
    # This month as the dashboard opens on it (#1579), so the figure on the chip is the figure its
    # question is answered with.
    period = [Transaction.booking_date >= month_start, Transaction.booking_date <= today]
    filters = await _cashflow_filters(db)
    out: list[AssistantSuggestion] = []

    spent = await _sum_over_in_base(db, period, filters, income=False)
    if spent is not None and to_minor(spent) > 0:
        out.append(AssistantSuggestion(
            intent="explain_period",
            example="Where did my money go this month?",
            params={"amount": money_number(spent)},
        ))

    conversion = await exact_figures.conversion(db)
    slices = await spend_breakdown(db, category=None, date_from=month_start, date_to=today, top=1)
    # "Unknown" is the report's bucket for a payment without a counterparty name (#1453): a real
    # sum, but not a name to put in a question.
    if slices and slices[0]["label"] not in ("Other", "Unknown"):
        paid = slices[0]["value"]
        out.append(AssistantSuggestion(
            intent="top_merchants",
            example="Who did I pay the most this year?",
            params={"name": slices[0]["label"], **({} if paid is None else {"amount": money_number(paid)})},
        ))

    # The most VARIABLE category, over a year: "which fixed cost has risen most" is her question,
    # and a category whose monthly total lurches is the one worth asking about.
    variation = await category_spend_variation(
        db, date_from=month_start.replace(year=month_start.year - 1), date_to=today,
        filters=filters, conversion=conversion, top=1,
        excluded_category_ids=await _cashflow_excluded_category_ids(db),
    )
    if variation:
        out.append(AssistantSuggestion(
            intent="spend_by_category",
            example=f"How much did I spend on {variation[0]['category']} last month?",
            params={"category": variation[0]["category"]},
        ))

    # HER THIRD QUESTION (her form of 10 August): "Waarom is {naam} EUR X per jaar duurder?",
    # figure included.
    #
    # The rise is read from the year-ago level, not from `amount_trend`, whose window varies per
    # item, so a question that says "per year" may not be built on it.
    recurring = await detect_recurring_expenses(db, reference=today)
    # A rise is decided on the exact figures (#1849): a chip that says an item costs more per year
    # cannot be built on an item whose cost is unknown, so both must be present.
    rises = {
        id(g): (g.figures.monthly_equivalent - g.figures.monthly_equivalent_year_ago) * 12
        for g in recurring
        if g.is_active and g.figures is not None and g.figures.monthly_equivalent_year_ago is not None
    }
    risers = [g for g in recurring if id(g) in rises and rises[id(g)].amount > 0]
    if risers:
        top = max(risers, key=lambda g: rises[id(g)].amount)
        yearly = rises[id(top)].round()
        # Under one euro-sized unit a month is noise wearing the clothes of news: the card's own
        # year-over-year floor, the same money on every base.
        if to_minor(yearly) >= to_minor(base_threshold(12, conversion)):
            # The chip shows the card's name; the question keeps the stored one the parser finds.
            out.append(AssistantSuggestion(
                intent="recurring_rise",
                example=f"Why is {top.label} costing more per year?",
                params={"name": (await _card_names(db, [top]))(top), "amount": money_number(yearly)},
            ))
    buffer = await _payment_buffer(db)
    if buffer is not None and to_minor(buffer) > 0:
        # The chip asks whether the buffer lasts to the end of the month, so it sends the question
        # that answers that: what is safe to spend once this month's bills are paid (#1453).
        out.append(AssistantSuggestion(
            intent="safe_to_spend",
            example="How much can I safely spend?",
            params={"amount": money_number(buffer)},
        ))

    # Always last, and always present: the one chip that needs no figure of its own.
    out.append(AssistantSuggestion(intent="save_tips", example="Where can I save money?"))

    return out if len(out) > 1 else SUGGESTIONS



_LEXICON_PATH = Path(__file__).with_name("assistant_lexicon.json")
with _LEXICON_PATH.open(encoding="utf-8") as _fh:
    _LEXICON: dict[str, dict] = json.load(_fh)

# Specific intents are matched (in order) by keyword, most specific first: "biggest income" beats
# "income", "how many recurring payments" beats "how many payments". recurring_cost is entity-routed,
# and its total, every recurring expense with no thing named, is the lexicon's `recurring_total` (#2010).
_SPECIFIC_ORDER = (
    "save_tips",
    "month_summary",
    "financial_health",
    "biggest_change",
    "upcoming_bills",
    "time_to_goal",
    "goal_progress",
    "income_sources",
    "average_transaction",
    "spending_per_day",
    "safe_to_spend",
    "compare_spending",
    "forecast_month",
    "savings_rate",
    "budget_status",
    "average_spend",
    "net_worth_trend",
    "net_worth",
    "account_list",
    "account_balance",
    "biggest_expense",
    "biggest_income",
    "merchant_count",
    "recurring_expense_count",
    "transaction_count",
    "biggest_subscription",
    "recurring_count",
    "recurring_total",
    "subscriptions_total",
    "top_categories",
    "top_merchants",
    "income_total",
    "cashflow",
)


_WORD_RE = re.compile(r"\w+", re.UNICODE)

# Advice / chit-chat cues: when present WITHOUT any spending cue, a bare entity
# mention ("Netflix") must not be read as a spend question.
_ADVICE_RE = re.compile(
    r"\b(should i|recommend|suggest|cancel|unsubscribe|write|email|watch|worth it|"
    r"how do i|can you|tell me about|is it worth)\b"
)
_SPEND_CUE_RE = re.compile(
    r"\b(spend|spent|spending|cost|costs|paid|pay|charge|charged|bill|billed|price|"
    r"budget|save|saved|total|how much)\b"
)
# Tight cue for the generic-expense fallback: a clear spend word with no specific
# entity → total spending. (Specific intents in _SPECIFIC_ORDER are matched first.)
_EXPENSE_FALLBACK_RE = re.compile(r"\b(spend|spent|spending|cost|costs)\b")

# "Why was this period expensive?" — a causal breakdown of a period's spending.
# Token-poor phrasings ("why was March expensive") collapse to a single common token
# under _phrase_hit, so this lives as a precise regex rather than a lexicon entry
# (the local parser is English-only). Three shapes: why + a cost cue, what
# drove/caused/made + spending, and explain/break-down + spending.
_EXPLAIN_RE = re.compile(
    r"\bwhy\b.*\b(?:expensive|spend|spent|spending|expense|expenses|cost|costs|high|so much|more)\b"
    r"|\b(?:what|which|whats|what's)\b.*\b(?:drove|caused|made|driving|explains?|behind|"
    r"reason)\b.*\b(?:spend|spent|spending|expense|expenses|cost|costs|money|month|budget|bill)\b"
    r"|\b(?:explain|breakdown|break down)\b.*\b(?:spend|spent|spending|expense|expenses|"
    r"cost|costs|money|month|budget)\b"
)
# These point at a single biggest item (biggest_expense), not a whole-period story.
_EXPLAIN_EXCLUDE_RE = re.compile(r"\b(biggest|largest|highest|priciest|single)\b")
# A spend target ("...on transport", "...for groceries") makes it a category question
# we failed to resolve, not a whole-period explanation. Only on/at/for — NOT to/from,
# which collide with infinitives ("spending to go up") and "compared to".
_EXPLAIN_ENTITY_RE = re.compile(
    r"\b(?:on|at|for)\s+(?!last\b|this\b|next\b|the\b|my\b|all\b|an?\b)\w"
)


def _tokens(text: str) -> set[str]:
    return set(_WORD_RE.findall(text.lower()))


# Words that must never identify a category/merchant/account — common question
# words plus every period trigger word (in all languages). Without this, a
# merchant like "LAST STOP TRAVEL" matches "last month", or "...DOES" matches
# "how much does my rent cost".
_CURATED_STOP = {
    "does", "did", "do", "done", "have", "has", "had", "much", "many", "what", "when",
    "where", "which", "your", "mine", "the", "and", "for", "per", "with", "from", "into",
    "total", "most", "more", "less", "than", "about", "cost", "costs", "spend", "spent",
    "pay", "paid", "this", "that", "last", "next", "previous", "over", "under", "still",
    "left", "each", "make", "made", "worth", "goes", "going", "average", "money", "euro",
    "euros", "how", "are", "was", "were", "been",
}


def _build_stopwords() -> set[str]:
    stop = set(_CURATED_STOP)
    for langs in _LEXICON.get("periods", {}).values():
        for phrases in langs.values():
            for phrase in phrases:
                for tok in _WORD_RE.findall(phrase.lower()):
                    if len(tok) >= 3:
                        stop.add(tok)
    return stop


_STOPWORDS = _build_stopwords()


# Concept synonyms so an English question word can match a category named in another
# language (e.g. "groceries" → a category called "Boodschappen"). Each set is one
# concept; a category matches when the question and the category name share a concept.
_CONCEPT_GROUPS: list[set[str]] = [
    {"groceries", "grocery", "supermarket", "supermarkt", "boodschappen", "lebensmittel"},
    {"rent", "rental", "huur"},
    {"mortgage", "hypotheek"},
    {"housing", "home", "wonen", "woonlasten"},
    {"energy", "utilities", "electricity", "gas", "power", "energie", "stroom", "nutsvoorzieningen"},
    {"insurance", "verzekering", "verzekeringen", "zorgverzekering"},
    {"transport", "transit", "travel", "commute", "vervoer", "reizen"},
    {"car", "auto", "vehicle"},
    {"fuel", "petrol", "gasoline", "benzine", "tanken", "brandstof"},
    {"dining", "restaurant", "restaurants", "takeaway", "horeca", "eating"},
    {"health", "healthcare", "medical", "zorg", "gezondheid", "apotheek"},
    {"subscriptions", "subscription", "abonnement", "abonnementen"},
    {"shopping", "clothing", "clothes", "kleding", "kleren", "winkelen"},
    {"entertainment", "leisure", "streaming", "uitgaan", "vermaak", "ontspanning"},
    {"salary", "wage", "income", "paycheck", "loon", "salaris", "inkomen"},
    {"savings", "saving", "sparen", "spaargeld"},
    {"internet", "telecom", "telefoon", "mobile", "phone"},
    {"education", "school", "study", "tuition", "onderwijs", "studie"},
    {"children", "childcare", "kids", "kinderen", "kinderopvang"},
    {"taxes", "tax", "belasting", "belastingen"},
]


def _phrases(group: str, key: str, locale: str) -> list[str]:
    """Trigger phrases for a locale plus English fallback (deduped, non-empty)."""
    block = _LEXICON.get(group, {}).get(key, {})
    out: list[str] = []
    for lang in (locale, "en"):
        for phrase in block.get(lang, []):
            p = (phrase or "").strip().lower()
            if len(p) >= 3 and p not in out:
                out.append(p)
    return out


def _phrase_hit(phrase: str, qtokens: set[str]) -> bool:
    """Order-independent match: all content tokens (≥4 chars) of the phrase present.

    This tolerates inserted words ("how much did I spend LAST MONTH on …") and
    punctuation, which plain substring matching does not.
    """
    ptoks = _WORD_RE.findall(phrase.lower())
    content = [t for t in ptoks if len(t) >= 4] or ptoks
    return bool(content) and all(t in qtokens for t in content)


def _group_hit(group: str, key: str, locale: str, qtokens: set[str]) -> bool:
    return any(_phrase_hit(p, qtokens) for p in _phrases(group, key, locale))


def _month_index(locale: str, q: str) -> int | None:
    """Return the 1-based month referenced in the question, if any."""
    names = list(_LEXICON.get("months", {}).get(locale, [])) + list(_LEXICON["months"]["en"])
    for i, name in enumerate(names):
        idx = (i % 12) + 1
        nm = (name or "").strip().lower()
        if len(nm) >= 3 and re.search(rf"\b{re.escape(nm)}\b", q):
            return idx
    return None


#: The named periods the local parser recognises, in the order it tests them: "last week" before
#: "this week", so the more specific phrase wins.
_NAMED_PERIODS = (
    "today",
    "yesterday",
    "last_week",
    "this_week",
    "last_month",
    "last_year",
    "last_3_months",
    "this_year",
)


def period_for_label(label: str, today: date) -> tuple[date, date]:
    """The bounds of a canonical period label, and the ONE table of them (#1453).

    The local parser (`resolve_period`) and the cloud parser (`llm_providers._period_from_label`,
    read by `_to_query` and the agent's `_build_query`) both read it, with the month edges from
    `core.month_bounds`. A label nobody knows is this month.
    """
    month_start = first_of_month(today)
    if label == "today":
        return today, today
    if label == "yesterday":
        yesterday = today - timedelta(days=1)
        return yesterday, yesterday
    if label == "this_week":
        return today - timedelta(days=today.weekday()), today
    if label == "last_week":
        this_week_start = today - timedelta(days=today.weekday())
        return this_week_start - timedelta(days=7), this_week_start - timedelta(days=1)
    if label == "last_month":
        return month_bounds_inclusive(month_start - timedelta(days=1))
    if label == "last_year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if label == "last_3_months":
        total = month_start.month - 1 - 2
        return date(month_start.year + total // 12, total % 12 + 1, 1), today
    if label == "this_year":
        return date(today.year, 1, 1), today
    return month_start, today


_NUMBER_WORDS = {
    word: n
    for words in (
        ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"),
        ("een", "twee", "drie", "vier", "vijf", "zes", "zeven", "acht", "negen", "tien", "elf", "twaalf"),  # allow-dutch: read in a Dutch question (#2168)
    )
    for n, word in enumerate(words, 1)
}
_ROLLING_RE = re.compile(
    rf"\b(?:last|past|previous)\s+(\d+|{'|'.join(_NUMBER_WORDS)})\s+(day|days|week|weeks|month|months)\b"
)
#: Each language's "last 3 months" in the lexicon from the word before its 3, any number in the 3's place.
_ROLLING_MONTHS = {
    locale: [
        re.compile(r"\b" + r"\s+".join([
            re.escape(words[i - 1]), rf"(\d+|{'|'.join(_NUMBER_WORDS)})", *map(re.escape, words[i + 1:])
        ]) + r"\b")
        for words in (phrase.lower().split() for phrase in phrases)
        for i in range(1, len(words) - 1) if words[i] == "3"
    ]
    for locale, phrases in _LEXICON["periods"]["last_3_months"].items()
}


def resolve_period(question: str, locale: str, today: date) -> tuple[date, date, str]:
    """Map free-text time references to a concrete date range + canonical label."""
    q = question.lower()
    qtokens = _tokens(q)
    month_start = today.replace(day=1)

    def has(label: str) -> bool:
        return _group_hit("periods", label, locale, qtokens)

    # A NUMBER THE READER WROTE COMES FIRST (#2108), in digits, in words or in the reader's language's
    # months (#2147): a named period matches on its longer words only. Three months keeps its label.
    rolling = _ROLLING_RE.search(q)
    count, unit = (rolling.group(1), rolling.group(2)) if rolling else (None, "months")
    for phrase in () if rolling else _ROLLING_MONTHS.get(locale, ()):
        if hit := phrase.search(q):
            count = hit.group(1)
            break
    if count is not None:
        n = max(1, min(int(_NUMBER_WORDS.get(count, count)), 9_999))
        if unit.startswith("day"):
            return today - timedelta(days=n - 1), today, "custom"
        if unit.startswith("week"):
            return today - timedelta(days=n * 7 - 1), today, "custom"
        total = month_start.month - 1 - (n - 1)
        year = month_start.year + (total // 12)
        month = total % 12 + 1
        return date(year, month, 1), today, "last_3_months" if n == 3 else "custom"

    for label in _NAMED_PERIODS:
        if has(label):
            date_from, date_to = period_for_label(label, today)
            return date_from, date_to, label

    # Quarters.
    def _quarter_start(d: date) -> date:
        return date(d.year, ((d.month - 1) // 3) * 3 + 1, 1)

    if "this quarter" in q or "current quarter" in q:
        return _quarter_start(today), today, "custom"
    if "last quarter" in q or "previous quarter" in q:
        last_end = _quarter_start(today) - timedelta(days=1)
        return _quarter_start(last_end), last_end, "custom"

    ym = re.search(r"\b(20\d{2})\b", q)
    midx = _month_index(locale, q)
    if midx is not None:
        year = int(ym.group(1)) if ym else today.year
        if year == today.year and midx > today.month:
            year -= 1  # a future month name means last year's occurrence
        last = calendar.monthrange(year, midx)[1]
        # BOUNDED BY THE CLOCK, NOT THE CALENDAR: asked on the 7th, "September" means 1-7 September,
        # as "this month" does, or `spending_per_day` divides by days that have not happened.
        return date(year, midx, 1), min(date(year, midx, last), today), "custom"
    if ym:
        year = int(ym.group(1))
        # The same rule for a bare year: 31 December for a finished year, today for the current one.
        return date(year, 1, 1), elapsed_year_end(year, today), "custom"

    return month_start, today, "this_month"




@dataclass
class EntityMatch:
    name: str
    kind: str  # "category" | "merchant" | "account"


async def parse_question_local(
    db: AsyncSession, question: str, *, locale: str = "en", today: date
) -> AssistantQuery | None:
    """Deterministic parser: intents in English only, by design (other languages go through the
    cloud copilot), the period in the reader's language (#2168). Returns None when nothing
    matches (the caller then shows a graceful 'not understood').
    """
    q = question.lower().strip()
    if not q:
        return None
    qtokens = _tokens(q)
    date_from, date_to, label = resolve_period(question, locale, today)
    locale = "en"

    def build(intent: str, entity: str | None = None) -> AssistantQuery:
        return AssistantQuery(
            intent=intent, entity=entity, period_label=label,
            date_from=date_from, date_to=date_to,
        )

    def matches(intent: str) -> bool:
        return _group_hit("intents", intent, locale, qtokens)

    entity = await _resolve_entity(db, q, qtokens)

    # 1) Entity-aware intents that need the named thing first.
    if matches("last_payment"):
        return build("last_payment", entity=entity.name if entity else None)
    if matches("first_payment"):
        return build("first_payment", entity=entity.name if entity else None)
    if entity is not None and matches("recurring_cost"):
        return build("recurring_cost", entity=entity.name)
    if entity is not None and matches("remaining_budget"):
        return build("remaining_budget", entity=entity.name)
    if entity is not None and matches("payment_frequency"):
        return build("payment_frequency", entity=entity.name)
    if entity is not None and matches("category_share"):
        return build("category_share", entity=entity.name)
    if entity is not None and matches("largest_merchant_in_category"):
        return build("largest_merchant_in_category", entity=entity.name)

    # 2) Confident non-entity intents, by priority.
    for intent in _SPECIFIC_ORDER:
        if matches(intent):
            return build("recurring_cost" if intent == "recurring_total" else intent)

    # 3) Route around a named "thing" found anywhere in the user's data — but not
    # when the question is clearly advice/chit-chat about that thing rather than a
    # spending question ("should I cancel Netflix?", "recommend a Netflix show").
    advisory = _ADVICE_RE.search(q) is not None and _SPEND_CUE_RE.search(q) is None
    if entity is not None and not advisory:
        if entity.kind == "account":
            return build("account_balance", entity=entity.name)
        if entity.kind == "merchant":
            return build("spend_at_merchant", entity=entity.name)
        return build("spend_by_category", entity=entity.name)

    # Does the question point at a specific thing ("on X", "at X") we could not
    # resolve? If so, prefer None over a misleading whole-period answer — but ignore
    # time words ("for last week", "for this month") which are NOT entities.
    references_entity = (
        re.search(r"\b(?:on|at|for|to|from)\s+(?!last\b|this\b|next\b|the\b|my\b|all\b|an?\b)\w", q)
        is not None
    )

    # 3.5) "Why was this period expensive?" — a period-level causal breakdown. After
    # entity routing (so "...on groceries" stays spend_by_category) but before the
    # generic expense fallback (so "why did I spend so much" isn't just a total).
    # Skip when an unresolved spend target is referenced ("...on transport") — that's
    # a category question we failed to resolve, not a whole-period explanation.
    if (
        _EXPLAIN_RE.search(q)
        and _EXPLAIN_EXCLUDE_RE.search(q) is None
        and _EXPLAIN_ENTITY_RE.search(q) is None
    ):
        return build("explain_period")

    # 4) A *generic* spend question (no specific thing referenced) → total.
    if (matches("expense_total") or _EXPENSE_FALLBACK_RE.search(q)) and not references_entity:
        return build("expense_total")

    return None


async def _category_names(db: AsyncSession) -> list[str]:
    rows = (await db.execute(select(Category.name))).all()
    return [str(r.name) for r in rows if r.name]


async def _entity_candidates(db: AsyncSession) -> list[EntityMatch]:
    cands: list[EntityMatch] = [
        EntityMatch(name=n, kind="category") for n in await _category_names(db)
    ]
    acc_rows = (await db.execute(select(Account.name).where(Account.is_active.is_(True)))).all()
    cands += [EntityMatch(name=str(n), kind="account") for (n,) in acc_rows if n]
    merch_rows = (
        await db.execute(
            select(Transaction.counterparty_name)
            .where(
                Transaction.counterparty_name.is_not(None),
                Transaction.counterparty_name != "",
                Transaction.duplicate_of_id.is_(None),
            )
            .distinct()
        )
    ).all()
    cands += [EntityMatch(name=str(n), kind="merchant") for (n,) in merch_rows if n]
    return cands


async def _resolve_entity(db: AsyncSession, q: str, qtokens: set[str]) -> EntityMatch | None:
    """Find the named thing a question is about across categories, accounts and merchants.

    First an exact word-boundary match (longest wins); then a fuzzy fallback on
    individual tokens so typos and inflections ("hypoteek" → "Hypotheek") still resolve.
    """
    candidates = await _entity_candidates(db)

    # Exact word-boundary match (longest wins). A single-word name that is just a
    # common/period word (e.g. a merchant literally called "DOES") is ignored.
    exact: EntityMatch | None = None
    for cand in candidates:
        nm = cand.name.lower()
        name_tokens = _WORD_RE.findall(nm)
        if len(name_tokens) == 1 and (name_tokens[0] in _STOPWORDS or len(name_tokens[0]) < 4):
            continue
        if (
            len(nm) >= 3
            and re.search(rf"\b{re.escape(nm)}\b", q)
            and (exact is None or len(nm) > len(exact.name))
        ):
            exact = cand
    if exact is not None:
        return exact

    # Concept match: an English question word maps to a category named in any
    # language (e.g. "groceries" → "Boodschappen").
    q_concepts: list[set[str]] = [g for g in _CONCEPT_GROUPS if g & qtokens]
    if q_concepts:
        for cand in candidates:
            if cand.kind != "category":
                continue
            cand_tokens = set(_WORD_RE.findall(cand.name.lower()))
            if any(cand_tokens & g for g in q_concepts):
                return cand

    # Fuzzy fallback for typos/inflections — strictly on distinctive tokens only
    # (length ≥ 5, never a stopword), so question words can't pick a merchant.
    long_qtokens = [t for t in qtokens if len(t) >= 5 and t not in _STOPWORDS]
    best: EntityMatch | None = None
    best_ratio = 0.88
    for cand in candidates:
        for ct in _WORD_RE.findall(cand.name.lower()):
            if len(ct) < 5 or ct in _STOPWORDS:
                continue
            for qt in long_qtokens:
                ratio = difflib.SequenceMatcher(None, ct, qt).ratio()
                if ratio > best_ratio:
                    best_ratio = ratio
                    best = cand
    return best




async def _cashflow_filters(db: AsyncSession) -> list:
    eb = await _eb_account_ids(db)
    ibans = await _own_ibans(db)
    excl = await _cashflow_excluded_category_ids(db)
    return _external_cashflow_filter(eb, ibans, excl)


async def _cashflow_filters_keep(db: AsyncSession, *, keep_category_id: str | None = None) -> list:
    """Cashflow filters, but with the exclusion of an explicitly requested category lifted.

    The is_excluded_from_cashflow flag (Bouwdepot, Verbouwing, a big personal transfer, …) keeps
    those out of AGGREGATE KPIs, but a user can still ask directly "how much did my renovation
    cost?". When they name such a category (``keep_category_id``) that one exclusion is dropped
    while every OTHER exclusion (internal transfers, other excluded categories) stays in force. A
    named merchant needs none of this: its rows are the counterparty page's (#1453).
    """
    eb = await _eb_account_ids(db)
    ibans = await _own_ibans(db)
    excl = set(await _cashflow_excluded_category_ids(db))
    if keep_category_id is not None:
        excl.discard(keep_category_id)
    return _external_cashflow_filter(eb, ibans, excl)


def _ilike_term(value: str) -> str:
    """A contains-match pattern for ``value``, its LIKE wildcards (`%`/`_`) escaped to match literally."""
    esc = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{esc}%"


def _name_is(column: Any, value: str) -> ColumnElement[bool]:
    """``column`` is ``value`` in any case: `unicode_lower` folds 'Ö', SQLite's `lower()` does not."""
    return func.unicode_lower(column) == unicode_fold(value)


def _name_contains(column: Any, value: str) -> ColumnElement[bool]:
    """``column`` holds ``value`` in any case, a non-ASCII capital included, its wildcards literal."""
    return func.unicode_lower(column).like(_ilike_term(unicode_fold(value)), escape="\\")


async def _extreme_in_base(
    db: AsyncSession, conditions: list, conversion: Conversion, *, biggest: bool
) -> Transaction | None:
    """The largest (or largest incoming) transaction over ``conditions``, ranked in the base.

    A CAP IS A DRAWING DECISION. A limit on the raw amount, decided in the base, can leave the
    winner out (25 expenses of 2000.00 EUR leave out one of 1900.00 GBP, ≈ 2223 EUR), and the
    copilot then names the wrong amount AND the wrong counterparty. A superlative needs no cap:
    this follows the house shape — group in SQL, convert in Python (``money_agg`` does the same for
    sums) — so the candidate set is one row per CURRENCY: the biggest in the base must be the
    biggest within its own currency. Bounded by how many currencies the ledger holds, a fact rather
    than a guess.

    WITHHELD STAYS WITHHELD. A currency we cannot convert makes the superlative unanswerable, and
    this returns ``None`` rather than a confident second place.
    """
    # Decided exactly (#1849): each currency's extreme in whole minor units, weighed in the base
    # by `fx.base_ratio`, the ratio `to_base` rounds after, so no rounding settles the order.
    extreme = func.min(Transaction.amount_minor) if biggest else func.max(Transaction.amount_minor)
    # A row without a twin may be the extreme, so its currency's extreme is unread (#1852 PR3a).
    unread = func.count() - func.count(Transaction.amount_minor)
    rows = (await db.execute(
        select(Transaction.currency, extreme.label("extreme"), unread.label("unread"))
        .where(*conditions)
        .group_by(Transaction.currency)
    )).all()
    if not rows:
        return None
    base, quotes, prices = conversion
    converted = []
    for row in rows:
        code = (row.currency or base).upper()
        ratio = fx.base_ratio(code, base, quotes, prices)
        if ratio is None or row.extreme is None or row.unread:
            return None
        converted.append((abs(row.extreme) * ratio / 10 ** minor_exponent(code), row))
    _, winner = max(converted, key=lambda pair: pair[0])
    return (await db.execute(
        select(Transaction)
        .where(*conditions, Transaction.currency == winner.currency, Transaction.amount_minor == winner.extreme)
        .limit(1)
    )).scalars().first()


def _figure(value: Money | None) -> AnswerFigure:
    """An exact figure as an answer holds it (`AnswerFigure`, sent as `MoneyNumber` sends it); NaN
    where it is withheld, which `execute_query` turns into null beside the currencies (#1849)."""
    return math.nan if value is None else value


def _half_away(numerator: int, denominator: int) -> int:
    """numerator / denominator (above zero), a half away from zero in integers: the core's rule."""
    whole, rest = divmod(abs(numerator), denominator)
    whole += 2 * rest >= denominator
    return -whole if numerator < 0 else whole


def amount_text(money: Money | None, *, whole: bool = False) -> str:
    """An amount as the copilot writes it in a sentence: the sign of its currency (`sign_of`, the
    base's in the brief, the digest and the actions; never the euro whatever the base), then the
    amount, in whole units where ``whole``; a withheld one in words."""
    if money is None:
        return "not measured"
    if whole:
        return f"{sign_of(money.currency)}{_half_away(to_minor(money), 10 ** minor_exponent(money.currency)):,}"
    return f"{sign_of(money.currency)}{money.amount:,}"


def base_threshold(units: int, conversion: Conversion) -> Money:
    """``units`` times the power of ten nearest the base's quote: as written on a euro, dollar, pound
    or unquoted base, a hundred times it on a yen or rupee base, so a floor is the same money."""
    quote = fx.base_ratio(fx.ECB_PIVOT, conversion.base, conversion.quotes, conversion.coin_prices)
    power = 0
    while quote is not None and quote * quote >= Fraction(10) ** (2 * power + 1):
        power += 1
    while quote is not None and quote * quote < Fraction(10) ** (2 * power - 1):
        power -= 1
    return round_money(Decimal(units).scaleb(power), conversion.base)


def _total(parts: Iterable[Money | None], base: str) -> Money | None:
    """The exact sum of figures in the base, adding never rounds; None when one is withheld."""
    return exact_figures.add(parts, base)


async def _sum_over_in_base(
    db: AsyncSession, period: list, filters: list, *, income: bool
) -> Money | None:
    """Total income or expenses in the base, as a positive figure: `money_agg.sum_amount_in_base`
    (#1453, #1849), the sum `cashflow.compute_cashflow_in_base` stands on, expenses as magnitudes."""
    sign = _MONEY_IN if income else _MONEY_OUT
    return await money_agg.sum_amount_in_base(
        db, [*period, sign, *filters], *await exact_figures.conversion(db), absolute=not income
    )


def _monthly(group: RecurringExpenseGroup) -> Money | None:
    """A recurring charge's monthly equivalent as a magnitude, the group's own exact figure in the
    base (`figures`, #1849); None where it is withheld."""
    if group.figures is None:
        return None
    month = group.figures.monthly_equivalent
    return from_minor(abs(to_minor(month)), month.currency)


async def _card_names(db: AsyncSession, groups: Iterable[Any]) -> Callable[[Any], str]:
    """Each recurring charge named as the cards name it, `_resolve_merchant_display_maps` (#2147, #2168)."""
    from app.api.v1.endpoints.dashboard import _resolve_merchant_display_maps

    names, _websites = await _resolve_merchant_display_maps(db, {g.label for g in groups if g.label})
    return lambda g: names.get(g.label, g.label) if g.label else "?"


def _paid_in_base(
    txn: Transaction, base: str, quotes: Mapping[str, Decimal], prices: Mapping[str, Decimal] | None
) -> Money | None:
    """One booking's magnitude in the base, from its `amount_minor` twin, converted once
    (`fx.to_base`); None where the twin, the currency or its rate is missing."""
    if txn.amount_minor is None:
        return None
    try:
        own = from_minor(abs(txn.amount_minor), (txn.currency or base).upper())
    except ValueError:
        return None
    return fx.to_base(own, base, quotes, prices)


async def _count_txns(db: AsyncSession, conditions: list) -> int:
    """How many transactions match — for the 'computed from N transactions' provenance."""
    return int((await db.execute(
        select(func.count()).select_from(Transaction).where(*conditions)
    )).scalar() or 0)


async def _payment_buffer(db: AsyncSession) -> Money | None:
    """The spendable buffer in the base, as ONE definition shared with the dashboard:
    `buffer.compute_buffer_in_base` (#412, #1849), withheld (None) where the card withholds it."""
    from app.services import buffer as buffer_service

    amount, _trace = await buffer_service.compute_buffer_in_base(db, *await exact_figures.conversion(db))
    return amount


async def _monthly_burn(db: AsyncSession) -> Money | None:
    """Typical monthly spending: the Safe-to-spend card's `monthly_burn` (#1453).

    The robust baseline over the last six complete months that the card divides the buffer by for
    its runway, read from `get_safe_to_spend` itself, in the base; None when the card withholds it.
    """
    from app.api.v1.endpoints.dashboard import get_safe_to_spend

    return (await get_safe_to_spend(db)).monthly_burn


async def _safe_to_spend_card(db: AsyncSession) -> SafeToSpend:
    """The Safe-to-spend card itself, as the dashboard shows it (#1836): buffer, bills still due,
    card balances due and the figure, in the base, each withheld (None) where the card withholds it."""
    from app.api.v1.endpoints.dashboard import get_safe_to_spend

    return await get_safe_to_spend(db)


# THE COPILOT ANSWERS WITH THE APP'S OWN FIGURES, NEVER A VERSION OF ITS OWN — the owner's rule of
# 24 September 2026. Each helper below is a thin call into the service a card, the board, a report
# or an endpoint already uses, so a question and the screen it is about cannot give two answers.


async def _income_baseline(db: AsyncSession) -> Money | None:
    """A normal month's income, as the forecast card states it (#1453).

    The card's `baseline_income`: only the income categories that recur (`detect_income_categories`,
    or `FORECAST_INCOME_CATEGORY_IDS` when set), only the months the ledger saw whole (the forecast's
    first floor, #763), through `forecast._baseline_income`, which keeps an incidental spike out.
    None when a month could not be converted.
    """
    from app.api.v1.endpoints.dashboard import get_forecast

    return (await get_forecast(db=db)).baseline_income


async def _projected_bills(
    db: AsyncSession, *, today: date, until: date
) -> list[tuple[RecurringExpenseGroup, Money | None]]:
    """Every payment a recurring bill still has to make by ``until``, chosen and priced as the card
    does, in the base: `recurring_expenses.bills_due`, the card's own test (#1608), once a day due
    (#2006), so a weekly bill is in it once for each week and one on its day stays until it books.

    ONE PRICE PER BILL (#1453). `recurring_expenses.projected_bill` is the Safe-to-spend card's
    rule — the last amount when it rose, or when the reader keeps a profile for the charge — in the
    base, as the card reads it. A bill nobody could convert stays in the list withheld (None): the
    total it joins is withheld, never computed without it.
    """
    from app.services import recurring_expenses

    # A loan's or a mortgage's instalment is among them, as on the card (#2859, item 3).
    groups = await recurring_expenses.detect_recurring_expenses(db, reference=today, loan_payments=True)
    profiled = {
        (row.key_kind, row.key_value)
        for row in (await db.execute(select(SubscriptionProfile.key_kind, SubscriptionProfile.key_value))).all()
    }
    # Not a bill the reader paused or canceled (#2825, TIME-3), until the bank books it again.
    stopped = await recurring_expenses.stopped_by_reader(db, groups)
    return [
        (
            bill,
            recurring_expenses.projected_bill(
                bill, has_profile=(bill.key_kind, bill.key_value) in profiled
            ),
        )
        for group in groups
        if (group.key_kind, group.key_value) not in stopped
        for bill, _day in recurring_expenses.bills_due(
            group, today=today, until=until, has_profile=(group.key_kind, group.key_value) in profiled
        )
    ]


async def _category_labels(db: AsyncSession) -> dict[str, str]:
    """Category id → its stored name, for the rows a category answer names."""
    rows = (await db.execute(select(Category.id, Category.name))).all()
    return {str(cid): str(name) for cid, name in rows}


def _ranked_in_base(totals: dict[str, Money | None]) -> list[tuple[str, Money | None]]:
    """Largest first with ties on the id, the tiebreak every category ranking uses (#514), decided
    in whole minor units of the base (#1849). A total nobody could convert ranks last: it is
    unknown, not small."""
    return sorted(totals.items(), key=lambda kv: (kv[1] is None, -to_minor(kv[1]) if kv[1] is not None else 0, kv[0]))


async def _category_id(db: AsyncSession, name: str) -> str | None:
    """The category a reader named: the exact name (any case) first, else the first partial match."""
    wanted = name.strip()
    cat_id = (await db.execute(
        select(Category.id).where(_name_is(Category.name, wanted)).order_by(Category.name != wanted)
    )).scalars().first()
    if cat_id is None:
        cat_id = (await db.execute(
            select(Category.id).where(_name_contains(Category.name, wanted))
        )).scalars().first()
    return None if cat_id is None else str(cat_id)


async def _branch_ids(db: AsyncSession, category_id: str) -> list[str]:
    """The category and every category under it — the branch `budget_envelopes.board_subtrees` walks."""
    return [category_id, *(await board_subtrees(db, [category_id]))[category_id]]


def _per_part(conditions: list, excluded_category_ids: Collection[str] | None) -> list:
    """``conditions`` for a split-aware sum that is handed ``excluded_category_ids``: without the
    cashflow filter's clause on the parent row, which the sum replaces part by part (#1707, the
    owner's decision of 28 September 2026 that #1580 holds). Untouched when no ids are passed,
    because then nothing else leaves those categories out."""
    return conditions if excluded_category_ids is None else _categories_per_part(conditions)


async def _category_spend_in_base(
    db: AsyncSession,
    conditions: list,
    conversion: Conversion,
    *,
    excluded_category_ids: Collection[str] | None = None,
) -> dict[str, Money | None]:
    """Spending per category in the base, as the dashboard's category card counts it (#1453, #1849).

    `money_agg.category_totals_in_base` over the outflows: converted per currency and SPLIT-AWARE, so a
    split part is spent in its own category rather than charged to the parent in full, which is what
    a grouping on `Transaction.category_id` (or on the category NAME) did. Each category is its OWN
    line of the period's spend spread over them, as a slice on the card is (V8, #1999); a named
    category's branch is `_branch_spend`. Rows without a category are left out of the slices.

    `excluded_category_ids` drops a split's PART filed under an excluded category, matching the
    board and the alert (#1580): `conditions` alone excludes a whole ROW under
    `is_excluded_from_cashflow`, but a split's other parts still had to count. With it, the
    cashflow filter's clause on the parent row is lifted (#1707), so a part filed elsewhere under
    an excluded parent counts too, as on the card.
    """
    totals = await money_agg.category_totals_in_base(
        db,
        [*_per_part(conditions, excluded_category_ids), _MONEY_OUT],
        *conversion,
        absolute=True,
        excluded_category_ids=excluded_category_ids,
        spread=True,
    )
    return {str(cid): total for cid, total in totals.items() if cid is not None}


async def _branch_spend(
    db: AsyncSession,
    category_id: str,
    conditions: list,
    conversion: Conversion,
    *,
    excluded_category_ids: Collection[str] | None = None,
) -> Money | None:
    """A NAMED category's outflows under the caller's filters, its branch folded in (#1453).

    Its own spending plus everything filed under it, one figure as the board folds an envelope
    (`board_subtrees`, each currency's total over the branch converted once, #1999), under the
    dashboard's cashflow filter the callers pass: the gross outflows on the linked accounts, so
    `category_share` divides by the Expenses KPI like by like. It is not the board's Spent: the
    board nets a refund and counts every account. What a named category cost is `_board_spend`
    (#1579). A branch with no spending is zero; a figure withheld anywhere in it stays withheld.

    `excluded_category_ids` matches `_category_spend_in_base` above (#1580, #1707): a split's part filed
    under an excluded category does not count toward the branch either, and a part filed in the
    branch under an excluded parent does.
    """
    base, quotes, prices = conversion
    folded = await money_agg.category_totals_in_base(
        db,
        [*_per_part(conditions, excluded_category_ids), _MONEY_OUT],
        base,
        quotes,
        prices,
        absolute=True,
        excluded_category_ids=excluded_category_ids,
        branches=await board_subtrees(db, [category_id]),
    )
    return folded.get(category_id, from_minor(0, base))


async def _board_spend(
    db: AsyncSession, category_id: str, date_from: date, date_to: date, conversion: Conversion
) -> Money | None:
    """What a NAMED category cost: the envelope board's Spent over the days asked about (#1579).

    The sum `budget_envelopes._sum_spending_for_month_in_base` makes for the board's row, from its parts:
    the board's spend filters on every account, a category left out of the totals left out per
    split part, net of what came back, folded over the branch (`board_subtrees`), over the asked
    days instead of one whole month. The copilot answered with `_branch_spend`, the gross outflows
    on the linked accounts, and said 190 for a month the board's row drew 170 for, a refund of 20
    netted there. A category the reader named counts even when it is left out of the totals ("how
    much did my renovation cost?"), as it did. A branch with nothing is zero; a figure withheld
    anywhere in it stays withheld.
    """
    left_out = [
        cid for cid in await budget_envelopes.cashflow_excluded_category_ids(db) if cid != category_id
    ]
    base, quotes, prices = conversion
    folded = await money_agg.category_totals_in_base(
        db,
        [
            Transaction.booking_date >= date_from,
            Transaction.booking_date <= date_to,
            *budget_envelopes._cashflow_spend_filters(categories_per_part=True),
        ],
        base,
        quotes,
        prices,
        excluded_category_ids=left_out,
        branches=await board_subtrees(db, [category_id]),
    )
    spent = folded.get(category_id, from_minor(0, base))
    return None if spent is None else from_minor(-to_minor(spent), base)


async def _board_spend_by_month(
    db: AsyncSession, category_id: str, date_from: date, date_to: date, conversion: Conversion
) -> dict[str, Money | None]:
    """`_board_spend` for every month of the days asked about, from one read: ``'YYYY-MM'`` → what
    the named category cost that month (#1597).

    The same filters, the same exclusion per split part and the same fold over the branch, through
    `money_agg.category_totals_in_base_by_month` for the whole range, so the reads do not grow with the
    months. A month holds exactly the rows `_board_spend` reads over that month's part of the range;
    a month with nothing in the branch is absent.
    """
    left_out = [
        cid for cid in await budget_envelopes.cashflow_excluded_category_ids(db) if cid != category_id
    ]
    base, quotes, prices = conversion
    per_month = await money_agg.category_totals_in_base_by_month(
        db,
        [
            Transaction.booking_date >= date_from,
            Transaction.booking_date <= date_to,
            *budget_envelopes._cashflow_spend_filters(categories_per_part=True),
        ],
        base,
        quotes,
        prices,
        excluded_category_ids=left_out,
        branches=await board_subtrees(db, [category_id]),
    )
    spent: dict[str, Money | None] = {}
    for month, folded in per_month.items():
        if category_id in folded:
            month_total = folded[category_id]
            spent[month] = None if month_total is None else from_minor(-to_minor(month_total), base)
    return spent


async def _merchant_ranking_in_base(
    db: AsyncSession,
    *,
    date_from: date,
    date_to: date,
    category_ids: list[str] | None = None,
    cashflow: bool = False,
) -> list[tuple[str, Money | None, int]]:
    """(name, paid in the base, payments) per merchant, largest first: the report's top-merchants block (#1453).

    `report_planner._dataset_top_merchants` under the report's own `spend` scope — every account, so
    a payment from a hand-kept account counts, which the payment-account filter this replaces left
    out. The name is the one the dashboard gives a merchant (`_resolve_merchant_display_maps`). The
    copilot had two cleanings of its own — `top_merchants` folded case, the breakdown behind the
    suggestion chip stripped legal suffixes — so the chip and the answer to its question could name
    two shops. ``category_ids`` narrows the rows to those categories (the row's own category: the
    report reads no split here). A merchant nobody could convert is withheld (None) and ranks last, as
    there: the report converts at `exact_figures.conversion`, as every other figure here does.
    ``cashflow`` counts under the dashboard's cashflow scope instead, the linked accounts only: the
    scope an Insights finding is counted under, so "Why?" names no shop's total over more accounts
    than the finding it explains (#1578).
    """
    from dataclasses import replace

    from app.api.v1.endpoints.dashboard import _resolve_merchant_display_maps
    from app.services import report_planner, report_scope

    scoped = (
        await report_scope.build_scope(db, report_scope.SCOPE_CASHFLOW)
        if cashflow
        else report_scope.require_scope(
            await report_scope.scope_for_datasource(db, "top_merchants"), "top_merchants"
        )
    )
    if category_ids:
        scoped = replace(
            scoped, conditions=(*scoped.conditions, Transaction.category_id.in_(category_ids))
        )
    rows = await report_planner._dataset_top_merchants(
        db=db, from_date=date_from, to_date=date_to, dimensions=["merchant"],
        metrics=["amount", "transaction_count"], merged_filters={}, scoped=scoped,
    )
    names, _websites = await _resolve_merchant_display_maps(db, {str(row["merchant"]) for row in rows})
    base = await fx.get_base_currency(db)
    return [
        (
            names.get(str(row["merchant"]), str(row["merchant"])),
            exact_figures.read(row["amount"], base),
            int(row["transaction_count"]),
        )
        for row in rows
    ]


async def _counterparty_rows(db: AsyncSession, entity: str) -> list | None:
    """The rows of the counterparty a reader named, as its own page counts them (#1453), or None.

    `counterparties.counterparty_conditions`: the stored name, internal transfers and hidden
    duplicates out. The reader's words pick the stored names: the exact name when a row carries it,
    else every name containing them.
    """
    from app.api.v1.endpoints.counterparties import counterparty_conditions

    stored = select(Transaction.counterparty_name).where(Transaction.duplicate_of_id.is_(None)).distinct()
    wanted = entity.strip()
    folded = func.unicode_lower(Transaction.counterparty_name)
    names = (await db.execute(stored.where(folded == unicode_fold(wanted)))).scalars().all()
    if not names:
        names = (await db.execute(
            stored.where(folded.like(_ilike_term(unicode_fold(wanted)), escape="\\"))
        )).scalars().all()
    found = [str(name) for name in names if name]
    return counterparty_conditions(found) if found else None


async def _payee_conditions(db: AsyncSession, entity: str) -> list | None:
    """A named payee's rows: a counterparty's as its page counts them, else a category's branch.

    "When did I last pay Albert Heijn" names a counterparty; "when did I last pay for groceries"
    names a category, and then the branch under the dashboard's cashflow filter is the reading, with
    that one category's own exclusion lifted as `spend_by_category` lifts it. None when neither exists.
    """
    rows = await _counterparty_rows(db, entity)
    if rows is not None:
        return rows
    cat_id = await _category_id(db, entity)
    if cat_id is None:
        return None
    return [
        Transaction.category_id.in_(await _branch_ids(db, cat_id)),
        *await _cashflow_filters_keep(db, keep_category_id=cat_id),
    ]


async def _payee_payment(db: AsyncSession, conditions: list, *, latest: bool) -> Transaction | None:
    """The most recent (or the first) payment among the rows ``conditions`` select, ties on the id."""
    order = (
        (Transaction.booking_date.desc(), Transaction.id.desc())
        if latest
        else (Transaction.booking_date.asc(), Transaction.id.asc())
    )
    return (await db.execute(
        select(Transaction).where(_MONEY_OUT, *conditions).order_by(*order).limit(1)
    )).scalars().first()


async def build_spending_explanation(
    db: AsyncSession,
    *,
    date_from: date,
    date_to: date,
    filters: list,
    conversion: Conversion,
    excluded_category_ids: Collection[str] | None = None,
) -> dict:
    """Causal breakdown of a period's spending vs the prior equal-length period:
    total + delta, the top category movers, the largest one-off expenses, and any
    recurring charge that newly started in the period, each amount `Money` in the base (None
    where withheld). Shared by the local ``explain_period`` intent (movers only) and the cloud
    ``explain`` tool (full)."""
    from app.services import recurring_expenses

    span = (date_to - date_from).days
    prior_to = date_from - timedelta(days=1)
    prior_from = prior_to - timedelta(days=span)
    period = [Transaction.booking_date >= date_from, Transaction.booking_date <= date_to]
    prior = [Transaction.booking_date >= prior_from, Transaction.booking_date <= prior_to]

    # Exact sums, so the three reconcile (total - prior_total == delta) with nothing rounded (#1849).
    base, quotes, prices = conversion
    total = await _sum_over_in_base(db, period, filters, income=False)
    prior_total = await _sum_over_in_base(db, prior, filters, income=False)
    delta = None if total is None or prior_total is None else total - prior_total
    txn_count = await _count_txns(db, [*period, _MONEY_OUT, *filters])

    # THE CATEGORY CARD'S FIGURES ON BOTH SIDES (#1453): split-aware per category, where a grouping
    # on `category_id` charged a split to its parent in full.
    cur_cat = await _category_spend_in_base(
        db, [*period, *filters], conversion, excluded_category_ids=excluded_category_ids
    )
    prev_cat = await _category_spend_in_base(
        db, [*prior, *filters], conversion, excluded_category_ids=excluded_category_ids
    )
    names = await _category_labels(db)
    zero = from_minor(0, base)
    sides = {cid: (cur_cat.get(cid, zero), prev_cat.get(cid, zero)) for cid in set(cur_cat) | set(prev_cat)}
    # A side withheld has no delta and no place among the movers, as its NaN had none.
    cat_deltas = sorted(
        ((cid, now - before) for cid, (now, before) in sides.items() if now is not None and before is not None),
        key=lambda x: (-abs(to_minor(x[1])), x[0]),
    )
    category_movers = [
        {
            "category": names.get(cid, "?"),
            "delta": d,
            "current": sides[cid][0],
            "previous": sides[cid][1],
        }
        for cid, d in cat_deltas if to_minor(d) != 0
    ][:_TOP_LIMIT]

    # THE THREE LARGEST, RANKED IN THE BASE (#1453): `_extreme_in_base` three times, each round leaving
    # out what the one before it found. A currency without a rate makes the ranking unanswerable,
    # so the list is withheld (None) rather than naming what could be converted.
    one_offs: list[dict] = []
    found: list[str] = []
    while len(one_offs) < 3:
        conditions = [*period, _MONEY_OUT, *filters]
        if found:
            conditions.append(Transaction.id.notin_(found))
        txn = await _extreme_in_base(db, conditions, conversion, biggest=True)
        if txn is None:
            break
        found.append(txn.id)
        one_offs.append({
            "label": (txn.counterparty_name or txn.description or "Unknown")[:60],
            "amount": _paid_in_base(txn, base, quotes, prices),
            "date": txn.booking_date.isoformat() if txn.booking_date else None,
        })
    one_offs_ranked = bool(one_offs) or txn_count == 0

    groups = await recurring_expenses.detect_recurring_expenses(db, reference=date_to)
    # A charge whose amount could not be converted still started (#1453): it keeps its row with the
    # amount withheld and ranks last.
    started = sorted(
        (g for g in groups if g.first_date and date_from <= g.first_date <= date_to),
        key=lambda g: _rank(_monthly(g)),
        reverse=True,
    )
    new_recurring = [
        {
            "label": g.label or "?",
            "monthly": _monthly(g),
            "cadence": g.cadence,
            "since": g.first_date.isoformat() if g.first_date else None,
        }
        for g in started[:3]
    ]

    return {
        "period": {"from": date_from.isoformat(), "to": date_to.isoformat()},
        "total": total,
        "prior_total": prior_total,
        "delta": delta,
        "pct": (
            math.nan
            if delta is None or prior_total is None
            else round(to_minor(delta) / to_minor(prior_total) * 100, 1)
            if to_minor(prior_total)
            else None
        ),
        "txn_count": txn_count,
        "category_movers": category_movers,
        "one_offs": one_offs if one_offs_ranked else None,
        "new_recurring": new_recurring,
        "currency": base,
    }


async def build_monthly_series(
    db: AsyncSession, *, intent: str, entity: str | None, date_from: date, date_to: date,
    filters: list, conversion: Conversion,
) -> list[tuple[str, Money | None]]:
    """A per-month series in the base for a metric over a range — for chart answers. It starts at
    the ledger's first month; a month after it with nothing booked is 0, so the line is continuous."""
    # Net worth is a STOCK, not a flow sum: its value at each month-end via the snapshot reader.
    if intent in ("net_worth", "net_worth_trend"):
        from app.services import net_worth_history

        today = today_local()
        # The history chart's series (#1559), read once, from the month of its first known day.
        history = await net_worth_history.load_history(db)
        anchor = (history.first_day or today).replace(day=1)
        eff_from = max(date_from, anchor)
        nw_points: list[tuple[str, Money | None]] = []
        yr, mo = eff_from.year, eff_from.month
        while (yr, mo) <= (date_to.year, date_to.month):
            month_end = date(yr, mo, calendar.monthrange(yr, mo)[1])
            if month_end < today:
                value = net_worth_history.resolve(history, month_end).figure
            else:
                value, _as_of = await _net_worth_as_of_in_base(db, today)
            # The MONTH stays in the series even when its figure does not: a null point still
            # occupies a date, and dropping it would close the line over a gap nobody measured.
            nw_points.append((f"{yr:04d}-{mo:02d}", value))
            mo += 1
            if mo > 12:
                mo, yr = 1, yr + 1
        return nw_points

    earliest = (await db.execute(
        select(func.min(Transaction.booking_date)).where(Transaction.duplicate_of_id.is_(None))
    )).scalar()
    if earliest is None:
        return []
    date_from = max(date_from, first_of_month(earliest))

    # A NAMED CATEGORY'S SPENDING IS THE BOARD'S, month by month (#1453, #1579): `_board_spend`, the
    # figure `spend_by_category` states, so the bars and the sentence above them agree.
    if entity and intent not in (
        "spend_at_merchant", "cashflow", "income_total", "biggest_income", "income_sources",
    ):
        cat_id = await _category_id(db, entity)
        if cat_id is not None:
            # ONE READ FOR THE WHOLE RANGE (#1597), not one per month.
            spent_by_month = await _board_spend_by_month(db, cat_id, date_from, date_to, conversion)
            nothing = from_minor(0, conversion.base)
            branch_points: list[tuple[str, Money | None]] = []
            yr, mo = date_from.year, date_from.month
            while (yr, mo) <= (date_to.year, date_to.month):
                key = f"{yr:04d}-{mo:02d}"
                branch_points.append((key, spent_by_month.get(key, nothing)))
                mo, yr = (1, yr + 1) if mo == 12 else (mo + 1, yr)
            return branch_points

    conds: list = []
    signed = intent == "cashflow"  # cashflow keeps sign (net); others use magnitude
    if intent in ("income_total", "biggest_income", "income_sources"):
        conds.append(_MONEY_IN)
    elif not signed:
        conds.append(_MONEY_OUT)  # expenses / spend (and the default)
    if entity:
        if intent == "spend_at_merchant":
            conds.append(_name_contains(Transaction.counterparty_name, entity))
        else:
            cat_ids = (await db.execute(
                select(Category.id).where(_name_contains(Category.name, entity))
            )).scalars().all()
            if cat_ids:
                conds.append(Transaction.category_id.in_(cat_ids))
            else:
                conds.append(_name_contains(Transaction.counterparty_name, entity))

    # THE MONTHS ARE `money_agg.grouped_in_base` (#1453), the fold the Safe-to-spend card's burn stands
    # on: summed per month and currency in SQL, each sum converted once.
    buckets = await money_agg.grouped_in_base(
        db,
        func.strftime("%Y-%m", Transaction.booking_date),
        Transaction.amount if signed else func.abs(Transaction.amount),
        [Transaction.booking_date >= date_from, Transaction.booking_date <= date_to, *conds, *filters],
        *conversion,
    )

    nothing = from_minor(0, conversion.base)
    points: list[tuple[str, Money | None]] = []
    yr, mo = date_from.year, date_from.month
    while (yr, mo) <= (date_to.year, date_to.month):
        points.append((f"{yr:04d}-{mo:02d}", buckets.get(f"{yr:04d}-{mo:02d}", nothing)))
        mo += 1
        if mo > 12:
            mo, yr = 1, yr + 1
    return points


async def category_spend_variation(
    db: AsyncSession, *, date_from: date, date_to: date, filters: list, conversion: Conversion,
    top: int = 6, excluded_category_ids: Collection[str] | None = None,
) -> list[dict]:
    """Rank EXPENSE categories by how much their monthly spend swings — the population std-dev of
    monthly totals in the base over the category's active window (first→last month with spend,
    interior gaps counted as 0). A steady category (e.g. a fixed mortgage) scores low; one that
    lurches between nothing and a big month scores high. Most variable first; each row has
    std/mean/min/max as `Money`, None where withheld."""
    from collections import defaultdict
    from statistics import pstdev

    from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED

    # THE CATEGORY CARD'S MONTHS (#1453): each month's spending per category as `_category_spend_in_base`
    # counts it, split-aware. ONE READ FOR THE WHOLE RANGE (#1597):
    # `money_agg.category_totals_in_base_by_month`.
    per_month = await money_agg.category_totals_in_base_by_month(
        db,
        [
            Transaction.booking_date >= date_from,
            Transaction.booking_date <= date_to,
            *_per_part(filters, excluded_category_ids),
            _MONEY_OUT,
        ],
        *conversion,
        absolute=True,
        excluded_category_ids=excluded_category_ids,
        spread=True,
    )
    months: list[str] = []
    by_cat: dict[str, dict[str, Money | None]] = defaultdict(dict)
    yr, mo = date_from.year, date_from.month
    while (yr, mo) <= (date_to.year, date_to.month):
        key = f"{yr:04d}-{mo:02d}"
        months.append(key)
        for cid, total in per_month.get(key, {}).items():
            if cid is not None and cid not in (CAT_UNCATEGORIZED, CAT_INTERNAL):
                by_cat[str(cid)][key] = total
        mo, yr = (1, yr + 1) if mo == 12 else (mo + 1, yr)
    if not by_cat:
        return []

    names: dict[str, str] = dict((await db.execute(select(Category.id, Category.name))).all())
    out: list[dict] = []
    for cid, buckets in by_cat.items():
        active = sorted(buckets)
        if len(active) < 2 or active[0] not in months or active[-1] not in months:
            continue
        window = months[months.index(active[0]): months.index(active[-1]) + 1]
        nothing = from_minor(0, conversion.base)
        series = [buckets.get(m, nothing) for m in window]
        if any(month is None for month in series):
            # A month nobody could convert has no spread (#1453): `pstdev` raises on it. The category
            # keeps its row with its figures withheld, and ranks last below.
            out.append({
                "category": names.get(cid, cid), "std": None, "mean": None,
                "min": None, "max": None, "months": len(series),
            })
            continue
        # Exact months; the spread and the mean each rounded once, onto the base's grid (#1849).
        measured = [month.amount for month in series if month is not None]
        out.append({
            "category": names.get(cid, cid),
            "std": round_money(pstdev(measured), conversion.base),
            "mean": divide(Money(sum(measured), conversion.base), len(measured)),
            "min": Money(min(measured), conversion.base),
            "max": Money(max(measured), conversion.base),
            "months": len(series),
        })
    # A swing nobody could convert ranks last: it is unknown, not steady.
    out.sort(key=lambda r: _rank(r["std"]), reverse=True)
    return out[:top]


async def spend_breakdown(
    db: AsyncSession, *, category: str | None, date_from: date, date_to: date, top: int = 6,
) -> list[dict]:
    """Spend per merchant within a category over a period — for a 'how is my X split between …'
    proportion (pie) chart. The slices are the report's top-merchants rows, named as the dashboard
    names a merchant (`_merchant_ranking_in_base`, #1453); a named category is its whole branch. The long
    tail rolls into an 'Other' slice. Returns the slices (label/value), or [] when a named category
    isn't found.

    ONE NAMING FOR THE CHIP AND THE ANSWER. This cleaned and merged names its own way (payment
    metadata, a legal suffix, case) while `top_merchants` folded case only, so the suggestion chip
    built from here and the answer to the question it asks could name two different shops. Both read
    the report now. What that costs, stated: the report keys a merchant on its cleaned bank label, so
    two spellings of one party ("Picnic BV", "Picnic") stay two rows, as they are in the report.
    """
    cat_ids: list[str] = []
    if category:
        matched = [
            str(cid)
            for cid in (await db.execute(
                select(Category.id).where(_name_contains(Category.name, category))
            )).scalars().all()
        ]
        if not matched:
            return []
        subtrees = await board_subtrees(db, matched)
        cat_ids = sorted({*matched, *(member for members in subtrees.values() for member in members)})
    items = [
        (name, value)
        for name, value, _count in await _merchant_ranking_in_base(
            db, date_from=date_from, date_to=date_to, category_ids=cat_ids or None
        )
    ]
    out: list[dict] = [{"label": n, "value": v} for n, v in items[:top]]
    if len(items) > top:
        base = await fx.get_base_currency(db)
        out.append({"label": "Other", "value": _total((v for _, v in items[top:]), base)})
    return out


async def execute_query(db: AsyncSession, query: AssistantQuery, *, source: str) -> AssistantAnswer:
    """Answer a resolved query, and let no figure leave here that could not be converted.

    Sixteen folds inside `_execute_query` can yield not-a-number, one per currency without a rate.
    Catching each of them separately would be sixteen chances to forget one, and the last of them
    would still hand the reader an answer sentence built around a figure. So the refusal is made
    once, here, where every intent's answer passes through: a non-finite figure becomes null, and
    the currencies responsible are named beside it. The frontend has one rule to follow instead of
    sixteen, and a new intent inherits the refusal without knowing it exists.
    """
    # "This month" and "last month" are the calendar months `period_for_label` gives: the period the
    # dashboard opens on, also with the salary cycle on (#1579).
    answer = await _execute_query(db, query, source=source)
    if (
        _withheld(answer.value)
        or any(_withheld(r.amount) for r in answer.rows)
        or any(_withheld(p.value) for p in answer.series)
    ):
        answer.value = None if _withheld(answer.value) else answer.value
        for row in answer.rows:
            row.amount = None if _withheld(row.amount) else row.amount
        for point in answer.series:
            point.value = None if _withheld(point.value) else point.value
        answer.unconvertible_currencies = await _currencies_without_rate(db)
    return answer


def _withheld(figure: AnswerFigure | None) -> bool:
    """Whether an answer's figure is the NaN `_figure` marks a withheld one with."""
    return isinstance(figure, float) and not math.isfinite(figure)


def _held(figure: AnswerFigure | None) -> Money | None:
    """The amount an answer's figure holds; None where it is withheld."""
    return figure if isinstance(figure, Money) else None


def _rank(figure: AnswerFigure | None) -> tuple[bool, Decimal]:
    """Sort key, largest first under ``reverse=True``, for a row whose value may be unanswerable.

    An unknown amount is not a small one. Sorting on not-a-number left the order to whatever the
    database happened to return — "your biggest expense" was then simply the wrong transaction.
    Unknown ranks last, explicitly; an amount is weighed exactly.
    """
    if isinstance(figure, Money):
        return True, figure.amount
    if figure is None or _withheld(figure):
        return False, Decimal(0)
    return True, Decimal(figure)


async def _currencies_without_rate(db: AsyncSession) -> list[str]:
    """Which held currencies the copilot's one conversion has no quote or price for (#1453, #1849).

    The held currencies are `fx_health.foreign_currencies_held`, the summary's, over every table that
    carries a currency: transactions, accounts, manual assets and investments. A rate typed without
    an ECB quote withholds every figure here (`exact_figures.conversion`), so it is named as well.
    """
    from app.services import fx_health

    _base, quotes, prices = await exact_figures.conversion(db)
    held = await fx_health.foreign_currencies_held(db)
    return sorted(code for code in held if code not in quotes and code not in prices)


async def _naming_the_withheld(
    db: AsyncSession, answer: AssistantAnswer, members: Iterable[Money | None]
) -> AssistantAnswer:
    """``answer`` naming the currencies when a member of its ranking is withheld, a member cut too."""
    if any(member is None for member in members):
        answer.unconvertible_currencies = await _currencies_without_rate(db)
    return answer


async def _boards(
    db: AsyncSession, month_keys: list[str]
) -> tuple[dict[str, dict[str, budget_rollover.DerivedMonthInBase]], dict[str, str]]:
    """The envelope board's rows for each of ``month_keys``, keyed by month, and their category names.

    The copilot's three budget answers read these instead of computing their own figure (#1334): the
    board is the one definition of what an envelope has spent and what is still available — the
    branch folded in, refunds netted, splits followed, the month's carry-in counted. Read-only.
    """
    # The board's months with the standing budget for a month without an envelope row — the one
    # definition Welzijn and Reports read as well (`boards_with_standing_budgets`, #1335), at the
    # exact conversion: one conversion per answer (#1849).
    boards = await budget_rollover.boards_with_standing_budgets(
        db, month_keys=month_keys, conversion=await exact_figures.conversion(db)
    )
    ids = list({cid for board in boards.values() for cid in board})
    cats = (await db.execute(select(Category.id, Category.name).where(Category.id.in_(ids)))).all() if ids else []
    return boards, {str(cid): str(name) for cid, name in cats}


async def _board_this_month(
    db: AsyncSession,
) -> tuple[dict[str, budget_rollover.DerivedMonthInBase], dict[str, str]]:
    month_key = month_key_for_date(today_local())
    boards, names = await _boards(db, [month_key])
    return boards[month_key], names


#: Answers that are today's figure whatever was asked, and the period each is dated with (#2108, #2147, #2168).
_TODAYS_FIGURES = {
    "net_worth": "today", "account_balance": "today", "account_list": "today", "goal_progress": "today",
    "time_to_goal": "today", "subscriptions_total": "this_month", "biggest_subscription": "this_month",
    "recurring_cost": "this_month", "recurring_count": "this_month", "recurring_expense_count": "this_month",
    "biggest_change": "this_month", "upcoming_bills": "this_month", "forecast_month": "this_month",
    "safe_to_spend": "this_month", "remaining_budget": "this_month", "save_tips": "this_month",
    "average_spend": "this_month",
}


async def _execute_query(db: AsyncSession, query: AssistantQuery, *, source: str) -> AssistantAnswer:
    filters = await _cashflow_filters(db)
    # Split-aware readers below need the SET too, not just the row-level filter above (#1580): a
    # split's other parts still have to count when only one part is filed under an excluded category.
    excl_ids = await _cashflow_excluded_category_ids(db)
    conversion = await exact_figures.conversion(db)
    base_code = conversion.base
    zero = from_minor(0, base_code)
    base = {
        "understood": True,
        "currency": base_code,
        "intent": query.intent,
        "entity": query.entity,
        "period_label": query.period_label,
        "date_from": query.date_from,
        "date_to": query.date_to,
        "source": source,
    }
    if running := _TODAYS_FIGURES.get(query.intent):
        running_from, running_to = period_for_label(running, today_local())
        base.update(period_label=running, date_from=running_from, date_to=running_to)
    period = [
        Transaction.booking_date >= query.date_from,
        Transaction.booking_date <= query.date_to,
    ]

    if query.intent == "net_worth":
        today = today_local()
        value, as_of = await _net_worth_as_of_in_base(db, today)
        return AssistantAnswer(
            **base,
            # NaN, not None, when withheld, so `execute_query` names the currency beside the absence
            # as it does for every other figure (#1453).
            value=_figure(value),
            # Only when it is not today: the present tense already dates a figure that is current,
            # and a redundant date in prose reads as a hedge.
            as_of=as_of if as_of is not None and as_of != today else None,
        )

    if query.intent == "income_total":
        earned = await _sum_over_in_base(db, period, filters, income=True)
        count = await _count_txns(db, [*period, _MONEY_IN, *filters])
        return AssistantAnswer(**base, value=_figure(earned), txn_count=count)

    if query.intent == "expense_total":
        spent = await _sum_over_in_base(db, period, filters, income=False)
        count = await _count_txns(db, [*period, _MONEY_OUT, *filters])
        return AssistantAnswer(**base, value=_figure(spent), txn_count=count)

    if query.intent == "cashflow":
        # THE DASHBOARD'S CASHFLOW FIGURE (#1453): `cashflow.compute_cashflow_in_base` over the same
        # period and the same external-cashflow filter the KPI row uses, instead of its two halves
        # added up here. Withheld (NaN) when either half could not be converted.
        from app.services import cashflow as cashflow_service

        kpis = await cashflow_service.compute_cashflow_in_base(
            db, base_conditions=[*period, *filters], base=base_code, quotes=conversion.quotes,
            coin_prices=conversion.coin_prices,
        )
        count = await _count_txns(db, [*period, or_(Transaction.amount_minor != 0, Transaction.amount_minor.is_(None)), *filters])
        return AssistantAnswer(**base, value=_figure(kpis.cashflow), txn_count=count)

    if query.intent == "top_categories":
        # THE CATEGORY CARD'S RANKING (#1453): split-aware per category, ties on the id.
        names = await _category_labels(db)
        ranked = _ranked_in_base(
            await _category_spend_in_base(db, [*period, *filters], conversion, excluded_category_ids=excl_ids)
        )
        out = [AssistantRow(label=names.get(cid, cid), amount=_figure(v)) for cid, v in ranked[:_TOP_LIMIT]]
        count = await _count_txns(db, [*period, _MONEY_OUT, Transaction.category_id.is_not(None), *filters])
        return await _naming_the_withheld(
            db, AssistantAnswer(**base, rows=out, value=out[0].amount if out else zero, txn_count=count),
            (v for _cid, v in ranked),
        )

    if query.intent == "top_merchants":
        # THE REPORT'S TOP-MERCHANTS BLOCK (#1453), named as the dashboard names a merchant — see
        # `_merchant_ranking_in_base`. A payment from a hand-kept account counts, as it does there.
        merchants = await _merchant_ranking_in_base(db, date_from=query.date_from, date_to=query.date_to)
        out = [AssistantRow(label=name, amount=_figure(value)) for name, value, _count in merchants[:_TOP_LIMIT]]
        return await _naming_the_withheld(
            db,
            AssistantAnswer(**base, rows=out, value=out[0].amount if out else zero,
                            txn_count=sum(count for _name, _value, count in merchants)),
            (value for _name, value, _count in merchants),
        )

    if query.intent == "spend_by_category":
        cat_id = await _category_id(db, query.entity) if query.entity else None
        if cat_id is None:
            return AssistantAnswer(understood=False, currency=base_code)
        # THE BOARD'S SPENT OVER THE ASKED DAYS (#1579), see `_board_spend`: the branch, split-aware,
        # net of refunds, on every account, and a category the reader named counts even when it is
        # left out of the totals (e.g. Verbouwing), so "how much did my renovation cost?" still has
        # a figure. The count is the branch's rows under the board's filters.
        total = await _board_spend(db, cat_id, query.date_from, query.date_to, conversion)
        branch = await _branch_ids(db, cat_id)
        conds = [
            *period,
            Transaction.category_id.in_(branch),
            *budget_envelopes._cashflow_spend_filters(categories_per_part=True),
        ]
        return AssistantAnswer(**base, value=_figure(total), txn_count=await _count_txns(db, conds))

    if query.intent == "spend_at_merchant":
        if not query.entity:
            return AssistantAnswer(understood=False, currency=base_code)
        # THE COUNTERPARTY PAGE'S ROWS (#1453): its stored name, every account the reader has not
        # hidden (#1621), internal transfers and hidden duplicates out, converted per currency. A
        # named counterparty is an explicit request, so no category exclusion hides it.
        payee = await _counterparty_rows(db, query.entity)
        if payee is None:
            return AssistantAnswer(understood=False, currency=base_code)
        paid = [*period, _MONEY_OUT, *payee]
        paid_total = await money_agg.sum_amount_in_base(db, paid, *conversion, absolute=True)
        return AssistantAnswer(**base, value=_figure(paid_total), txn_count=await _count_txns(db, paid))

    if query.intent == "biggest_expense":
        paid = [*period, _MONEY_OUT, *filters]
        txn = await _extreme_in_base(db, paid, conversion, biggest=True)
        if txn is None:
            # Withheld where a currency has no rate (NaN, named beside it), never a biggest of 0.
            return AssistantAnswer(**base, value=math.nan if await _count_txns(db, paid) else zero)
        label = (txn.counterparty_name or txn.description or "Unknown")[:60]
        amount = _figure(_paid_in_base(txn, *conversion))
        return AssistantAnswer(
            **{**base, "entity": label},
            value=amount,
            rows=[AssistantRow(label=label, amount=amount)],
        )

    if query.intent == "biggest_income":
        received = [*period, _MONEY_IN, *filters]
        txn = await _extreme_in_base(db, received, conversion, biggest=False)
        if txn is None:
            return AssistantAnswer(**base, value=math.nan if await _count_txns(db, received) else zero)
        label = (txn.counterparty_name or txn.description or "Unknown")[:60]
        amount = _figure(_paid_in_base(txn, *conversion))
        return AssistantAnswer(
            **{**base, "entity": label},
            value=amount,
            rows=[AssistantRow(label=label, amount=amount)],
        )

    if query.intent == "account_balance":
        # "WHAT IS MY BALANCE", WITH NO ACCOUNT NAMED, IS THE AVAILABLE BUFFER (#1453): the payment
        # accounts the Safe-to-spend card sums (`_payment_buffer`), never a third definition of
        # balance. NAMING an account is a different question and gets that account's own balance.
        if not query.entity:
            return AssistantAnswer(**base, value=_figure(await _payment_buffer(db)))
        stmt = select(
            Account.currency,
            Account.balance_minor,
            Account.manual_account_kind,
            Account.is_manual,
            Account.balance_source,
        ).where(
            # The accounts every total adds up (#1738): a hidden account whose name also matches
            # is not part of the reader's balance.
            Account.counts_in_totals(),
            _name_contains(Account.name, query.entity),
        )
        bal_rows = (await db.execute(stmt)).all()
        # No account by that name has no balance, not one of 0 (#2147).
        if not bal_rows:
            return AssistantAnswer(understood=False, currency=base_code)
        # Each balance exactly, each currency's total converted once; a withheld one withholds it.
        balances = [
            card_balance.measured_money(b, (cur or base_code).upper(), k, is_manual=bool(m), source=src)
            for cur, b, k, m, src in bal_rows
        ]
        held = None if None in balances else fx.sum_to_base(
            [b for b in balances if b is not None], *conversion
        )
        return AssistantAnswer(**base, value=_figure(held))

    if query.intent == "transaction_count":
        count = (await db.execute(
            select(func.count()).select_from(Transaction).where(*period, *filters)
        )).scalar() or 0
        return AssistantAnswer(**base, value=count)

    if query.intent == "subscriptions_total":
        from app.services import recurring_expenses

        groups = await recurring_expenses.detect_recurring_expenses(db, reference=today_local(), active_only=True)
        overrides = await recurring_expenses.tab_overrides(db)
        subs = [g for g in groups if recurring_expenses.effective_tab(g, overrides) == "subscriptions"]
        # THE CARD'S SUBSCRIPTIONS TOTAL (#1453): every active item on its Subscriptions tab, and no
        # total when one is withheld (`sumOrNull`); that one's row is shown past the top five (#2164).
        monthly = [_monthly(g) for g in subs]
        name = await _card_names(db, subs)
        rows = sorted(
            (
                AssistantRow(label=name(g), amount=_figure(amount))
                for g, amount in zip(subs, monthly, strict=True)
            ),
            key=lambda r: _rank(r.amount),
            reverse=True,
        )
        shown = [*rows[:_TOP_LIMIT], *(row for row in rows[_TOP_LIMIT:] if _withheld(row.amount))]
        return AssistantAnswer(**base, value=_figure(_total(monthly, base_code)), rows=shown)

    if query.intent == "savings_rate":
        # A multi-month span that ends today is skewed by the partial current month (no salary yet),
        # so it uses a normal month, as the dashboard does. this_month and closed periods use actuals.
        _cur_month_start = today_local().replace(day=1)
        if query.date_to >= today_local() and query.date_from < _cur_month_start:
            # A normal month (#1453): the forecast card's income, not every credit of six months,
            # and the Safe-to-spend card's monthly burn, not a restatement of it.
            income = await _income_baseline(db)
            expense = await _monthly_burn(db)
        else:
            income = await _sum_over_in_base(db, period, filters, income=True)
            expense = await _sum_over_in_base(db, period, filters, income=False)
        # No income has no rate: null, the cards' dash, never 0 % (#2010). A withheld side is not a
        # side of zero, so the refusal travels (#1453); the ratio is taken of whole minor units.
        if income is not None and to_minor(income) <= 0:
            return AssistantAnswer(**base, value=None)
        rate = (
            math.nan
            if income is None or expense is None
            else (to_minor(income) - to_minor(expense)) / to_minor(income) * 100
        )
        return AssistantAnswer(**base, value=round(rate, 1))

    if query.intent == "average_spend":
        # The Safe-to-spend card's monthly burn, read from the card (#1453).
        return AssistantAnswer(**base, value=_figure(await _monthly_burn(db)))

    if query.intent == "financial_health":
        # THE BOARD'S SCORE, NOT A VERDICT OF OUR OWN (#1453), from the endpoint the board reads: the
        # total is the value, the grade the entity, the four parts of 25 the rows. A score withheld
        # for want of measurable parts stays withheld (None), as the tile draws its dash.
        from app.api.v1.endpoints.dashboard import get_financial_health

        health = await get_financial_health(from_date=query.date_from, to_date=query.date_to, db=db)
        score = health.total
        part_labels = {
            "goals": "Savings goals",
            "budget": "Budget adherence",
            "networth": "Net worth growth",
            "fixed_costs": "Fixed-cost ratio",
        }
        rows = [AssistantRow(label="Financial well-being", amount=score, key="health_score", unit="count")]
        rows += [
            AssistantRow(
                label=part_labels.get(part.key, part.key),
                amount=part.score if part.available else None,
                key=f"health_{part.key}",
                unit="count",
            )
            for part in health.components
        ]
        return AssistantAnswer(**{**base, "entity": health.grade}, value=score, rows=rows)

    if query.intent == "budget_status":
        # THE MONTHS ASKED (#2010), read as Welzijn and Reports read a period: each month's spent added,
        # against the first month's carry-in plus every month's assignment. Past two years, the health
        # score's limit, or in a year the board cannot name (#1801), the period is refused.
        try:
            months = budget_rollover.month_range(
                month_key_for_date(query.date_from), month_key_for_date(query.date_to)
            )
        except ValueError:
            months = []
        if not 0 < len(months) <= 24:
            return AssistantAnswer(understood=False, currency=base_code)
        boards, names = await _boards(db, months)
        # OF WHAT THE ENVELOPE HAD, OVER EVERY ROW THE BOARD DRAWS (#1579): carried in plus assigned,
        # an envelope living on its carry-over included; read onto the base's grid and added exactly,
        # the percentages taken of whole minor units (#1849).
        spent_of: dict[str, Money | None] = {}
        ceilings: dict[str, Money | None] = {}
        for index, month in enumerate(months):
            for cid, m in boards[month].items():
                spent_of[cid] = exact_figures.total((spent_of.get(cid, zero), m.spent_amount), base_code)
                carried_in = m.opening_balance if index == 0 else zero
                ceilings[cid] = exact_figures.total((ceilings.get(cid, zero), carried_in, m.budgeted_amount), base_code)
        total_budget = _total(ceilings.values(), base_code)
        total_spent = _total(spent_of.values(), base_code)
        # A withheld ceiling is not a ceiling of zero, and the answer would say 0 %.
        pct = (
            math.nan
            if total_budget is None or total_spent is None
            else (to_minor(total_spent) / to_minor(total_budget) * 100) if to_minor(total_budget) > 0 else 0.0
        )
        rows = sorted(
            (
                AssistantRow(
                    label=names.get(cid, cid),
                    amount=(
                        math.nan
                        if ceiling is None or spent_of[cid] is None
                        else round(to_minor(spent_of[cid]) / to_minor(ceiling) * 100, 0)
                    ),
                    unit="percent",
                )
                for cid, ceiling in ceilings.items()
                # A ceiling at or below zero has no percentage; the row's meter draws none either.
                if ceiling is None or to_minor(ceiling) > 0
            ),
            key=lambda r: _rank(r.amount),
            reverse=True,
        )[:_TOP_LIMIT]
        return AssistantAnswer(**base, value=round(pct, 0), rows=rows)

    if query.intent == "forecast_month":
        # THE CARD'S FORECAST, NOT A SECOND ONE (#1398): one-off receipts stay out, and the headline
        # follows forecast-card.tsx (the owner's ruling of 2026-08-04). A figure the card withholds
        # stays NaN, so `execute_query` withholds it.
        figures = await build_month_forecast(db, today_local())
        exact = figures.exact
        if figures.balance is not None and figures.projected is not None:
            month_end_answer = figures.projected
        else:
            month_end_answer = exact.projected_net_worth
        rows = [
            AssistantRow(label="Projected income", amount=_figure(exact.projected_income), key="proj_income", unit="eur"),
            AssistantRow(label="Projected expenses", amount=_figure(exact.projected_expenses), key="proj_expenses", unit="eur"),
        ]
        return AssistantAnswer(**base, value=_figure(month_end_answer), rows=rows)

    if query.intent == "recurring_cost":
        from app.services import recurring_expenses

        groups = await recurring_expenses.detect_recurring_expenses(db, reference=today_local())
        name = await _card_names(db, groups)
        target = (query.entity or "").lower().strip()
        if target:
            for g in groups:
                hay = f"{g.label or ''} {name(g)} {g.category_name or ''}".lower()
                if target in hay or any(t in _tokens(hay) for t in _tokens(target)):
                    # An amount nobody could convert is withheld, never raised on (#1453).
                    return AssistantAnswer(
                        **{**base, "entity": name(g) if g.label else query.entity},
                        value=_figure(_monthly(g)),
                    )
            # Fallback: a matching category's usual month (#1453) — its BRANCH, split-aware, per month
            # over the six complete months before this one, through the forecast's robust baseline.
            cat_id = await _category_id(db, query.entity)
            if cat_id is not None:
                start = today_local().replace(day=1)
                per_month: list[Money | None] = []
                for _ in range(6):
                    end = start - timedelta(days=1)
                    start = end.replace(day=1)
                    spent = await _branch_spend(
                        db, cat_id,
                        [Transaction.booking_date >= start, Transaction.booking_date <= end, *filters],
                        conversion,
                        excluded_category_ids=excl_ids,
                    )
                    # Only the months the branch was paid in, as the per-month grouping this replaces
                    # saw only months with rows; `!= 0` keeps a withheld month, which the baseline
                    # then refuses whole.
                    if spent is None or to_minor(spent) != 0:
                        per_month.append(spent)
                usual = _baseline_expenses_in_base(per_month, base_code)
                return AssistantAnswer(**base, value=_figure(usual))
            # Or the latest payment to that counterparty, as its page counts the rows, IN THE BASE (#1453).
            payee = await _counterparty_rows(db, query.entity)
            txn = None if payee is None else await _payee_payment(db, payee, latest=True)
            if txn is not None:
                return AssistantAnswer(**base, value=_figure(_paid_in_base(txn, *conversion)))
            # A named recurring cost that matched nothing → let the caller retry.
            return AssistantAnswer(understood=False, currency=base_code)
        # No entity → the TOTAL monthly recurring burden (fixed costs + subscriptions), with a
        # breakdown. Active groups only, so a cancelled charge does not inflate the total.
        active = [g for g in groups if getattr(g, "is_active", True)]
        rows = sorted(
            (AssistantRow(label=name(g), amount=_figure(_monthly(g))) for g in active),
            key=lambda r: _rank(r.amount),
            reverse=True,
        )[:_TOP_LIMIT]
        return AssistantAnswer(**base, value=_figure(_total((_monthly(g) for g in active), base_code)), rows=rows)

    if query.intent == "compare_spending":
        # THE KPI BAND'S MONTH ON MONTH (#1579). The month to date is set against the same days of the
        # month before, the day capped at that month's last (#1080), and a finished month against the
        # whole month before it. Any other period is set against the span just before it.
        today = today_local()
        prev_to = query.date_from - timedelta(days=1)
        prev_from = prev_to.replace(day=1)
        if query.date_from == first_of_month(today) and query.date_to == today:
            prev_to = prev_to.replace(day=min(today.day, prev_to.day))
        elif query.date_from.day != 1 or query.date_to != month_bounds_inclusive(query.date_from)[1]:
            prev_from = prev_to - timedelta(days=(query.date_to - query.date_from).days)
        # A WINDOW THE LEDGER DOES NOT REACH IS NOT ONE OF ZERO (#1538): where the window's month is
        # before the cashflow's first whole month, the band's floor, the band leaves its pill out, and
        # the previous side is withheld here, in every shape. A hand-kept row moves neither (#1975).
        first_whole = await observed_months.first_whole_month(db, filters)
        measured = first_whole is not None and first_whole <= prev_from
        current = await _sum_over_in_base(db, period, filters, income=False)
        prev_period = [Transaction.booking_date >= prev_from, Transaction.booking_date <= prev_to]
        previous = await _sum_over_in_base(db, prev_period, filters, income=False) if measured else None
        change = None if current is None or previous is None else current - previous
        rows = [
            AssistantRow(label="This period", amount=_figure(current), key="current_spend", unit="eur"),
            AssistantRow(
                label="Previous period", amount=_figure(previous) if measured else None,
                key="previous_spend", unit="eur",
            ),
        ]
        return AssistantAnswer(**base, value=_figure(change) if measured else None, rows=rows)

    if query.intent == "last_payment":
        # THE COUNTERPARTY PAGE'S ROWS (#1453), or the named category's branch — `_payee_conditions`.
        # With nothing named, a payment is what the dashboard's cashflow counts.
        payee = await _payee_conditions(db, query.entity) if query.entity else filters
        txn = None if payee is None else await _payee_payment(db, payee, latest=True)
        if txn is None:
            return AssistantAnswer(understood=False, currency=base_code)
        name = (txn.counterparty_name or txn.description or query.entity or "Unknown")[:60]
        return AssistantAnswer(
            **{**base, "entity": name, "period_label": "custom",
               "date_from": txn.booking_date, "date_to": txn.booking_date},
            value=_figure(_paid_in_base(txn, *conversion)),
        )

    if query.intent == "safe_to_spend":
        # THE CARD ITSELF (#1836): its buffer, its bills and what is open on the credit cards, never
        # a sum of our own. A figure the card withholds arrives as NaN, and `execute_query`
        # withholds it here too, naming the currencies (#1349).
        card = await _safe_to_spend_card(db)
        rows = [
            AssistantRow(label="Buffer", amount=_figure(card.buffer), key="buffer", unit="eur"),
            AssistantRow(
                label="Upcoming bills", amount=_figure(card.upcoming_bills), key="upcoming_bills", unit="eur"
            ),
        ]
        # The card's own line, only where there is a card, as the card's trace has its step.
        if card.cards:
            rows.append(AssistantRow(
                label="Card balances due", amount=_figure(card.card_balances_due),
                key="card_balances_due", unit="eur",
            ))
        return AssistantAnswer(**base, value=_figure(card.safe_to_spend), rows=rows)

    if query.intent == "save_tips":
        from app.services import recurring_expenses

        today = today_local()
        tips: list[AssistantRow] = []
        groups = await recurring_expenses.detect_recurring_expenses(db, reference=today, active_only=True)
        # Only the Subscriptions tab, filed by the card's rule, the reader's own choice included (#1338).
        overrides = await recurring_expenses.tab_overrides(db)
        # An amount nobody could convert is withheld and ranks last, never raised on (#1453).
        subs = sorted(
            [g for g in groups if recurring_expenses.effective_tab(g, overrides) == "subscriptions"],
            key=lambda g: _rank(_monthly(g)),
            reverse=True,
        )
        unknown = any(_monthly(g) is None for g in subs)
        subs = subs[:3]
        name = await _card_names(db, subs)
        for g in subs:
            tips.append(AssistantRow(label=name(g), amount=_figure(_monthly(g)), unit="eur"))
        # An envelope in the red is the board's own figure (#1334): available below zero, counted as
        # the board counts it, on every row the board draws (#1579); one withheld may be in the red.
        board, names = await _board_this_month(db)
        for cid, m in board.items():
            short = exact_figures.read(m.available, base_code)
            if short is None or to_minor(short) < 0:
                tips.append(AssistantRow(
                    label=names.get(cid, cid), amount=_figure(None if short is None else zero - short), unit="eur"
                ))
        unknown = unknown or any(_withheld(r.amount) for r in tips)
        tips = sorted(tips, key=lambda r: _rank(r.amount), reverse=True)[:_TOP_LIMIT]
        saved = None if unknown else _total((_held(r.amount) for r in tips), base_code)
        return AssistantAnswer(**base, value=_figure(saved), rows=tips)

    if query.intent == "month_summary":
        income = await _sum_over_in_base(db, period, filters, income=True)
        expense = await _sum_over_in_base(db, period, filters, income=False)
        net = None if income is None or expense is None else income - expense
        # The category card's figures (#1453): split-aware per category, ties on the id.
        cat_totals = await _category_spend_in_base(db, [*period, *filters], conversion, excluded_category_ids=excl_ids)
        rows = [
            AssistantRow(label="Income", amount=_figure(income), key="income", unit="eur"),
            AssistantRow(label="Expenses", amount=_figure(expense), key="expenses", unit="eur"),
            AssistantRow(label="Net", amount=_figure(net), key="net", unit="eur"),
        ]
        # A month holding a category nobody could convert has no "biggest" to name; the expense
        # total above is withheld for the same row, and names the currency.
        if cat_totals and None not in cat_totals.values():
            top_id, top_val = _ranked_in_base(cat_totals)[0]
            names = await _category_labels(db)
            rows.append(AssistantRow(label=names.get(top_id, top_id), amount=_figure(top_val), unit="eur"))
        return AssistantAnswer(**base, value=_figure(net), rows=rows)

    if query.intent == "biggest_change":
        month_start = today_local().replace(day=1)
        prev_end = month_start - timedelta(days=1)
        prev_start = prev_end.replace(day=1)
        # A MONTH THE LEDGER DID NOT REACH IS NOT ONE OF ZERO, as in `compare_spending` (#1538, #2147).
        first_whole = await observed_months.first_whole_month(db, filters)
        if first_whole is None or first_whole > prev_start:
            return AssistantAnswer(**base, value=None)
        # THE CATEGORY CARD'S FIGURES ON BOTH SIDES (#1453): split-aware per category.
        cur = await _category_spend_in_base(
            db,
            # THIS MONTH IS THE ELAPSED PART OF IT: the other side is a FINISHED month.
            [Transaction.booking_date >= month_start, Transaction.booking_date <= today_local(), *filters],
            conversion,
            excluded_category_ids=excl_ids,
        )
        prev = await _category_spend_in_base(
            db, [Transaction.booking_date >= prev_start, Transaction.booking_date <= prev_end, *filters],
            conversion,
            excluded_category_ids=excl_ids,
        )
        names = await _category_labels(db)
        # Exact, in whole minor units; equal moves are ordered on the id. A side withheld is a move
        # nobody can size, which ranks last and leaves the biggest change unanswerable, never 0.
        deltas = [
            (cid, exact_figures.difference(cur.get(cid, zero), prev.get(cid, zero))) for cid in set(cur) | set(prev)
        ]
        deltas.sort(key=lambda x: (x[1] is None, -abs(to_minor(x[1])) if x[1] is not None else 0, x[0]))
        rows = [
            AssistantRow(label=names.get(cid, "?"), amount=_figure(d), unit="eur")
            for cid, d in deltas[:_TOP_LIMIT] if d is None or to_minor(d) != 0
        ]
        unknown = any(d is None for _cid, d in deltas)
        return AssistantAnswer(**base, value=math.nan if unknown else rows[0].amount if rows else zero, rows=rows)

    if query.intent == "explain_period":
        explanation = await build_spending_explanation(
            db,
            date_from=query.date_from,
            date_to=query.date_to,
            filters=filters,
            conversion=conversion,
            excluded_category_ids=excl_ids,
        )
        rows = [
            AssistantRow(label=str(m["category"]), amount=_figure(m["delta"]), unit="eur")
            for m in explanation["category_movers"]
        ]
        return AssistantAnswer(
            **base, value=_figure(explanation["total"]), rows=rows,
            txn_count=int(explanation["txn_count"]),
        )

    if query.intent == "upcoming_bills":
        today = today_local()
        month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
        # THE CARD'S PRICE FOR EACH BILL (#1334), `projected_bill`, applied in `_projected_bills` for
        # each day due (#1453). One row per bill, what its days still cost: a weekly bill was four rows
        # and pushed other bills off the list (#2116). A bill nobody could convert stays a row, shown
        # past the top five too (#2147), and makes the total unanswerable (NaN), never zero.
        priced = await _projected_bills(db, today=today, until=month_end)
        name = await _card_names(db, (g for g, _price in priced))
        per_bill: dict[tuple[str, str], tuple[str, list[Money | None]]] = {}
        for g, price in priced:
            per_bill.setdefault((g.key_kind, g.key_value), (name(g), []))[1].append(price)
        bills = [
            AssistantRow(label=label, amount=_figure(_total(prices, base_code)), unit="eur")
            for label, prices in per_bill.values()
        ]
        bills.sort(key=lambda r: _rank(r.amount), reverse=True)
        due = _total((price for _g, price in priced), base_code)
        shown = [*bills[:_TOP_LIMIT], *(row for row in bills[_TOP_LIMIT:] if _withheld(row.amount))]
        return AssistantAnswer(**base, value=_figure(due), rows=shown)

    if query.intent == "goal_progress":
        # THE GOAL CARD'S PROGRESS (#1337): the balance converted to the base before it is set against
        # a goal kept in the base. A progress nobody could convert is NaN, withheld.
        from app.api.v1.endpoints.dashboard_trends import savings_goals_in_base

        rows = [
            AssistantRow(
                label=goal.name,
                amount=math.nan if goal.progress is None else round(goal.progress * 100, 0),
                unit="percent",
            )
            for goal in await savings_goals_in_base(db, today_local())
        ]
        value = rows[0].amount if rows else 0.0
        return AssistantAnswer(**base, value=value, rows=rows)

    if query.intent == "net_worth_trend":
        today = today_local()
        past = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
        for _ in range(2):
            past = (past - timedelta(days=1)).replace(day=1)
        now_nw, _now_as_of = await _net_worth_as_of_in_base(db, today)
        past_nw, past_as_of = await _net_worth_as_of_in_base(db, past)
        rows = [
            AssistantRow(label="Now", amount=_figure(now_nw), key="net_worth_now", unit="eur"),
            AssistantRow(label="3 months ago", amount=_figure(past_nw), key="net_worth_past", unit="eur"),
        ]
        # No answer when either end could not be converted: the assistant may not state a change
        # it cannot compute. The change between the two ends is exact (#1849).
        change = exact_figures.difference(now_nw, past_nw)
        # AN ENTRY IS NOT A CHANGE (#1559): a part added between the two ends is in "now" and not
        # in the base, so this states no change, as when an end is missing.
        if change is not None:
            from app.services.net_worth_entries import any_entry_in_window

            base_day = past_as_of if past_as_of is not None else past
            if await any_entry_in_window(db, from_date=base_day + timedelta(days=1), to_date=today):
                change = None
        # THE BASE IS DATED, as the dashboard's summary dates it (#1453): in a gap between snapshots
        # `_net_worth_as_of_in_base` hands back the last one before it and ITS date. `as_of` carries the
        # real date, and the answer's sentence says "since" it.
        since = past_as_of if past_as_of is not None and past_as_of != past else None
        withheld = now_nw is None or past_nw is None
        return AssistantAnswer(**base, value=math.nan if withheld else change, rows=rows, as_of=since)

    if query.intent == "income_sources":
        # THE INCOME-SOURCES CARD'S ROWS (#1453): `dashboard_trends.income_sources_in_base` for the same
        # period; a source paid in a currency without a rate keeps its row, total withheld.
        from app.api.v1.endpoints.dashboard_trends import income_sources_in_base

        sources = await income_sources_in_base(query.date_from, query.date_to, 1000, db)
        out = [
            AssistantRow(label=source.name, amount=_figure(source.total), unit="eur")
            for source in sources[:_TOP_LIMIT]
        ]
        return await _naming_the_withheld(
            db, AssistantAnswer(**base, value=out[0].amount if out else zero, rows=out), (source.total for source in sources)
        )

    if query.intent == "average_transaction":
        # Average in the base = total spend in the base / count (avg of mixed currencies is
        # meaningless), divided once (#1849).
        spent = await _sum_over_in_base(db, period, filters, income=False)
        count = await _count_txns(db, [*period, _MONEY_OUT, *filters])
        mean = None if spent is None or not count else divide(spent, count)
        return AssistantAnswer(**base, value=_figure(mean) if count else zero, txn_count=count)

    if query.intent == "remaining_budget":
        cat = None
        if query.entity:
            cat = (await db.execute(
                select(Category.id, Category.name)
                .where(_name_is(Category.name, query.entity)).order_by(Category.name != query.entity)
            )).first()
            if cat is None:
                cat = (await db.execute(
                    select(Category.id, Category.name)
                    .where(_name_contains(Category.name, query.entity))
                )).first()
        # WHAT IS LEFT IS THE BOARD'S AVAILABLE (#1334), with a subcategory's spending, a refund, a
        # split and what the month carried in, ON EVERY ROW THE BOARD DRAWS (#1579): an envelope
        # living on what the month carried in has money left too.
        board, names = await _board_this_month(db)
        if cat is None and not query.entity:
            # No category named → TOTAL budget remaining this month across the board, the dashboard
            # card's "left", with a per-category breakdown.
            if not board:
                return AssistantAnswer(understood=False, currency=base_code)
            # The board's figures read once onto the base's grid and added exactly (#1849).
            left = {cid: exact_figures.read(m.available, base_code) for cid, m in board.items()}
            rows = sorted(
                (AssistantRow(label=names.get(cid, cid), amount=_figure(v)) for cid, v in left.items()),
                key=lambda r: _rank(r.amount),
            )[:_TOP_LIMIT]
            return AssistantAnswer(**base, value=_figure(_total(left.values(), base_code)), rows=rows)
        if cat is None or str(cat.id) not in board:
            return AssistantAnswer(understood=False, currency=base_code)
        return AssistantAnswer(
            **{**base, "entity": str(cat.name)},
            value=_figure(exact_figures.read(board[str(cat.id)].available, base_code)),
        )

    if query.intent == "payment_frequency":
        if not query.entity:
            return AssistantAnswer(understood=False, currency=base_code)
        # THE COUNTERPARTY PAGE'S ROWS (#1453), or the named category's branch — `_payee_conditions`.
        payee = await _payee_conditions(db, query.entity)
        if payee is None:
            return AssistantAnswer(understood=False, currency=base_code)
        return AssistantAnswer(**base, value=await _count_txns(db, [*period, *payee]))

    if query.intent == "category_share":
        if not query.entity:
            return AssistantAnswer(understood=False, currency=base_code)
        cat = (await db.execute(
            select(Category.id, Category.name).where(_name_is(Category.name, query.entity))
            .order_by(Category.name != query.entity)
        )).first() or (await db.execute(
            select(Category.id, Category.name).where(_name_contains(Category.name, query.entity))
        )).first()
        if cat is None:
            return AssistantAnswer(understood=False, currency=base_code)
        spent = await _sum_over_in_base(db, period, filters, income=False)
        # The category's BRANCH, split-aware, in the Expenses KPI's scope (#1453), so the share
        # divides like by like. What the category cost is the board's figure, `_board_spend` (#1579).
        cat_spent = await _branch_spend(
            db, str(cat.id), [*period, *filters], conversion, excluded_category_ids=excl_ids
        )
        # A withheld side is not a share of zero; the share is taken of whole minor units (#1849).
        pct = (
            math.nan
            if spent is None or cat_spent is None
            else (to_minor(cat_spent) / to_minor(spent) * 100) if to_minor(spent) > 0 else 0.0
        )
        return AssistantAnswer(**{**base, "entity": str(cat.name)}, value=round(pct, 1))

    if query.intent == "largest_merchant_in_category":
        cat_id = await _category_id(db, query.entity) if query.entity else None
        if cat_id is None:
            return AssistantAnswer(understood=False, currency=base_code)
        # THE BREAKDOWN'S SHOPS (#1453): the report's merchant rows inside the category's branch,
        # named as the dashboard names a shop: `_merchant_ranking_in_base`, which `top_merchants` and the
        # pie read.
        merchants = await _merchant_ranking_in_base(
            db, date_from=query.date_from, date_to=query.date_to,
            category_ids=await _branch_ids(db, cat_id),
        )
        out = [
            AssistantRow(label=name, amount=_figure(value), unit="eur")
            for name, value, _count in merchants[:_TOP_LIMIT]
        ]
        return await _naming_the_withheld(
            db, AssistantAnswer(**base, value=out[0].amount if out else zero, rows=out),
            (value for _name, value, _count in merchants),
        )

    if query.intent == "biggest_subscription":
        from app.services import recurring_expenses

        groups = await recurring_expenses.detect_recurring_expenses(db, reference=today_local(), active_only=True)
        overrides = await recurring_expenses.tab_overrides(db)
        subs = [g for g in groups if recurring_expenses.effective_tab(g, overrides) == "subscriptions"]
        if not subs:
            return AssistantAnswer(**base, value=zero)
        # A SUPERLATIVE OVER AN AMOUNT NOBODY COULD CONVERT IS UNANSWERABLE (#1453), the rule
        # `_extreme_in_base` keeps: the item without a rate might be the biggest one.
        priced_subs = [(g, month) for g in subs if (month := _monthly(g)) is not None]
        if len(priced_subs) < len(subs):
            return AssistantAnswer(**base, value=math.nan)
        top, most = max(priced_subs, key=lambda pair: to_minor(pair[1]))
        return AssistantAnswer(**{**base, "entity": (await _card_names(db, [top]))(top)}, value=_figure(most))

    if query.intent in ("recurring_count", "recurring_expense_count"):
        from app.services import recurring_expenses

        # The Subscriptions tab, or both tabs: the active groups the `recurring_cost` total adds up.
        groups = await recurring_expenses.detect_recurring_expenses(db, reference=today_local(), active_only=True)
        if query.intent == "recurring_count":
            overrides = await recurring_expenses.tab_overrides(db)
            groups = [g for g in groups if recurring_expenses.effective_tab(g, overrides) == "subscriptions"]
        return AssistantAnswer(**base, value=len(groups))

    if query.intent == "account_list":
        from app.api.v1.endpoints.accounts import list_accounts

        accs = [a for a in await list_accounts(include_hidden=False, db=db) if a.counts_in and a.closed_on is None]

        def in_base(a: Any) -> Money | None:
            own: Money | None = a.balance
            measured = None if own is None else card_balance.measured_money(
                to_minor(own), own.currency, a.manual_account_kind,
                is_manual=bool(a.is_manual), source=a.balance_source,
            )
            return None if measured is None else fx.to_base(measured, *conversion)

        rows = sorted(
            (AssistantRow(label=str(a.name), amount=_figure(in_base(a)), unit="eur") for a in accs),
            key=lambda r: _rank(r.amount),
            reverse=True,
        )
        # THE TOTAL UNDER THE LIST IS THE AVAILABLE BUFFER (#1453), the figure "what is my balance"
        # answers: one definition of "how much do I have" in place of a third of the copilot's own.
        held = _figure(await _payment_buffer(db))
        return AssistantAnswer(**base, value=held, rows=rows[:_TOP_LIMIT])

    if query.intent == "spending_per_day":
        spent = await _sum_over_in_base(db, period, filters, income=False)
        days = max(1, (query.date_to - query.date_from).days + 1)
        return AssistantAnswer(**base, value=_figure(None if spent is None else divide(spent, days)))

    if query.intent == "merchant_count":
        count = (await db.execute(
            select(func.count(func.distinct(Transaction.counterparty_name)))
            .where(*period, _MONEY_OUT,
                   Transaction.counterparty_name.is_not(None), Transaction.counterparty_name != "", *filters)
        )).scalar() or 0
        return AssistantAnswer(**base, value=count)

    if query.intent == "first_payment":
        # The same rows as `last_payment` (#1453), read from the other end.
        payee = await _payee_conditions(db, query.entity) if query.entity else filters
        txn = None if payee is None else await _payee_payment(db, payee, latest=False)
        if txn is None:
            return AssistantAnswer(understood=False, currency=base_code)
        name = (txn.counterparty_name or txn.description or query.entity or "Unknown")[:60]
        return AssistantAnswer(
            **{**base, "entity": name, "period_label": "custom",
               "date_from": txn.booking_date, "date_to": txn.booking_date},
            value=_figure(_paid_in_base(txn, *conversion)),
        )

    if query.intent == "time_to_goal":
        from app.api.v1.endpoints.dashboard_trends import savings_goals_in_base

        goals = sorted(
            await savings_goals_in_base(db, today_local()), key=lambda g: to_minor(g.goal), reverse=True
        )
        if not goals:
            return AssistantAnswer(understood=False, currency=base_code)
        # Prefer the biggest goal NOT yet reached; the biggest when every goal is met. A balance
        # nobody could convert is not known to have reached anything.
        goal = next(
            (g for g in goals if g.current_balance is None or to_minor(g.current_balance) < to_minor(g.goal)),
            goals[0],
        )
        held_now = goal.current_balance
        if held_now is None:
            # Withheld where every figure is, with the account's currency named beside it.
            return AssistantAnswer(**base, value=math.nan)
        # The card's figures, in the base; the gap exact, the months a ratio of whole minor units (#1849).
        aim = goal.goal
        remaining = to_minor(aim - held_now)
        pace = goal.recent_monthly_rate
        rows = [
            AssistantRow(
                label="Still needed", amount=aim - held_now if remaining > 0 else zero,
                key="remaining", unit="eur",
            ),
            AssistantRow(label="Saved per month", amount=pace, key="monthly_savings", unit="eur"),
        ]
        if remaining <= 0:
            return AssistantAnswer(**base, value=0.0, rows=rows)
        if pace is None or to_minor(pace) <= 0:
            return AssistantAnswer(**base, value=None, rows=rows)
        return AssistantAnswer(**base, value=round(remaining / to_minor(pace), 1), rows=rows)

    return AssistantAnswer(understood=False, currency=base_code)




async def answer_question(
    db: AsyncSession, question: str, *, locale: str = "en"
) -> AssistantAnswer:
    """Resolve and answer a question. Falls back to an LLM parser when configured."""
    today = today_local()
    query = await parse_question_local(db, question, locale=locale, today=today)
    source = "local"

    if query is None:
        # Lazy import keeps the optional LLM layer out of the hot path.
        from app.services import llm_providers

        llm_query = await llm_providers.parse_question_llm(db, question, today=today)
        if llm_query is not None:
            query = llm_query
            source = "llm"

    if query is None:
        return AssistantAnswer(understood=False, currency=await fx.get_base_currency(db))

    return await execute_query(db, query, source=source)
