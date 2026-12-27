from __future__ import annotations

import math
import re
from collections.abc import Iterator
from datetime import date, datetime
from re import _parser as _sre  # type: ignore[attr-defined]  # typeshed stubs it as sre_parse
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.money import AmountNumber, MoneyNumber

MatchField = Literal["description", "counterparty_name", "counterparty_iban"]


def _validate_regex(value: str) -> str:
    """Item 9.1 — verify that the pattern compiles before we store it."""
    try:
        re.compile(value, re.IGNORECASE)
    except re.error as exc:
        raise ValueError(f"Invalid regex pattern: {exc}") from exc
    return value


_REPEATS = frozenset({_sre.MAX_REPEAT, _sre.MIN_REPEAT, _sre.POSSESSIVE_REPEAT})


def nested_repeat(pattern: str) -> bool:
    r"""A repeat of a part that splits a run more than one way, `(\w+\s?)+` or two varying parts
    (`(\d?\d?)+`, `(a|a?)+`): twice the time per character, and `re` holds the loop (#1970)."""
    try:
        return _repeats_a_repeat(_sre.parse(pattern), inside=False)
    except (re.error, OverflowError):
        return False


def _subpatterns(av: Any) -> Iterator[Any]:
    for part in av if isinstance(av, (tuple, list)) else [av]:
        for sub in part if isinstance(part, list) else [part]:
            if isinstance(sub, _sre.SubPattern):
                yield sub


def _repeats_a_repeat(items: Any, inside: bool) -> bool:
    for op, av in items:
        if op in _REPEATS:
            low, high, body = av
            if (inside and high > 1 and low != high) or (high > 1 and _varying_parts(body) > 1):
                return True
            if _repeats_a_repeat(body, inside or high > 1):
                return True
        elif any(_repeats_a_repeat(sub, inside) for sub in _subpatterns(av)):
            return True
    return False


def _varying_parts(items: Any) -> int:
    count = 0
    for op, av in items:
        if op in _REPEATS:
            count += av[0] != av[1]
        elif op == _sre.BRANCH:
            count += len({alt.getwidth() for alt in av[1]}) > 1
        count += sum(_varying_parts(sub) for sub in _subpatterns(av))
    return count


