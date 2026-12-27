"""Wire shapes of the question screen, the strip above the dashboard and the opt-in model (#1310)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.money import MoneyNumber, Ratio


class ProposalExample(BaseModel):
    """One line exactly as the opt-in proposals would send it."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"counterparty": "PERSON-7F3A2B", "description": "pocket money May"}}
    )

    counterparty: str = Field(..., description="The counterparty text as it would be sent, a person's name coded.")
    description: str = Field(default="", description="The one description line that would go with it.")


class ProposalsPreview(BaseModel):
    """What the category proposals would send, before the reader switches them on."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "counterparties": 212,
                "examples": [{"counterparty": "Kapsalon Voorbeeld", "description": "knippen"}],
                "key_configured": True,
                "enabled": False,
                "failure": None,
            }
        }
    )

    counterparties: int = Field(..., description="How many counterparties would be asked about.")
    examples: list[ProposalExample] = Field(
        default_factory=list, description="Up to three lines exactly as they would leave this machine."
    )
    key_configured: bool = Field(..., description="Whether an Anthropic key is configured for this install.")
    enabled: bool = Field(..., description="Whether the reader has switched the proposals on.")
    failure: Literal["key_refused", "unreachable", "credit_exhausted", "no_answer", "unreadable"] | None = Field(
        default=None,
        description=(
            "Why the last run failed, as a reason code and never the error's text, until a proposal "
            "succeeds; `unreadable` when the answers kept beside the database cannot be read, so "
            "none of them is used (#1581). Only while the proposals are on and a key is configured."
        ),
    )


class ProposalsRunStarted(BaseModel):
    """Whether asking-now started a run in the background."""

    model_config = ConfigDict(json_schema_extra={"example": {"started": True}})

    started: bool = Field(..., description="Whether a run was started (only when switched on and a key is set).")


class QuestionReason(BaseModel):
    """Why Balance asks: the model's own words, or the engine stage whose guess this is."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"source": "engine", "text": None, "kind": "dictionary", "category_id": "cat_groceries"}}
    )

    source: Literal["model", "engine"] = Field(..., description="Who proposes: the external model or the engine.")
    text: str | None = Field(default=None, description="The model's own reason, in the reader's language.")
    kind: str | None = Field(
        default=None, description="The engine stage whose guess this is, or 'trip' / 'card_payment' / 'none'."
    )
    category_id: str | None = Field(default=None, description="The engine's guess the reason is about.")


class QuestionPattern(BaseModel):
    """A series: the same amount to the same person, in at least three months."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"months": [True] * 12, "since": "2025-03-05", "count": 19, "amount": 25.0}}
    )

    months: list[bool] = Field(..., description="The last twelve months, oldest first: was the payment there?")
    since: str = Field(..., description="Date of the first payment in the series.")
    count: int = Field(..., description="How many payments the series has.")
    amount: MoneyNumber = Field(..., description="The amount of each payment, as a positive number.")


class QuestionTrip(BaseModel):
    """Card payments abroad close together in time — offered as a label, never as a category."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"country": "ESP", "start": "2026-05-12", "end": "2026-05-18"}}
    )

    country: str = Field(..., description="ISO 3166-1 alpha-3 code of the country, as the bank writes it.")
    start: str = Field(..., description="First day of the trip.")
    end: str = Field(..., description="Last day of the trip.")


class QuestionPayment(BaseModel):
    """One of the question's latest payments, as the card lists it: newest first, three at most."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "txn_1",
                "booking_date": "2026-09-12",
                "description": "Terugbetaling servicekosten 3e kw",
                "amount": 4.2,
                "currency": "EUR",
            }
        }
    )

    id: str = Field(..., description="The transaction's id.")
    booking_date: str = Field(..., description="The booking date, ISO.")
    description: str = Field(..., description="The bank's text for the payment; empty when the bank sent none.")
    amount: MoneyNumber = Field(..., description="The amount with its sign: positive is money in.")
    currency: str = Field(..., description="The payment's currency.")


class QuestionLeg(QuestionPayment):
    """One row of a card-repayment question (#1843): the payment, or the card's row of it."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "sfin_T-card-7",
                "account_id": "sfin_ACT-chk",
                "account_name": "Everyday Checking",
                "booking_date": "2026-07-25",
                "description": "CHASE CARD 4521",
                "amount": -875.0,
                "currency": "USD",
            }
        }
    )

    account_id: str = Field(..., description="The account the row is on.")
    account_name: str = Field(..., description="That account's name.")


