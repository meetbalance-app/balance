"""Wire shapes of the tester's label screen (#1563).

WHAT IS NOT HERE IS THE POINT. A sampled row has no field for the category Balance chose, its
source or its confidence, so nothing the screen receives can lead the tester's hand. Balance's
choice goes into the file the tester writes out, and never into this answer.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.money import MoneyNumber


class TesterRow(BaseModel):
    """One sampled transaction, as the tester chooses for it: never what Balance chose."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "txn_1",
                "date": "2026-09-08",
                "merchant": "Albert Heijn 1234",
                "description": "card payment",
                "amount": -37.4,
                "currency": "EUR",
                "direction": "out",
                "choice": None,
            }
        }
    )

    id: str = Field(..., description="The transaction's id.")
    date: str = Field(..., description="The booking date, ISO.")
    merchant: str = Field(..., description="The counterparty as the bank writes it; empty when the bank sent none.")
    description: str = Field(..., description="The bank's description; empty when the bank sent none.")
    amount: MoneyNumber | None = Field(
        ..., description="The amount with its sign, in `currency`: positive is money in. Null where it is no number."
    )
    currency: str = Field(..., description="The transaction's currency.")
    direction: Literal["in", "out"] = Field(..., description="Money in or money out.")
    choice: str | None = Field(
        default=None,
        description="The tester's choice: a category id, `dont_know`, or null while none is made.",
    )


class TesterSample(BaseModel):
    """The tester's fifty transactions and how many carry a choice."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "rows": [
                    {
                        "id": "txn_1",
                        "date": "2026-09-08",
                        "merchant": "Albert Heijn 1234",
                        "description": "card payment",
                        "amount": -37.4,
                        "currency": "EUR",
                        "direction": "out",
                        "choice": "dont_know",
                    }
                ],
                "answered": 1,
            }
        }
    )

    rows: list[TesterRow] = Field(
        default_factory=list,
        description="The sampled transactions in their drawn order; a row filed by hand is never among them.",
    )
    answered: int = Field(..., description="How many rows carry a choice, `dont_know` included.")


class TesterChoice(BaseModel):
    """One choice for one sampled transaction."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {"choice": "cat_groceries"}})

    choice: str | None = Field(
        default=None,
        max_length=200,
        description="A category id, `dont_know` for a row the tester cannot tell, or null to clear the choice.",
    )