# One account number and nothing else: the country code, two check digits, up to thirty more.
# A leading `(?i)` is tolerated because the rule form writes one itself.
_PLAIN_IBAN_RE = re.compile(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$")


def plain_iban(pattern: str) -> str | None:
    r"""The IBAN a pattern IS, normalised, or None when the pattern is more than one number.

    An IBAN rule is not an IBAN: the field is searched with a regex like the other two, so a
    pattern may name two accounts (`NL65...|NL66...`), a whole bank (`^NL\d\dRABO`) or a
    fragment. The name beside a rule (the designer's 2a of 18 September 2026) has a meaning only
    when the pattern is exactly one account number — no alternation, no anchor, no wildcard —
    and in every other case there is no lookup and nothing to say, because the reader typed the
    pattern and can see it. Whitespace and case are folded the way the transaction column is
    (migration 009), so a number pasted from a banking app with its spaces still finds its party.
    """
    stripped = pattern.strip()
    if stripped.startswith("(?i)"):
        stripped = stripped[4:]
    folded = "".join(stripped.split()).upper()
    return folded if _PLAIN_IBAN_RE.match(folded) else None


class RuleBase(BaseModel):
    """Shared fields for a categorization rule that maps matching transactions to a category."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "pattern": r"albert\s*heijn|jumbo|lidl",
                "match_field": "description",
                "category_id": "cat_groceries",
                "priority": 10,
                "amount_min": -250.0,
                "amount_max": -1.0,
                "is_active": True,
            }
        }
    )

    pattern: str = Field(
        ...,
        max_length=500,
        examples=[r"albert\s*heijn|jumbo|lidl"],
        description="Python-compatible regex pattern. Applied case-insensitively.",
    )
    match_field: MatchField = Field(
        default="description",
        description="Transaction field to test the pattern against.",
    )
    category_id: str | None = Field(
        default=None,
        examples=["cat_groceries"],
        description="Category assigned to transactions matched by this rule.",
    )
    priority: int = Field(
        default=0,
        ge=0,
        description="Higher values evaluated first. Ties broken by id ASC.",
    )
    amount_min: AmountNumber | None = Field(
        default=None,
        description="Optional lower bound (inclusive) on transaction amount. Use negative values for expenses.",
    )
    amount_max: AmountNumber | None = Field(
        default=None,
        description="Optional upper bound (inclusive) on transaction amount. Use negative values for expenses.",
    )
    is_active: bool = Field(
        default=True,
        description="Whether the rule participates in categorization.",
    )

    @field_validator("pattern")
    @classmethod
    def _check_pattern(cls, value: str) -> str:
        return _validate_regex(value)


class RuleCreate(RuleBase):
    """Payload for creating a new categorization rule."""

    pass


class RuleUpdate(BaseModel):
    """Partial update — all fields optional."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "priority": 20,
                "is_active": False,
            }
        }
    )

    pattern: str | None = Field(
        default=None,
        max_length=500,
        description="Updated regex pattern, or omitted to leave unchanged.",
    )
    match_field: MatchField | None = Field(
        default=None,
        description="Updated transaction field to match against, or omitted to leave unchanged.",
    )
    category_id: str | None = Field(
        default=None,
        description="Updated assigned category, or omitted to leave unchanged.",
    )
    priority: int | None = Field(
        default=None,
        ge=0,
        description="Updated evaluation priority, or omitted to leave unchanged.",
    )
    amount_min: AmountNumber | None = Field(
        default=None,
        description="Updated lower amount bound, or omitted to leave unchanged.",
    )
    amount_max: AmountNumber | None = Field(
        default=None,
        description="Updated upper amount bound, or omitted to leave unchanged.",
    )
    is_active: bool | None = Field(
        default=None,
        description="Updated active flag, or omitted to leave unchanged.",
    )

    @field_validator("pattern", "match_field", "priority", "is_active", mode="before")
    @classmethod
    def _refuse_null(cls, value: object) -> object:
        # The four the create schema requires (#1801): left out keeps the rule's own value, and
        # null would empty a column the rule cannot be without. `pattern: null` on an IBAN rule
        # reached `plain_iban(None)`. `category_id` and the amount bounds still take a null.
        if value is None:
            raise ValueError("may be left out, but not set to null")
        return value

    @field_validator("pattern")
    @classmethod
    def _check_pattern(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_regex(value)


class RuleRead(RuleBase):
    """Persisted categorization rule including identity and timestamps."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 42,
                "pattern": r"albert\s*heijn|jumbo|lidl",
                "match_field": "description",
                "category_id": "cat_groceries",
                "priority": 10,
                "amount_min": -250.0,
                "amount_max": -1.0,
                "is_active": True,
                "created_at": "2026-06-01T09:00:00Z",
                "updated_at": "2026-06-01T09:00:00Z",
            }
        },
    )

    # Bounds kept on the write schemas only — see InvestmentRead: a stored value past one must
    # stay readable rather than 500 the whole rule list. That holds for the pattern's length too:
    # the assistant writes `re.escape(merchant)`, which can more than double a long name (#631).
    priority: int = Field(default=0, description="Higher values evaluated first.")
    pattern: str = Field(
        ..., description="Python-compatible regex pattern. Applied case-insensitively."
    )

    id: int = Field(..., description="Unique identifier of the rule.")
    created_at: datetime = Field(..., description="Timestamp when the rule was created.")
    updated_at: datetime = Field(..., description="Timestamp when the rule was last updated.")

    # THE NAME BESIDE AN IBAN RULE, read from the ledger rather than stored: a rule on a
    # counterparty IBAN carries an account number and nothing a person recognises. Filled by the
    # list endpoint only, and only when the pattern is exactly one account number.
    single_iban: bool = Field(
        default=False,
        description=(
            "True when the pattern is exactly one counterparty IBAN, so the ledger was asked for "
            "the party behind it. False for any other pattern, and on the write responses."
        ),
    )
    counterparty_name: str | None = Field(
        default=None,
        description=(
            "The counterparty name on the most recent transaction carrying this IBAN, when "
            "`single_iban` is true and such a transaction exists. Null when the ledger holds no "
            "transaction with this number yet."
        ),
    )
    pattern_skipped: bool = Field(
        default=False,
        description=(
            "True when the pattern repeats a part that itself repeats, such as `(a+)+`: matching "
            "it can take minutes on one description, so the engine leaves the rule out until its "
            "pattern is rewritten. A save refuses such a pattern; this marks one stored before."
        ),
    )
    shipped: bool = Field(
        default=False,
        description=(
            "True for a rule exactly as Balance ships it, switched on: Balance's answer, which every "
            "rule of the reader's goes before whatever the priorities. A rule the reader changed, or "
            "switched off, is theirs."
        ),
    )

    @model_validator(mode="after")
    def _skipped(self) -> RuleRead:
        self.pattern_skipped = nested_repeat(self.pattern)
        return self

    @field_validator("amount_min", "amount_max", mode="before")
    @classmethod
    def _withheld_bound(cls, value: object) -> object:
        return None if isinstance(value, float) and not math.isfinite(value) else value


class RuleWriteResult(BaseModel):
    """A stored rule plus what applying it did to the transactions already in the ledger.

    Two numbers, because they answer two questions. ``matched`` is how many transactions the rule
    reaches; ``recategorized`` is how many actually changed category. ``matched > 0`` with
    ``recategorized == 0`` is a real outcome and not a failure — the rows were already filed
    there, or a higher-priority stage of the engine owns them.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "rule": {
                    "id": 42,
                    "pattern": r"albert\s*heijn|jumbo|lidl",
                    "match_field": "description",
                    "category_id": "cat_groceries",
                    "priority": 10,
                    "amount_min": None,
                    "amount_max": None,
                    "is_active": True,
                    "created_at": "2026-06-01T09:00:00Z",
                    "updated_at": "2026-06-01T09:00:00Z",
                },
                "matched": 182,
                "recategorized": 182,
            }
        }
    )

    rule: RuleRead = Field(..., description="The rule as stored after the write.")
    matched: int = Field(
        ...,
        description=(
            "Transactions the rule reaches right now, excluding rows categorised by hand or "
            "locked by the reader."
        ),
    )
    recategorized: int = Field(
        ...,
        description="Of those, how many actually changed category as a result of this write.",
    )
    timed_out: bool = Field(
        default=False,
        description=(
            "True when finding the transactions the rule reaches ran out of time: the rule is saved, "
            "nothing was re-filed or counted (both numbers are 0), and the next sync re-files the "
            "whole table."
        ),
    )


