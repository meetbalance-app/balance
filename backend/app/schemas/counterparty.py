"""One page per counterparty (#1082, F52): what you paid them, what they paid you, how often, and where it went."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION
from app.schemas.money import MoneyNumber


class CounterpartyCategoryShare(BaseModel):
    """One category the counterparty's rows were filed under, with how many and how much."""

    category_id: str | None = Field(default=None, description="Category id, null for unfiled rows.")
    category_name: str | None = Field(default=None, description="Stored category name, null for unfiled rows.")
    transaction_count: int = Field(..., description="Rows filed under this category.")
    amount: MoneyNumber | None = Field(
        ..., description="Signed total of those rows in `base_currency`. Null when a row's currency has no rate."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"category_id": "cat_groceries", "category_name": "Groceries", "transaction_count": 146, "amount": -6100.4}
        }
    )


class CounterpartyMonth(BaseModel):
    """One calendar month of the counterparty's history."""

    month: str = Field(..., description="Month key, YYYY-MM.")
    paid: MoneyNumber | None = Field(..., description="Paid to the counterparty in the month, in `base_currency` (positive). Null without a rate.")
    received: MoneyNumber | None = Field(..., description="Received from the counterparty in the month, in `base_currency` (positive). Null without a rate.")
    transaction_count: int = Field(..., description="Rows in the month.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"month": "2026-09", "paid": 310.2, "received": 0.0, "transaction_count": 9}}
    )


class CounterpartyOverview(BaseModel):
    """The page's figures. Every money field is in ``base_currency``, each currency's total converted
    once; a row whose currency has no rate withholds the total it belongs to and names the currency
    in ``unconvertible_currencies``.
    Internal transfers and hidden duplicates are left out, as the transaction list leaves them out.
    A row on an account the reader hid is in no figure, though the list still shows it (#1621)."""

    name: str = Field(..., description="The counterparty as the rows name it.")
    label: str | None = Field(default=None, description="The reader's own name for it (#1234), when the rows carry one; the most common where they differ.")
    iban: str | None = Field(default=None, description="The IBAN most of the rows carry, if any.")
    transaction_count: int = Field(..., description="Rows from or to this counterparty.")
    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    paid_total: MoneyNumber | None = Field(..., description="Paid to the counterparty over all time, in `base_currency` (positive). Null without a rate.")
    received_total: MoneyNumber | None = Field(..., description="Received from the counterparty over all time, in `base_currency` (positive). Null without a rate.")
    first_date: date | None = Field(default=None, description="The earliest row.")
    last_date: date | None = Field(default=None, description="The latest row.")
    top_category_id: str | None = Field(default=None, description="The category most of the rows are filed under.")
    top_category_name: str | None = Field(default=None, description="Its stored name.")
    categories: list[CounterpartyCategoryShare] = Field(default_factory=list, description="Every category the rows were filed under, most rows first.")
    months: list[CounterpartyMonth] = Field(default_factory=list, description="The last twelve calendar months, oldest first, months without rows included at zero.")
    unconvertible_currencies: list[str] = Field(default_factory=list, description="Currencies among the rows that have no exchange rate; set exactly when a money field is null.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Albert Heijn",
                "base_currency": "USD",
                "iban": None,
                "transaction_count": 148,
                "paid_total": 6120.4,
                "received_total": 12.5,
                "first_date": "2024-01-03",
                "last_date": "2026-09-19",
                "top_category_id": "cat_groceries",
                "top_category_name": "Groceries",
                "categories": [{"category_id": "cat_groceries", "category_name": "Groceries", "transaction_count": 146, "amount": -6100.4}],
                "months": [{"month": "2026-09", "paid": 310.2, "received": 0.0, "transaction_count": 9}],
                "unconvertible_currencies": [],
            }
        }
    )
