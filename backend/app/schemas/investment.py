from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from app.core import region
from app.core.constants import CURRENCY_CODE_PATTERN
from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION, EurNamesKept
from app.schemas.currency import CurrencyCode, on_grid
from app.schemas.money import AmountNumber, MoneyNumber, MoneyTwins

# No `crypto`: coins have one home, a wallet under /crypto/wallets (#1221). A hand-typed holding
# of kind crypto was a second entry for the same coins, and both counted in net worth.
InvestmentKind = Literal["stock", "etf", "fund", "real_estate", "pension", "other"]

PensionType = Literal["ouderdomspensioen", "lijfrente", "orv", "werkgeverspensioen"]


_INVESTMENT_EXAMPLE: dict[str, Any] = {
    "name": "Vanguard FTSE All-World",
    "kind": "etf",
    "quantity": 120.0,
    "current_value": 12500.0,
    "cost_basis": 10000.0,
    "currency": "EUR",
    "is_active": True,
    "ticker_symbol": "VWRL.AS",
    "isin": "IE00B3RBWM25",
    "pension_provider": None,
    "pension_type": None,
    "retirement_age": None,
    "expected_monthly_payout": None,
    "upo_year": None,
}


class InvestmentBase(BaseModel):
    """Common fields describing an investment holding or pension entitlement."""

    name: str = Field(..., max_length=255, description="Display name of the investment.")
    kind: InvestmentKind = Field(
        default="other", description="Asset class of the investment."
    )
    # Finite on write (#1624): `1e999` parses to infinity and passes `ge=0`.
    quantity: FiniteFloat | None = Field(
        default=None,
        ge=0,
        description="Number of units or shares held, if applicable.",
    )
    current_value: AmountNumber = Field(
        default=0.0, validate_default=True, ge=0, description="Current market value in the investment's currency."
    )
    cost_basis: AmountNumber | None = Field(
        default=None, ge=0, description="Total amount originally invested, if known."
    )
    currency: str = Field(
        # Omitted on a create: the installation's country's currency (#1799), not EUR for everyone.
        default_factory=lambda: region.default_currency(),
        max_length=3,
        pattern=CURRENCY_CODE_PATTERN,
        description="ISO 4217 currency code of the value; omitted, the installation's country's currency.",
    )
    is_active: bool = Field(
        default=True, description="Whether the investment is still held and tracked."
    )
    ticker_symbol: str | None = Field(default=None, max_length=20, description="Exchange ticker, e.g. 'VWRL.AS' or 'BTC-EUR'.")
    isin: str | None = Field(default=None, max_length=12, description="ISO 6166 ISIN code, e.g. 'IE00B3RBWM25'.")
    # Pension fields (K2)
    pension_provider: str | None = Field(
        default=None, max_length=255, description="Name of the pension provider, for pension entitlements."
    )
    pension_type: PensionType | None = Field(
        default=None, description="Type of pension entitlement, if applicable."
    )
    retirement_age: int | None = Field(
        default=None, ge=50, le=99, description="Expected retirement age for the pension."
    )
    expected_monthly_payout: AmountNumber | None = Field(
        default=None, ge=0, description="Expected monthly pension payout, in the installation's base currency."
    )
    upo_year: int | None = Field(
        default=None, ge=2000, le=2100, description="Year of the pension overview (UPO) the figures are based on."
    )

    model_config = ConfigDict(json_schema_extra={"example": _INVESTMENT_EXAMPLE})


class InvestmentCreate(InvestmentBase):
    """Payload to create a new investment holding."""

    # An ISO 4217 code that exists (#1886), on the write schemas only: `InvestmentRead` keeps the
    # base's field, so a row stored with a code nobody may enter now still lists.
    currency: CurrencyCode = Field(
        # Omitted on a create: the installation's country's currency (#1799), not EUR for everyone.
        default_factory=lambda: region.default_currency(),
        description="ISO 4217 currency code of the value; omitted, the installation's country's currency.",
    )

    @model_validator(mode="after")
    def _values_on_grid(self) -> InvestmentCreate:
        """A value or a cost basis with more decimals than its currency has is refused (#1870)."""
        on_grid(self.current_value, self.currency)
        on_grid(self.cost_basis, self.currency)
        return self