class RuleDeleteResult(BaseModel):
    """What deleting a rule moved: ``RuleWriteResult``'s two numbers, without the rule that is gone."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"matched": 182, "recategorized": 182, "timed_out": False}}
    )

    matched: int = Field(
        ...,
        description=(
            "Transactions the deleted rule reached, excluding rows categorised by hand or locked "
            "by the reader."
        ),
    )
    recategorized: int = Field(
        ...,
        description="Of those, how many actually changed category once the rule was gone.",
    )
    timed_out: bool = Field(
        default=False,
        description=(
            "True when finding the transactions the rule reached ran out of time: the rule is "
            "deleted, nothing was re-filed or counted (both numbers are 0), and the next sync "
            "re-files the whole table."
        ),
    )


class RuleTestRequest(BaseModel):
    """Test a pattern against existing transactions without persisting it."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "pattern": r"albert\s*heijn|jumbo|lidl",
                "match_field": "description",
                "limit": 10,
            }
        }
    )

    pattern: str = Field(
        ...,
        max_length=500,
        description="Regex pattern to evaluate against existing transactions.",
    )
    match_field: MatchField = Field(
        default="description",
        description="Transaction field to test the pattern against.",
    )
    limit: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of sample matches to return.",
    )
    # THE PROOF HAS TO TEST THE RULE, NOT HALF OF IT: the engine refuses a transaction outside a
    # rule's amount range (`categorization.py`, right after the field match), so the request
    # carries that range.
    amount_min: AmountNumber | None = Field(
        default=None,
        description="Lower bound on the transaction amount, as the engine applies it (signed).",
    )
    amount_max: AmountNumber | None = Field(
        default=None,
        description="Upper bound on the transaction amount, as the engine applies it (signed).",
    )
    # THE PROOF APPLIES THE ENGINE'S DIRECTION RULE TOO (#1018). The engine refuses a payment OUT
    # under an income category whatever stage proposed it, the reader's rule included — so a rule
    # aimed at Salaris matched every negative row in this preview and then filed none of them.
    # With the category the rule is going to assign, those rows leave the count and are reported
    # apart, so the number on screen is the number the engine will reach.
    category_id: str | None = Field(
        default=None,
        description=(
            "Category the rule is going to assign. When given, rows the engine would refuse for "
            "their direction (a payment out under an income category) are left out of the count "
            "and reported in `refused_by_direction`; without it the preview counts pattern and "
            "amount range only."
        ),
    )

    @field_validator("pattern")
    @classmethod
    def _check_pattern(cls, value: str) -> str:
        return _validate_regex(value)


