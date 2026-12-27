"""One dashboard notification on the wire: `Alert`, with the kinds and severities it carries.

Split out of `schemas/dashboard.py` so that each file has one owner during the exact-money build
(#1850); `schemas.dashboard` re-exports every name, so an import from there keeps working.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.money import Money
from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION
from app.schemas.money import Mixed, MoneyNumber

AlertKind = Literal["budget_overrun", "budget_pace", "card_settlement_unknown", "card_sign_unestablished", "duplicate_charge", "low_balance", "sync_error", "goal_risk", "subscription_anomaly", "subscription_notice", "low_disk", "upcoming_bill", "backup_stale", "backup_unverified", "backup_offsite_missing", "backup_recovery_key_missing", "history_gap", "month_unclosed", "months_closed", "double_import", "transfer_leg_loose"]
AlertSeverity = Literal["warning", "critical", "info"]
#: The kinds whose `amount` and `limit` are money in the base (#1850); the box's kinds carry a
#: percentage, days or rows there, and the rest carry neither.
MONEY_KINDS: frozenset[str] = frozenset({
    "budget_overrun", "budget_pace", "low_balance", "goal_risk", "duplicate_charge", "transfer_leg_loose",
    "subscription_anomaly", "subscription_notice", "upcoming_bill",
})


class Alert(BaseModel):
    """One derived dashboard notification (read-only signal).

    ``amount`` and ``limit`` mean, per ``kind``:
      * ``budget_overrun`` — ``amount`` = spent, ``limit`` = monthly budget,
        ``pct`` = usage percentage.
      * ``budget_pace`` — as ``budget_overrun``, projected to the month's end; ``amount`` null when a
        planned charge has no rate, ``pct`` then the least it lands at (#1984).
      * ``low_balance`` — ``amount`` = current balance, ``limit`` = threshold.
      * ``sync_error`` — only ``message`` is filled (backend text).
      * ``card_settlement_unknown`` — only ``label`` (the card) and ``account_id`` are filled.
        There is deliberately no amount: the point is that the figures containing this card are
        overstated by an amount nobody can state until the settlement IBAN is entered.
      * ``card_sign_unestablished`` — only ``label`` (the card) and ``account_id`` are filled.
        A synced card with a positive balance the bank sent without a credit/debit indicator:
        the sign cannot be established, so net worth and the daily snapshot are withheld until
        the reader retypes the account or states what the card owes (#1182).
      * ``goal_risk`` — ``amount`` = recent monthly savings pace,
        ``limit`` = required monthly pace until the target date,
        ``pct`` = pace coverage.
      * ``month_unclosed`` — ``amount`` = past months still open; ``months_closed`` (info) —
        ``amount`` = past months the catch-up close closed (#2186).
      * ``double_import`` — ``amount`` = rows a repair would hide (the second copies of a
        statement imported twice), ``limit`` = every suspect pair, uncapped; ``message`` says
        what the duplicates screen can do about it (#847).
      * ``transfer_leg_loose`` — one per account (#603): ``label`` = the account, ``amount`` = the
        largest leg standing alone on it (in the base, absolute), ``count`` = how many legs stand alone
        there, ``transaction_id`` = that largest leg, ``counterpart_id`` = the unmarked row on the
        resolved target account that looks like its other half, when one was found.
    """

    id: str = Field(..., description="Stable identifier of the alert.")
    kind: AlertKind = Field(..., description="Type of alert.")
    severity: AlertSeverity = Field(..., description="Severity level of the alert.")
    label: str = Field(..., description="Human-readable label summarising the alert.")
    base_currency: str | None = Field(default=None, description=(
        f"{BASE_CURRENCY_DESCRIPTION} Set on the kinds whose `amount` and `limit` are money; null on the others."
    ))
    amount: MoneyNumber | Mixed | None = Field(default=None, description="Primary amount for the alert, meaning depends on kind.")
    limit: MoneyNumber | Mixed | None = Field(default=None, description="Reference limit for the alert, meaning depends on kind.")
    pct: float | None = Field(default=None, description="Relevant percentage for the alert, meaning depends on kind.")
    message: str | None = Field(default=None, description="Detailed message text for the alert.")
    category_id: str | None = Field(default=None, description="Related category identifier, if applicable.")
    account_id: str | None = Field(default=None, description="Related account identifier, if applicable.")
    deadline: date | None = Field(default=None, description="Action deadline for the alert (e.g. cancel-by date for subscription_notice).")
    count: int | None = Field(default=None, description="How many of the thing the alert is about (transfer_leg_loose: legs standing alone on the account).")
    transaction_id: str | None = Field(default=None, description="The transaction the alert points at, if one (transfer_leg_loose: the largest loose leg).")
    counterpart_id: str | None = Field(default=None, description="transfer_leg_loose: the unmarked transaction that looks like the loose leg's other half, when one was found.")
    fingerprint: str | None = Field(default=None, description="Stable signature of the alert content used for acknowledge/re-show behaviour.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "alert_budget_groceries",
                "kind": "budget_overrun",
                "severity": "warning",
                "label": "Groceries budget at 92%",
                "base_currency": "USD",
                "amount": 460.00,
                "limit": 500.00,
                "pct": 92.0,
                "message": None,
                "category_id": "cat_groceries",
                "account_id": None,
                "fingerprint": "budget_overrun:cat_groceries:2026-06",
            }
        }
    )

    @model_validator(mode="after")
    def _money_where_the_kind_says(self) -> Alert:
        for figure in (self.amount, self.limit):
            if figure is not None and isinstance(figure, Money) != (self.kind in MONEY_KINDS):
                raise ValueError(f"a {self.kind} alert carries money in amount and limit only if its kind is money")
            if isinstance(figure, Money) and figure.currency != self.base_currency:
                raise ValueError(f"a {self.kind} alert's money is in its base_currency")
        return self
