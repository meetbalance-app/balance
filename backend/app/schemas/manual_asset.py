from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core import region
from app.core.constants import CURRENCY_CODE_PATTERN
from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION
from app.schemas.currency import CurrencyCode, on_grid
from app.schemas.money import AmountNumber, MoneyNumber, MoneyTwins

ManualAssetKind = Literal[
    # assets
    "property",
    "vehicle",
    "valuable",
    "cash",
    "receivable",
    "other_asset",
    # liabilities
    "mortgage",
    "loan",
    "credit",
    "other_liability",
]

_ASSET_EXAMPLE: dict[str, Any] = {
    "name": "Family home",
    "kind": "property",
    "current_value": 425000.0,
    "currency": "EUR",
    "notes": "Bought 2019",
    "is_active": True,
}


class ManualAssetBase(BaseModel):
    """Common fields describing a manually tracked asset or liability."""

    name: str = Field(..., max_length=255, description="Display name of the asset or liability.")
    kind: ManualAssetKind = Field(
        default="other_asset",
        description="Asset or liability kind; liability kinds are subtracted from net worth.",
    )
    current_value: AmountNumber = Field(
        default=0.0, validate_default=True, ge=0, description="Current value in `currency`, always a positive number."
    )
    currency: str = Field(
        # Omitted on a create: the installation's country's currency (#1799), not EUR for everyone.
        default_factory=lambda: region.default_currency(),
        max_length=3,
        pattern=CURRENCY_CODE_PATTERN,
        description="ISO 4217 currency code of the value; omitted, the installation's country's currency.",
    )
    notes: str | None = Field(
        default=None, max_length=2000, description="Optional free-text note."
    )
    is_active: bool = Field(
        default=True, description="Whether the item is still tracked and counted in net worth."
    )

    model_config = ConfigDict(json_schema_extra={"example": _ASSET_EXAMPLE})


class ManualAssetCreate(ManualAssetBase):
    """Payload to create a new manual asset or liability."""

    # An ISO 4217 code that exists (#1886), on the write schemas only: `ManualAssetRead` keeps the
    # base's field, so a row stored with a code nobody may enter now still lists.
    currency: CurrencyCode = Field(
        # Omitted on a create: the installation's country's currency (#1799), not EUR for everyone.
        default_factory=lambda: region.default_currency(),
        description="ISO 4217 currency code of the value; omitted, the installation's country's currency.",
    )

    @model_validator(mode="after")
    def _value_on_grid(self) -> ManualAssetCreate:
        """A value with more decimals than its currency has is refused (#1870)."""
        on_grid(self.current_value, self.currency)
        return self


class ManualAssetUpdate(BaseModel):
    """Partial update for a manual asset or liability — all fields optional."""

    name: str | None = Field(default=None, max_length=255, description="New display name.")
    kind: ManualAssetKind | None = Field(default=None, description="New asset or liability kind.")
    current_value: AmountNumber | None = Field(
        default=None, ge=0, description="New current value; records a dated valuation."
    )
    # The new value and the new currency meet the grid in the route, beside the stored ones (#1870).
    currency: CurrencyCode | None = Field(default=None, description="New ISO 4217 currency code.")
    notes: str | None = Field(default=None, max_length=2000, description="New free-text note.")
    is_active: bool | None = Field(default=None, description="New soft-delete / active flag.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"current_value": 440000.0, "notes": "Revaluation 2026"}}
    )


class ManualAssetRead(MoneyTwins, ManualAssetBase):
    """A manual asset or liability as stored, including derived classification."""

    money_twins = {"current_value": ("current_value_minor", "currency")}

    # Unbounded, as on InvestmentRead: a stored value is read or withheld, never a 500 on the list.
    current_value: MoneyNumber | None = Field(  # type: ignore[assignment]  # the twin's Money, where a body sends a Decimal
        ..., description="Current value in `currency`. Null where the stored value is no number."
    )
    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    value_base: MoneyNumber | None = Field(
        default=None,
        description=(
            "`current_value` converted once into `base_currency`. None when `currency` has no "
            "exchange rate: withheld rather than estimated 1:1."
        ),
    )

    id: str = Field(..., description="Stable identifier of the asset or liability.")
    is_liability: bool = Field(..., description="True when the kind represents a debt subtracted from net worth.")
    last_valued: datetime | None = Field(default=None, description="When the value was last updated.")
    # THE DATE THE VALUE APPLIES TO, WHICH `last_valued` IS NOT. Writing any valuation stamps
    # `last_valued` with today whatever date the observation carries, so it answers "when did
    # somebody last type something" and never "how old is this figure". The drawer already reads
    # the newest `as_of` per row to draw its ageing pill; the LIST needs the same fact to answer
    # how much of your net worth is standing still (her panel 35d), and one index lookup per row
    # on `ix_manual_asset_valuations_asset_date` is what that costs.
    latest_as_of: date | None = Field(
        default=None,
        description="Date of the newest dated valuation, or null when the asset has none.",
    )

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                **_ASSET_EXAMPLE,
                "id": "ast_1a2b3c4d5e6f7a8b",
                "is_liability": False,
                "last_valued": "2026-06-21T10:00:00",
                "base_currency": "USD",
                "value_base": 497250.0,
            }
        },
    )