class RuleTestSample(BaseModel):
    """A single transaction that matched a tested pattern."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "txn_123",
                "booking_date": "2026-06-15",
                "amount": -42.5,
                "counterparty_name": "Albert Heijn",
                "description": "ALBERT HEIJN 1234 AMSTERDAM",
                "matched_value": "ALBERT HEIJN",
            }
        }
    )

    id: str = Field(..., description="Identifier of the matched transaction.")
    booking_date: date = Field(..., description="Booking date of the matched transaction.")
    amount: MoneyNumber | None = Field(
        ..., description="Signed amount of the matched transaction, in its own currency; null where it is no number."
    )
    counterparty_name: str | None = Field(
        default=None,
        description="Counterparty name of the matched transaction, if available.",
    )
    description: str | None = Field(
        default=None,
        description="Description text of the matched transaction, if available.",
    )
    matched_value: str = Field(
        ...,
        description=(
            "The fragment of the tested field that matched the pattern, with a little "
            "surrounding context. When the pattern matched the repaired reading of a wrapped "
            "description, the fragment is taken from that reading."
        ),
    )


class RuleTestResult(BaseModel):
    """Result of testing a pattern against existing transactions."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "match_count": 27,
                "total_scanned": 1200,
                "samples": [
                    {
                        "id": "txn_123",
                        "booking_date": "2026-06-15",
                        "amount": -42.5,
                        "counterparty_name": "Albert Heijn",
                        "description": "ALBERT HEIJN 1234 AMSTERDAM",
                        "matched_value": "ALBERT HEIJN",
                    }
                ],
            }
        }
    )

    match_count: int = Field(..., description="Total number of transactions that matched the pattern.")
    total_scanned: int = Field(
        ...,
        description=(
            "Transactions the pattern was tested against: every transaction except re-imported "
            "duplicates (`duplicate_of_id`), however old - not a newest-first sample. The scan's "
            "only bound is a time limit, and running out of it is a 422 with code "
            "`rules.test_timed_out`, never a partial count."
        ),
    )
    samples: list[RuleTestSample] = Field(
        ...,
        description="Sample of matched transactions, capped by the request limit.",
    )
    unmatched_samples: list[str] = Field(
        default_factory=list,
        description=(
            "Field values the pattern did NOT match, and only when nothing matched at all. A miss "
            "is where the reader most needs to see the field: samples exist only for hits, so the "
            "one screen that could show why a pattern found nothing used to go silent precisely "
            "then. Bank descriptions are line-wrapped mid-word, so what is on screen is often not "
            "what is in the column."
        ),
    )
    months: list[int] = Field(
        default_factory=list,
        description=(
            "Matches per calendar month over the twelve months ending with the current one, "
            "oldest first. A count alone says how many rows a pattern reaches; this says whether "
            "it reaches them steadily or caught one burst — which is the difference between a "
            "rule worth keeping and a coincidence. Matches older than the window are counted in "
            "`match_count` and not here, so the bars are a distribution, never the total."
        ),
    )
    months_start: date | None = Field(
        default=None,
        description=(
            "First day of the oldest month in `months`. The window is anchored to the server's "
            "local today, so the caller labels the bars from this rather than from its own clock."
        ),
    )
    already_categorized: int = Field(
        default=0,
        description=(
            "How many of the matched transactions the reader filed by hand (`is_manual_override` "
            "or `is_locked_by_user`). Saving the rule will NOT move these — the engine skips them "
            "— so the screen can say which part of the count is going to stay where it is."
        ),
    )
    oldest_match: date | None = Field(
        default=None,
        description="Booking date of the oldest matched transaction, or null when nothing matched.",
    )
    refused_by_direction: int = Field(
        default=0,
        description=(
            "Rows that match the pattern and the amount range but that the engine would refuse "
            "because a payment out is never filed under an income category. Counted only when the "
            "request names a `category_id`; not in `match_count`, the samples or the months."
        ),
    )