class InvestmentUpdate(BaseModel):
    """Partial update for an investment — all fields optional."""

    name: str | None = Field(default=None, max_length=255, description="New display name.")
    kind: InvestmentKind | None = Field(default=None, description="New asset class.")
    quantity: FiniteFloat | None = Field(
        default=None, ge=0, description="New number of units held."
    )
    current_value: AmountNumber | None = Field(
        default=None, ge=0, description="New current market value."
    )
    cost_basis: AmountNumber | None = Field(
        default=None, ge=0, description="New total amount originally invested."
    )
    # The new figures and the new currency meet the grid in the route, beside the stored ones (#1870).
    currency: CurrencyCode | None = Field(default=None, description="New ISO 4217 currency code.")
    is_active: bool | None = Field(
        default=None, description="Whether the investment is still held and tracked."
    )
    ticker_symbol: str | None = Field(
        default=None, max_length=20, description="New exchange ticker symbol."
    )
    isin: str | None = Field(default=None, max_length=12, description="New ISO 6166 ISIN code.")
    pension_provider: str | None = Field(
        default=None, max_length=255, description="New pension provider name."
    )
    pension_type: PensionType | None = Field(
        default=None, description="New pension entitlement type."
    )
    retirement_age: int | None = Field(
        default=None, ge=50, le=99, description="New expected retirement age."
    )
    expected_monthly_payout: AmountNumber | None = Field(
        default=None, ge=0, description="New expected monthly pension payout, in the installation's base currency."
    )
    upo_year: int | None = Field(
        default=None, ge=2000, le=2100, description="New pension overview (UPO) year."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "current_value": 13200.0,
                "quantity": 125.0,
            }
        }
    )


class InvestmentRead(MoneyTwins, InvestmentBase):
    """A stored investment holding with identity and valuation timestamps."""

    money_twins = {
        "current_value": ("current_value_minor", "currency"),
        "cost_basis": ("cost_basis_minor", "currency"),
        "expected_monthly_payout": ("expected_monthly_payout_minor", None),
    }

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                **_INVESTMENT_EXAMPLE,
                "base_currency": "USD",
                "value_base": 15625.0,
                "id": "inv_1a2b3c4d",
                "last_valued": "2026-06-19T09:00:00Z",
                "created_at": "2026-01-15T08:00:00Z",
                "updated_at": "2026-06-19T09:00:00Z",
            }
        },
    )

    # Bounds belong on the write schemas only: a row stored before the bound existed must
    # stay readable, or that one row 500s this whole list. `kind` is the same case: `crypto` left
    # the write schemas (#1221). The ignores are that widening: mypy reads a field narrower on the
    # base than here as an unsafe override, pydantic does not.
    kind: str = Field(default="other", description="Asset class of the investment.")  # type: ignore[assignment]
    quantity: float | None = Field(
        default=None, description="Number of units or shares held, if applicable."
    )
    current_value: MoneyNumber | None = Field(  # type: ignore[assignment]  # the twin's Money, where a body sends a Decimal
        ..., description="Current market value in the investment's currency. Null where the stored value is no number."
    )
    cost_basis: MoneyNumber | None = Field(  # type: ignore[assignment]  # the twin's Money, where a body sends a Decimal
        default=None, description="Total amount originally invested, if known."
    )
    retirement_age: int | None = Field(
        default=None, description="Expected retirement age for the pension."
    )
    expected_monthly_payout: MoneyNumber | None = Field(  # type: ignore[assignment]  # the twin's Money, where a body sends a Decimal
        default=None, description="Expected monthly pension payout, in `base_currency`."
    )
    upo_year: int | None = Field(
        default=None, description="Year of the pension overview (UPO) the figures are based on."
    )

    id: str = Field(..., description="Unique investment identifier.")
    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    value_base: MoneyNumber | None = Field(
        default=None,
        description=(
            "`current_value` converted once into `base_currency`. None when `currency` has no "
            "exchange rate: withheld rather than estimated 1:1."
        ),
    )
    last_valued: datetime | None = Field(
        default=None, description="Timestamp of the last valuation update, if any."
    )
    created_at: datetime = Field(..., description="When the investment was created.")
    updated_at: datetime = Field(..., description="When the investment was last updated.")


class InvestmentSnapshotRead(MoneyTwins, EurNamesKept):
    """A historical valuation snapshot of an investment on a given date, in its own currency,
    built with the investment's `currency` beside the row.

    `value` was `value_eur` until #1850 and is still sent under that name for one release. It is
    `value`, not `value_base`: it was never in the base, but in the investment's own currency.
    """

    _eur_names = {"value_eur": "value"}
    money_twins = {"value": ("value_eur_minor", "currency")}

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "snap_1a2b3c4d",
                "investment_id": "inv_1a2b3c4d",
                "snapshot_date": "2026-06-19",
                "value": 12500.0,
                "source": "manual",
                "created_at": "2026-06-19T09:00:00Z",
                "updated_at": "2026-06-19T09:00:00Z",
            }
        },
    )

    id: str = Field(..., description="Unique snapshot identifier.")
    investment_id: str = Field(..., description="ID of the investment this snapshot belongs to.")
    snapshot_date: date = Field(..., description="Date the valuation applies to.")
    value: MoneyNumber | None = Field(
        ...,
        # The column is still `value_eur` (#1852 renames what the database holds).
        validation_alias=AliasChoices("value", "value_eur"),
        description=(
            "Valuation on the snapshot date, in the investment's currency (its `currency`), not "
            "converted; `value_eur` until #1850. Null where the stored value is no number."
        ),
    )
    source: str = Field(..., description="Origin of the valuation (e.g. 'manual', 'market').")
    created_at: datetime = Field(..., description="When the snapshot was created.")
    updated_at: datetime = Field(..., description="When the snapshot was last updated.")


