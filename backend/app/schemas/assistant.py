"""Schemas for the natural-language financial assistant (F1)."""
from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, WithJsonSchema, model_validator

from app.core.money import Money, decimal_from_json, round_money
from app.schemas.money import Mixed, MoneyNumber, money_number


def _sent(figure: Money | Mixed) -> Mixed:
    return money_number(figure) if isinstance(figure, Money) else figure


#: A figure of an answer (#1850): `Money` in its `currency` where it is an amount, sent as `MoneyNumber`
#: sends it; a number only where it is no amount (below); NaN the engine's withheld amount, sent as null.
AnswerFigure = Annotated[
    MoneyNumber | Mixed, PlainSerializer(_sent, return_type=float), WithJsonSchema({"type": "number"})
]
#: The intents and row units whose figure is a count, a percentage, a score or months, not an amount.
VALUE_NOT_MONEY = frozenset({
    "transaction_count", "savings_rate", "financial_health", "budget_status", "goal_progress",
    "payment_frequency", "category_share", "recurring_count", "recurring_expense_count", "merchant_count",
    "time_to_goal",
})
UNITS_NOT_MONEY = frozenset({"percent", "months", "count"})


def _holds(figure: object, *, money: bool, currency: str | None = None) -> None:
    if isinstance(figure, Money):
        if not money:
            raise ValueError("a count, a percentage or months is a number, not Money")
        if currency is not None and figure.currency != currency:
            raise ValueError(f"an amount of this answer is in {currency}, not {figure.currency}")
    elif money and isinstance(figure, int | float) and math.isfinite(figure):
        raise ValueError("an amount is Money, never a bare number")

# Canonical intents the assistant can answer. The deterministic parser and the
# optional LLM parser both resolve a question into one of these.
AssistantIntent = str  # one of the values below
INTENTS = (
    "spend_by_category",
    "spend_at_merchant",
    "top_categories",
    "top_merchants",
    "income_total",
    "expense_total",
    "cashflow",
    "net_worth",
    "account_balance",
    "biggest_expense",
    "biggest_income",
    "transaction_count",
    "subscriptions_total",
    "financial_health",
    "recurring_cost",
    "savings_rate",
    "average_spend",
    "budget_status",
    "forecast_month",
    "compare_spending",
    "last_payment",
    "safe_to_spend",
    "save_tips",
    "month_summary",
    "biggest_change",
    "upcoming_bills",
    "goal_progress",
    "net_worth_trend",
    "income_sources",
    "average_transaction",
    "remaining_budget",
    "payment_frequency",
    "category_share",
    "biggest_subscription",
    "account_list",
    "spending_per_day",
    "merchant_count",
    "first_payment",
    "recurring_count",
    "recurring_expense_count",
    "largest_merchant_in_category",
    "time_to_goal",
    "explain_period",
)