class QuestionRead(BaseModel):
    """One question: about a counterparty (or a trip), never about a single row."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "3f2a9c01b7d4e6a8",
                "kind": "category",
                "party": "Kapsalon Voorbeeld",
                "rows": 47,
                "row_ids": ["txn_1", "txn_2"],
                "amount_total": 1132.0,
                "amount_min": 20.0,
                "amount_max": 61.0,
                "currency": "EUR",
                "certain": True,
                "candidates": ["cat_personal_care"],
                "reason": {"source": "model", "text": "Kapsalon Voorbeeld is a hairdresser."},
                "pattern": None,
                "trip": None,
                "direction": "out",
                "recent": [
                    {"id": "txn_1", "booking_date": "2026-09-12", "description": "Knippen", "amount": -24.0, "currency": "EUR"}
                ],
            }
        }
    )

    id: str = Field(..., description="Stable id of the question.")
    kind: Literal["category", "pattern", "trip", "card_payment"] = Field(
        ...,
        description=(
            "A category question, a series (one answer files it forward and back), a trip, or a card "
            "repayment the matcher could not be sure of (#1843): its two rows, linked by the manual link."
        ),
    )
    party: str = Field(..., description="The counterparty as the bank writes it, metadata stripped; the city for a trip.")
    rows: int = Field(..., description="How many transactions one answer covers.")
    row_ids: list[str] = Field(default_factory=list, description="The transactions an answer files.")
    amount_total: MoneyNumber | None = Field(
        default=None, description="The rows' amounts together, positive; null across currencies or when one cannot be read."
    )
    amount_min: MoneyNumber | None = Field(default=None, description="The smallest single amount, positive.")
    amount_max: MoneyNumber | None = Field(default=None, description="The largest single amount, positive.")
    currency: str | None = Field(default=None, description="The one currency of the rows, or null.")
    certain: bool = Field(..., description="True when the external model is certain; its proposal goes first.")
    candidates: list[str] = Field(
        default_factory=list,
        description=(
            "Category ids to offer, most likely first: three whenever the tree has three to offer, "
            "and none when nothing knows the party (#1890)."
        ),
    )
    reason: QuestionReason
    pattern: QuestionPattern | None = Field(default=None, description="The series, for a pattern question.")
    trip: QuestionTrip | None = Field(default=None, description="The trip, for a trip question.")
    direction: Literal["in", "out"] | None = Field(
        default="out",
        description=(
            "Whether the rows together brought money in or paid it out. Where their total is withheld "
            "(a currency without a quote, a row that cannot be read), the sign all the rows share; null "
            "when they share none."
        ),
    )
    recent: list[QuestionPayment] = Field(
        default_factory=list, description="The latest payments of the question, newest first, three at most."
    )
    legs: list[QuestionLeg] = Field(
        default_factory=list,
        description=(
            "A card repayment's two rows, the payment first and the card's row of it second; the answer "
            "links the second to the first with `POST /transactions/{id}/transfer-partner`. Empty otherwise."
        ),
    )
    on_card: bool = Field(
        default=True,
        description=(
            "For a pair question: true when the money landed on a card (\"Is this a payment on your credit "
            "card?\"), false between two other own accounts (\"Is this a transfer from … to …?\", #1873)."
        ),
    )


class QuestionRound(BaseModel):
    """The running round: its twenty questions, how far along, and what it promised."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"size": 20, "answered": 9, "start_share": 0.78, "goal_share": 0.93, "finished": False,
                        "ids": ["3f2a9c01b7d4e6a8"]}
        }
    )

    size: int = Field(..., description="How many questions the round holds (twenty, or fewer).")
    answered: int = Field(..., description="How many of them are answered or closed.")
    start_share: float = Field(..., description="The share Balance filed on its own when the round began.")
    goal_share: float = Field(..., description="The share the round promised.")
    finished: bool = Field(..., description="True once every question of the round is answered or closed.")
    ids: list[str] = Field(default_factory=list, description="The round's questions, in order.")


class QuestionsOverview(BaseModel):
    """What the question screen draws."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"share": 0.86, "total_rows": 12000, "round": None, "questions": [], "remaining_with_impact": 14,
                        "remaining_single": 3}
        }
    )

    share: float = Field(..., description="Share of the ledger's rows that carry a category now, 0-1.")
    total_rows: int = Field(..., description="Rows in the ledger, duplicates left out.")
    round: QuestionRound | None = Field(default=None, description="The running or last round, if one was started.")
    questions: list[QuestionRead] = Field(default_factory=list, description="Open questions, the round's first.")
    remaining_with_impact: int = Field(..., description="Questions with impact outside the round.")
    remaining_single: int = Field(
        ..., description="Open questions whose answer files one row, ranked after the rest and largest amount first."
    )


class QuestionsStrip(BaseModel):
    """What the questions pill in the dashboard's month row draws from."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"state": "begin", "share": 0.78, "goal": 0.93, "questions": 20, "open_with_impact": 34}}
    )

    state: Literal["begin", "resume", "done", "none"] = Field(
        ..., description="Begin, resume, done — or none, when the line is not drawn."
    )
    share: float = Field(..., description="The share now, or the measured share after the round ('done').")
    goal: Ratio = Field(..., description="What the first twenty questions would bring the share to.")
    questions: int = Field(..., description="How many questions the line offers (begin) or has left (resume).")
    open_with_impact: int = Field(
        default=0, description="Open questions whose answer files more than one row — the drawer's count."
    )


class CloseQuestion(BaseModel):
    """How a question is closed so that it does not come back."""

    model_config = ConfigDict(json_schema_extra={"example": {"kind": "dont_know"}})

    kind: Literal["dont_know", "no_trip", "labelled", "no_card_payment"] = Field(
        ...,
        description=(
            "How the question was closed: \"I don't know\", \"Not a trip\", labelled as a trip, or \"No\" "
            "to a card repayment (#1843), which leaves its two rows apart."
        ),
    )