class ManualAssetValuationCreate(BaseModel):
    """Payload to add a dated value observation for a manual asset or liability."""

    as_of: date = Field(..., description="Date the value applies to.")
    value: AmountNumber = Field(..., ge=0, description="Observed value on `as_of`, in the asset's currency.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"as_of": "2026-06-21", "value": 440000.0}}
    )


class ManualAssetValuationUpdate(BaseModel):
    """Correct one dated value observation (#1089): its date, its value, or both.

    A typo is corrected in place rather than by wiping the history; the source stays what it was.
    Moving an observation onto a date another one already holds is refused (409) — one observation
    per date is the rule `add_valuation` keeps, and a correction may not break it.
    """

    as_of: date | None = Field(default=None, description="The corrected date, when it changes.")
    value: AmountNumber | None = Field(
        default=None, ge=0, description="The corrected value in the asset's currency, when it changes."
    )

    model_config = ConfigDict(json_schema_extra={"example": {"value": 445000.0}})


class ManualAssetValuationRead(MoneyTwins):
    """A dated value observation for a manual asset or liability, built with its asset's
    `currency` beside the row."""

    money_twins = {"value": ("value_minor", "currency")}

    id: str = Field(..., description="Stable identifier of the valuation.")
    asset_id: str = Field(..., description="Identifier of the asset the valuation belongs to.")
    as_of: date = Field(..., description="Date the value applies to.")
    value: MoneyNumber | None = Field(
        ..., description="Observed value on `as_of`, in the asset's currency. Null where the stored value is no number."
    )
    source: str = Field(..., description="Origin of the value, e.g. 'manual'.")

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "val_1a2b3c4d5e6f7a8b",
                "asset_id": "ast_1a2b3c4d5e6f7a8b",
                "as_of": "2026-06-21",
                "value": 440000.0,
                "source": "manual",
            }
        },
    )


class ManualAssetKindTotal(BaseModel):
    """One kind of the active manual assets or liabilities, its value in the base (`base_currency`)."""

    model_config = ConfigDict(json_schema_extra={"example": {"kind": "vehicle", "count": 2, "value": 18500.0}})

    kind: str = Field(..., description="The kind, as the items carry it.")
    count: int = Field(..., description="Active items of this kind.")
    value: MoneyNumber | None = Field(
        ...,
        description=(
            "The kind's share of `total_assets` (an asset kind) or `total_liabilities` (a debt kind), "
            "spread over the kinds so they add up to it (V8). None while the totals are withheld."
        ),
    )


class ManualAssetSummary(BaseModel):
    """Totals across all active manual assets and liabilities, in the installation's base currency."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    # THE TOTALS ARE `Money` (#1850), sent by the one serializer as the exact JSON number.
    total_assets: MoneyNumber | None = Field(..., description="Sum of active asset values in `base_currency`, each currency's total converted once. None when a currency held here has no exchange rate: withheld rather than estimated 1:1.")
    total_liabilities: MoneyNumber | None = Field(..., description="Sum of active liability values in `base_currency`, each currency's total converted once. None when a currency held here has no exchange rate: withheld rather than estimated 1:1.")
    net: MoneyNumber | None = Field(..., description="total_assets minus total_liabilities, in `base_currency`. None when a currency held here has no exchange rate: withheld rather than estimated 1:1.")
    asset_count: int = Field(..., description="Number of active assets.")
    liability_count: int = Field(..., description="Number of active liabilities.")
    kinds: list[ManualAssetKindTotal] = Field(
        default_factory=list, description="One line per kind, the largest value first."
    )
    unconvertible_currencies: list[str] = Field(
        default_factory=list,
        description=(
            "Currencies held here with no loaded exchange rate; when non-empty, the three totals "
            "above are null and this is the reason to print beside the em-dash. The totals are "
            "also null when a stored value cannot be read; the list still names only the "
            "currencies without a rate, so it is empty when none is missing. It replaces the old "
            "`fx_fallback_used` flag, which sat beside a number that was shipped anyway."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "total_assets": 437000.0,
                "total_liabilities": 310000.0,
                "net": 127000.0,
                "asset_count": 3,
                "liability_count": 1,
                "kinds": [
                    {"kind": "property", "count": 1, "value": 425000.0},
                    {"kind": "mortgage", "count": 1, "value": 310000.0},
                    {"kind": "vehicle", "count": 2, "value": 12000.0},
                ],
                "unconvertible_currencies": [],
            }
        }
    )


class IncomingCandidate(BaseModel):
    """A booking that could be the money a debt brought in (#604).

    The step after saving a debt shows these and lets the reader choose; the app never chooses. The
    counterparty is the bank's own spelling, because the reader checks it against a statement.
    """

    transaction_id: str = Field(..., description="The booking this could be.")
    booking_date: date = Field(..., description="The day the bank booked it.")
    counterparty_name: str | None = Field(default=None, description="The counterparty as the bank wrote it.")
    amount: MoneyNumber = Field(..., description="The amount that came in, in the booking's own currency.")
    currency: str = Field(..., description="The booking's currency (ISO 4217).")
    account_name: str = Field(..., description="The account it came in on.")
    excluded_from_reports: bool = Field(
        ..., description="True when the reader already left this booking out of the totals."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "transaction_id": "txn_4f1c",
                "booking_date": "2026-09-12",
                "counterparty_name": "ING BANK N.V.",
                "amount": 25000.0,
                "currency": "EUR",
                "account_name": "Current account",
                "excluded_from_reports": False,
            }
        }
    )