# One-line disambiguation for each intent, so the LLM picks the RIGHT one instead of
# guessing from the bare name (the main cause of wrong-but-confident answers). Kept in
# lockstep with INTENTS by ``test_intent_gloss_covers_all_intents``. "(entity=…)" marks
# intents that need a category/merchant/account name in the entity field.
INTENT_GLOSS: dict[str, str] = {
    "spend_by_category": "total spent in ONE named category (entity=category)",
    "spend_at_merchant": "total spent at ONE named merchant (entity=merchant)",
    "top_categories": "ranked list of the biggest spending categories",
    "top_merchants": "ranked list of the biggest merchants by spend",
    "income_total": "total money in (income) for the period",
    "expense_total": "total money out (spending) for the period",
    "cashflow": "income minus expenses (net) for the period",
    "net_worth": "current net worth — prefer the `holdings` tool for a breakdown",
    "account_balance": "the available balance of the payment accounts (the Safe-to-spend buffer), or one named account's balance (entity=account)",
    "biggest_expense": "the single largest expense transaction in the period",
    "biggest_income": "the single largest income transaction in the period",
    "transaction_count": "how many transactions in the period",
    "subscriptions_total": "total monthly cost of detected subscriptions",
    "financial_health": "the board's financial well-being score: value 0-100, entity = grade A-F, rows = its four parts (0-25 each)",
    "recurring_cost": "total monthly cost of all recurring expenses (subs + fixed)",
    "savings_rate": "percentage of income kept (saved) in the period",
    "average_spend": "typical monthly spending (baseline)",
    "budget_status": "spending vs budget across categories that have budgets",
    "forecast_month": "projected end-of-month spending and balance",
    "compare_spending": "this period's spending vs the previous — prefer the `compare` tool",
    "last_payment": "date + amount of the most recent payment (entity=merchant)",
    "safe_to_spend": "how much is safe to spend now — prefer `affordability` for what-if",
    "save_tips": "suggestions on where to cut spending",
    "month_summary": "a recap of the month (income, spend, top categories)",
    "biggest_change": "the category whose spending moved most vs last period",
    "upcoming_bills": "bills / recurring charges due soon",
    "goal_progress": "progress toward savings and income goals",
    "net_worth_trend": "how net worth changed over time",
    "income_sources": "top sources of income by counterparty",
    "average_transaction": "average size of a single transaction",
    "remaining_budget": "budget left for the month",
    "payment_frequency": "how often a merchant is paid (entity=merchant)",
    "category_share": "a category's share of total spending (entity=category)",
    "biggest_subscription": "the most expensive single subscription",
    "account_list": "list of accounts with their balances",
    "spending_per_day": "average spend per day in the period",
    "merchant_count": "number of distinct merchants paid",
    "first_payment": "date + amount of the earliest payment (entity=merchant)",
    "recurring_count": "number of active subscriptions (the Subscriptions tab; fixed costs not counted)",
    "recurring_expense_count": "number of active recurring payments, fixed costs and subscriptions together",
    "largest_merchant_in_category": "top merchant within a category (entity=category)",
    "time_to_goal": "estimated time to reach a savings goal",
    "explain_period": "why a period cost what it did — prefer the `explain` tool",
}

# Canonical period labels understood by the frontend for localization.
PERIOD_LABELS = (
    "today",
    "yesterday",
    "this_week",
    "last_week",
    "this_month",
    "last_month",
    "this_year",
    "last_year",
    "last_3_months",
    "custom",
)


class AssistantQuery(BaseModel):
    """A resolved, structured question — produced locally or by an LLM."""

    intent: str = Field(..., description="One of the canonical assistant intents.")
    entity: str | None = Field(
        default=None, description="Category or merchant name the question is about."
    )
    period_label: str = Field(default="this_month")
    date_from: date
    date_to: date


class AssistantRow(BaseModel):
    """A single labelled value in a list-style or composite answer."""

    label: str = Field(..., description="Display label (category or merchant name).")
    amount: AnswerFigure | None = Field(..., description=(
        "Value of this row (interpreted via `unit`). Null when it could not be converted to the "
        "base currency — the row keeps its label, because which category it is remains a fact."
    ))
    key: str | None = Field(
        default=None, description="Localization key for composite metrics (frontend localizes the label)."
    )
    unit: str | None = Field(
        default=None, description="Value unit: eur (default; an amount in `currency`), percent, months or count."
    )

    model_config = ConfigDict(
        json_schema_extra={"example": {"label": "Groceries", "amount": 412.55, "key": None, "unit": "eur"}}
    )

    @model_validator(mode="after")
    def _an_amount_is_money(self) -> AssistantRow:
        _holds(self.amount, money=self.unit not in UNITS_NOT_MONEY)
        return self


class AssistantSeriesPoint(BaseModel):
    """One point of a time series for a chart answer (e.g. a single month's total)."""

    label: str = Field(..., description="Point label, typically an ISO month like '2026-03'.")
    value: AnswerFigure | None = Field(..., description=(
        "Value at this point, in the answer's `currency`. Null when it could not be converted: an\n"
        "empty point in a series stays empty — the line breaks rather than dipping to zero."
    ))

    model_config = ConfigDict(json_schema_extra={"example": {"label": "2026-03", "value": 450.25}})

    @model_validator(mode="after")
    def _an_amount_is_money(self) -> AssistantSeriesPoint:
        _holds(self.value, money=True)
        return self