class InvestmentSnapshotUpdate(EurNamesKept):
    """Correct one dated valuation (#1089): its date, its value, or both — in place, source kept.

    Moving a snapshot onto a date another one already holds is refused (409): one observation per
    date, the rule `add_snapshot` keeps. `value` is taken under its old name `value_eur` too, for
    one release (#1850).
    """

    _eur_names = {"value_eur": "value"}

    model_config = ConfigDict(json_schema_extra={"example": {"value": 12750.0}})

    snapshot_date: date | None = Field(default=None, description="The corrected date, when it changes.")
    value: AmountNumber | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("value", "value_eur"),
        description="The corrected value in the investment's currency, when it changes.",
    )


class InvestmentSnapshotCreate(EurNamesKept):
    """One hand-entered observation of what a holding was worth on a date.

    THE ONLY WAY A VALUE IS RECORDED NOW. With price syncing gone, a holding's value is a series
    of observations the owner typed, so the date is the payload rather than a decoration: without
    it the app cannot tell a figure entered this morning from one entered in March, which is the
    difference between a net worth and a guess.

    `value` is taken under its old name `value_eur` too, for one release (#1850).
    """

    _eur_names = {"value_eur": "value"}

    model_config = ConfigDict(
        json_schema_extra={"example": {"snapshot_date": "2026-06-19", "value": 12500.0}}
    )

    snapshot_date: date = Field(..., description="Date the valuation applies to.")
    value: AmountNumber = Field(
        ...,
        ge=0,
        validation_alias=AliasChoices("value", "value_eur"),
        description="Valuation on that date, in the investment's currency.",
    )


class InvestmentKindTotal(BaseModel):
    """One asset class of the active holdings, its figures in the base (`base_currency`)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"kind": "etf", "holding_count": 2, "value": 15300.0, "priced_value": 12500.0, "cost": 10000.0}
        }
    )

    kind: str = Field(..., description="The asset class, as the holdings carry it.")
    holding_count: int = Field(..., description="Active holdings of this class.")
    value: MoneyNumber | None = Field(..., description="The class's current value. None while any total is withheld.")
    priced_value: MoneyNumber | None = Field(
        ..., description="The value of the holdings of this class that carry a cost basis. None while any total is withheld."
    )
    cost: MoneyNumber | None = Field(..., description="Their cost basis. None while any total is withheld.")


class InvestmentSummary(BaseModel):
    """The active holdings' totals in the installation's base currency (#1849, #1850).

    Each currency's total is converted once; the classes' lines are spread over the totals, so they
    add up to them (the owner's decision V8). A return is `priced_value - cost`: the value of the
    holdings with a recorded cost against that cost, never a cost of zero for the others. A currency
    without an exchange rate withholds every figure and is named in `unconvertible_currencies`; a
    holding whose stored figure cannot be read withholds them too. Kinds of two signs in a column
    (a cost stored negative before its bound) are spread too (#2107).
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "holding_count": 3,
                "value": 18300.0,
                "priced_value": 12500.0,
                "cost": 10000.0,
                "kinds": [
                    {"kind": "etf", "holding_count": 2, "value": 15300.0, "priced_value": 12500.0, "cost": 10000.0},
                    {"kind": "pension", "holding_count": 1, "value": 3000.0, "priced_value": 0.0, "cost": 0.0},
                ],
                "unconvertible_currencies": [],
            }
        }
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    holding_count: int = Field(..., description="Active holdings.")
    value: MoneyNumber | None = Field(..., description="The active holdings' current value. None while withheld.")
    priced_value: MoneyNumber | None = Field(
        ..., description="The value of the holdings that carry a cost basis. None while withheld."
    )
    cost: MoneyNumber | None = Field(..., description="Their cost basis. None while withheld.")
    kinds: list[InvestmentKindTotal] = Field(
        default_factory=list, description="One line per asset class, the largest value first."
    )
    unconvertible_currencies: list[str] = Field(
        default_factory=list,
        description=(
            "Currencies held with no exchange rate; while one is named, the figures are null. Null "
            "figures with this list empty mean a holding's stored value or cost cannot be read (an "
            "infinity stored before it was refused): that holding lists with the figure null."
        ),
    )
