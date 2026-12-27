"""One proactively discovered observation on the wire: `Insight`, with its kinds and severities.

What `services/insights.py` detects; the Insights page's own shapes live in `insights_page.py`.
Split out of `schemas/dashboard.py` so that each file has one owner during the exact-money build
(#1850); `schemas.dashboard` re-exports every name, so an import from there keeps working.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION
from app.schemas.money import Mixed

InsightKind = Literal[
    "price_creep", "new_recurring", "dormant_recurring", "subscription_creep",
    "category_trend", "duplicate_charge", "large_unusual",
    "category_above_normal", "category_below_normal", "category_streak", "savings_rate",
]
InsightSeverity = Literal["info", "notice", "warning", "critical"]


class Insight(BaseModel):
    """One proactively discovered observation about the user's finances.

    Distinct from :class:`Alert` (threshold notifications such as budget overrun or low
    balance): an insight is a slow trend or statistical anomaly the user could not eyeball —
    silent price creep on a recurring bill, a category whose spending is accelerating, a newly
    started or lapsed subscription, a possible double charge, or an unusually large expense.
    Every figure is computed locally; ``title``/``detail``/``suggested_action`` are English and
    meant to be narrated (and translated) by the copilot.
    """

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    id: str = Field(..., description="Stable identifier of the insight.")
    kind: InsightKind = Field(..., description="Type of insight.")
    severity: InsightSeverity = Field(..., description="Severity level of the insight.")
    title: str = Field(..., description="Short English headline for the insight.")
    detail: str = Field(..., description="One- or two-sentence English explanation carrying the exact figures.")
    metric: Mixed | None = Field(default=None, description="Primary number for the insight, in the unit given by `unit`.")
    unit: Literal["eur", "pct", "count"] | None = Field(
        default=None, description="Unit of `metric`: `eur` an amount in `base_currency` (the token keeps its name), a percentage, or a count."
    )
    merchant: str | None = Field(default=None, description="Related merchant/counterparty label, if applicable.")
    category_id: str | None = Field(default=None, description="Related category identifier, if applicable.")
    category_name: str | None = Field(default=None, description="Related category name, if applicable.")
    account_id: str | None = Field(default=None, description="Related account identifier, if applicable.")
    evidence: dict[str, Mixed | str | None] = Field(
        default_factory=dict,
        description="Supporting figures behind the insight (e.g. old/new amount, delta percentage, dates).",
    )
    suggested_action: str | None = Field(default=None, description="Concrete English next step the user could take.")
    score: float = Field(..., description="Ranking weight; higher means more important relative to other insights.")
    as_of: date = Field(..., description="Reference date the insight was computed for.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "id": "price_creep:name:vitens",
                "kind": "price_creep",
                "severity": "warning",
                "title": "Vitens is creeping up",
                "detail": "Vitens now charges $36.40 per month, up 12% from $32.50 a year ago — about $47 more per year.",
                "metric": 12.0,
                "unit": "pct",
                "merchant": "Vitens",
                "category_id": "cat_utilities",
                "category_name": "Utilities",
                "account_id": None,
                "evidence": {"old_amount": 32.50, "new_amount": 36.40, "delta_pct": 12.0, "annual_impact": 46.80, "cadence": "monthly"},
                "suggested_action": "Check whether this monthly increase is justified or worth renegotiating.",
                "score": 16.68,
                "as_of": "2026-06-22",
            }
        }
    )