class AssistantAnswer(BaseModel):
    """Structured answer; the frontend localizes the prose from these fields."""

    understood: bool = Field(..., description="False when no intent could be resolved.")
    intent: str | None = Field(default=None, description="Resolved intent, if understood.")
    entity: str | None = Field(default=None, description="Category or merchant the answer is about.")
    period_label: str | None = Field(default=None, description="Canonical period label for localization.")
    date_from: date | None = Field(default=None, description="Start of the resolved period.")
    date_to: date | None = Field(default=None, description="End of the resolved period.")
    value: AnswerFigure | None = Field(
        default=None, description="Primary numeric answer (an amount in `currency`), if any."
    )
    as_of: date | None = Field(
        default=None,
        description=(
            "The date 'value' is true on, when that is not implied by the period. A figure in a "
            "SENTENCE carries its date in that sentence — prose is quoted, copied and repeated, "
            "so it is the one surface where a number loses its context the moment it travels one "
            "step. Null when the figure is a period total (the period already dates it) or when "
            "the date is today, which the present tense already says."
        ),
    )
    currency: str = Field(..., description="Currency of the amounts: the installation's base currency.")
    rows: list[AssistantRow] = Field(
        default_factory=list, description="Supporting rows for list-style answers."
    )
    series: list[AssistantSeriesPoint] = Field(
        default_factory=list, description="Time-series points for a chart answer (empty for non-chart answers)."
    )
    source: str = Field(default="local", description="How the query was parsed: local or llm.")
    txn_count: int | None = Field(
        default=None, description="Number of transactions the figure was computed from (provenance), if applicable."
    )
    unconvertible_currencies: list[str] = Field(
        default_factory=list,
        description=(
            "Currencies in play that have no exchange rate. Non-empty exactly when a figure in this "
            "answer, or a member of a ranking whose top rows it shows, is null for that reason — the "
            "sentence to give the reader in place of the number, so the answer never reads as zero."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "understood": True,
                "intent": "spend_by_category",
                "entity": "Groceries",
                "period_label": "last_month",
                "value": 412.55,
                "currency": "EUR",
                "rows": [],
                "source": "local",
            }
        }
    )

    @model_validator(mode="after")
    def _amounts_are_money_in_the_currency(self) -> AssistantAnswer:
        _holds(self.value, money=self.intent not in VALUE_NOT_MONEY, currency=self.currency)
        for figure in (*(r.amount for r in self.rows if r.unit not in UNITS_NOT_MONEY), *(p.value for p in self.series)):
            _holds(figure, money=True, currency=self.currency)
        return self

    @classmethod
    def from_stored(cls, data: Mapping[str, Any]) -> AssistantAnswer:
        """An answer as JSON carried it (a stored turn, a chart answer), its amounts read back as `Money`."""
        currency = str(data.get("currency"))

        def held(figure: Any, money: bool) -> Any:
            return round_money(decimal_from_json(figure), currency) if money and figure is not None else figure

        return cls.model_validate({
            **data,
            "value": held(data.get("value"), data.get("intent") not in VALUE_NOT_MONEY),
            "rows": [
                {**row, "amount": held(row.get("amount"), row.get("unit") not in UNITS_NOT_MONEY)}
                for row in data.get("rows") or []
            ],
            "series": [{**point, "value": held(point.get("value"), True)} for point in data.get("series") or []],
        })


class AssistantAskRequest(BaseModel):
    """A free-text question for the assistant."""

    question: str = Field(
        ..., min_length=1, max_length=500, description="The natural-language question."
    )
    locale: str = Field(
        default="en", max_length=10, description="Active UI locale, used for local parsing."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "question": "How much did I spend on groceries last month?",
                "locale": "en",
            }
        }
    )


class AssistantSuggestion(BaseModel):
    """A suggested example question shown as a quick-start chip."""

    intent: str = Field(..., description="The intent this suggestion maps to.")
    example: str = Field(..., description="An English example question for this intent.")
    params: dict[str, str | Mixed] | None = Field(
        default=None,
        description=(
            "Figures from the user's own data for the localized chip label -- an amount, a "
            "counterparty or a category name. Absent for a suggestion that names nothing."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={"example": {"intent": "net_worth", "example": "What is my net worth?"}}
    )


class AssistantStatus(BaseModel):
    """Whether an optional cloud-LLM is configured for the assistant."""

    llm_enabled: bool = Field(..., description="True when a provider + API key are configured.")
    provider: str | None = Field(default=None, description="Active provider name, if enabled.")
    share_transactions: bool = Field(
        default=True, description="Whether the copilot may send individual transaction rows to the provider."
    )
    insights_enabled: bool = Field(
        default=False,
        description=(
            "True when a provider is enabled and Insights with AI is switched on: the Insights "
            "page then offers an explanation under each finding."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "llm_enabled": False,
                "provider": None,
                "share_transactions": True,
                "insights_enabled": False,
            }
        }
    )


class ChatMessage(BaseModel):
    """One message in an assistant conversation."""

    role: str = Field(..., description="Either 'user' or 'assistant'.")
    content: str = Field(..., min_length=1, max_length=2000, description="Message text.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"role": "user", "content": "How much did I spend on food?"}}
    )


class ProposedAction(BaseModel):
    """An action the copilot proposes; applied only after user confirmation."""

    id: str = Field(..., description="Client-side identifier of the proposed action.")
    kind: str = Field(..., description="Action kind, e.g. set_category_budget.")
    summary: str = Field(..., description="Human-readable description for the confirm card.")
    params: dict[str, str | Mixed | int] = Field(
        default_factory=dict, description="Parameters of the action."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "act_0",
                "kind": "set_category_budget",
                "summary": "Set Groceries budget to €400",
                "params": {"category": "Groceries", "monthly_amount": 400},
            }
        }
    )


class AssistantChatRequest(BaseModel):
    """A turn in the agentic copilot conversation."""

    messages: list[ChatMessage] = Field(
        ...,
        max_length=64,
        description="Conversation so far, at most 64 messages; last item is the new user message.",
    )
    locale: str = Field(default="en", max_length=10, description="Active UI locale.")
    conversation_id: str | None = Field(
        default=None, max_length=64, description="Existing conversation to append to; null starts a new one."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "messages": [{"role": "user", "content": "Where can I save money?"}],
                "locale": "en",
                "conversation_id": None,
            }
        }
    )


class AssistantMessageRead(BaseModel):
    """A persisted message in a conversation."""

    role: str = Field(..., description="'user' or 'assistant'.")
    content: str = Field(..., description="Message text (prose reply for assistant turns).")
    source: str | None = Field(default=None, description="For assistant messages: 'local' or 'llm'.")
    actions: list[ProposedAction] = Field(default_factory=list, description="Proposed actions on an assistant message.")
    answer: AssistantAnswer | None = Field(default=None, description="Structured local answer, if any.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"role": "user", "content": "How much did I spend on food?", "source": None, "actions": [], "answer": None}
        }
    )


class AssistantConversationSummary(BaseModel):
    """A conversation in the history list."""

    id: str = Field(..., description="Conversation identifier.")
    title: str | None = Field(default=None, description="Short title derived from the first message.")
    updated_at: str = Field(..., description="ISO timestamp of the last activity.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"id": "cnv_1a2b3c4d", "title": "Where can I save money?", "updated_at": "2026-06-21T10:00:00"}
        }
    )


class AssistantConversationDetail(AssistantConversationSummary):
    """A conversation with its full message history."""

    messages: list[AssistantMessageRead] = Field(default_factory=list, description="Ordered messages, oldest first.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "cnv_1a2b3c4d",
                "title": "Where can I save money?",
                "updated_at": "2026-06-21T10:00:00",
                "messages": [{"role": "user", "content": "Where can I save money?", "source": None, "actions": [], "answer": None}],
            }
        }
    )


class AssistantMemoryItem(BaseModel):
    """A durable fact the copilot remembers about the user."""

    id: str = Field(..., description="Memory identifier.")
    content: str = Field(..., description="The remembered fact.")
    created_at: str = Field(..., description="ISO timestamp the memory was created.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"id": "mem_1a2b3c4d", "content": "Saving for a house deposit.", "created_at": "2026-06-21T10:00:00"}
        }
    )


class AssistantMemoryCreate(BaseModel):
    """Add a memory the copilot should keep."""

    content: str = Field(..., min_length=1, max_length=500, description="The fact to remember.")

    model_config = ConfigDict(json_schema_extra={"example": {"content": "Saving for a house deposit."}})


class AssistantModelsRequest(BaseModel):
    """Ask which models a provider/key can use."""

    provider: str = Field(..., max_length=32, description="Provider: anthropic, openai or ollama.")
    api_key: str | None = Field(
        default=None,
        max_length=512,
        description="API key to probe (cloud), or the Ollama server URL; falls back to the saved value when omitted.",
    )

    model_config = ConfigDict(json_schema_extra={"example": {"provider": "anthropic", "api_key": None}})


class AssistantModelsResponse(BaseModel):
    """The chat-capable models available to the provider/key."""

    models: list[str] = Field(default_factory=list, description="Available model IDs, newest first.")
    error: str | None = Field(default=None, description="A short error message when discovery failed, else null.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"models": ["claude-opus-4-8", "claude-haiku-4-5-20251001"], "error": None}}
    )


class AssistantDigest(BaseModel):
    """A proactive 'what changed / what to watch' recap from the copilot."""

    period: str = Field(..., description="The window the digest covers: 'week' or 'month'.")
    headline: str = Field(..., description="Short headline summarising the period.")
    body: str = Field(..., description="The recap prose (AI-written when a provider is configured, else deterministic).")
    ai: bool = Field(..., description="True when the body was written by an AI provider.")
    facts: dict[str, Any] = Field(default_factory=dict, description="The structured figures the recap is built from.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "period": "week",
                "headline": "Your week: net +€320",
                "body": "Over the past week you brought in €900 and spent €580. Groceries led your spending; "
                "two bills are due soon.",
                "ai": True,
                "facts": {"income": 900.0, "expenses": 580.0, "net": 320.0},
            }
        }
    )


class AssistantInsightWhyRequest(BaseModel):
    """Ask why one finding on the Insights page stood out. It carries no figure: the server recomputes them."""

    month: str = Field(
        ..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="The month the page shows, as YYYY-MM."
    )
    number: int = Field(..., ge=1, le=3, description="The finding's number on the page: 1, 2 or 3.")
    locale: str = Field(
        default="en",
        max_length=10,
        pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?$",
        description="The language the explanation is written in, as an IETF tag.",
    )

    # A figure in the request is refused rather than ignored: stating the finding is the server's job.
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"month": "2026-09", "number": 1, "locale": "nl"}},
    )


class AssistantInsightWhy(BaseModel):
    """The provider's explanation of one Insights finding, written from figures computed here."""

    text: str = Field(..., description="A few sentences in the requested language.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "text": "Groceries came to EUR 508 this month, EUR 96 above your normal of EUR 412, "
                "the highest in a year."
            }
        }
    )


class AssistantChatResponse(BaseModel):
    """The copilot's reply: prose (LLM) or a structured answer (local fallback)."""

    source: str = Field(..., description="local or llm.")
    reply: str | None = Field(default=None, description="Prose reply when answered by the LLM.")
    answer: AssistantAnswer | None = Field(
        default=None, description="Structured answer when answered locally (frontend localizes it)."
    )
    actions: list[ProposedAction] = Field(
        default_factory=list, description="Proposed actions awaiting confirmation."
    )
    followups: list[str] = Field(
        default_factory=list, description="Suggested follow-up questions to show as chips."
    )
    conversation_id: str | None = Field(
        default=None, description="Identifier of the conversation this turn was persisted to."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "source": "llm",
                "reply": "You spent €412 on groceries last month, €60 more than usual.",
                "answer": None,
                "actions": [],
            }
        }
    )


class AssistantActRequest(BaseModel):
    """Confirm and apply a previously proposed action."""

    kind: str = Field(..., description="Action kind to apply.")
    params: dict[str, str | Mixed | int] = Field(default_factory=dict, description="Action parameters.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"kind": "set_category_budget", "params": {"category": "Groceries", "monthly_amount": 400}}
        }
    )


class AssistantActResponse(BaseModel):
    """Result of applying a confirmed action."""

    ok: bool = Field(..., description="Whether the action was applied.")
    message: str = Field(..., description="Human-readable result message.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"ok": True, "message": "Budget for Groceries set to 400."}}
    )


class AssistantTestResult(BaseModel):
    """Result of a live connection test to the configured LLM provider."""

    ok: bool = Field(..., description="Whether the provider responded successfully.")
    message: str = Field(..., description="Result message or the error detail to help diagnose.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"ok": True, "message": "Connected to anthropic."}}
    )
