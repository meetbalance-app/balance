"""The installation's country, timezone and base currency, as Settings -> Region reads and writes them
(#1799, #1851)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core import money, region
from app.core.region import BankRoute, Weekday


class InstallationRegion(BaseModel):
    """The installation's country and timezone, and what the country decides."""

    country: str = Field(..., description="ISO 3166-1 alpha-2; NL until one is chosen.")
    timezone: str = Field(
        ..., description="IANA zone: the clock of every day, month and scheduled job; Europe/Amsterdam until one is chosen."
    )
    currency: str = Field(
        ..., description="ISO 4217: the currency a NEW account, asset or investment starts in when none is given."
    )
    bank_route: BankRoute = Field(
        ...,
        description="Which bank connection is offered: Enable Banking in the EEA and the UK, SimpleFIN "
        "Bridge in the US and Canada, statement import everywhere else.",
    )
    first_weekday: Weekday = Field(..., description="The first day of the week in the country (CLDR).")
    price_index: bool = Field(
        ..., description="Whether a price index ships for the country; without one Insights shows amounts as spent."
    )
    chosen: bool = Field(
        ...,
        description="Whether the country was ever chosen (at the first start, in Settings or in .env). Until it "
        "is, dates and numbers are written in the notation of the reader's language, as before the setting.",
    )
    base_currency: str = Field(
        ...,
        description="ISO 4217: the installation's base currency (#1851), the currency every figure that folds "
        "amounts together is computed and shown in. Chosen at the first start from the country: its currency "
        "where the ECB publishes a rate for it, else EUR. EUR on every installation from before the choice.",
    )
    base_currency_fixed: bool = Field(
        ...,
        description="Whether the base currency is fixed: once the ledger has data (an account, a transaction, a "
        "manual asset, an investment or a crypto wallet) it cannot change, and a new country leaves it.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "country": region.DEFAULT_COUNTRY,
                "timezone": region.DEFAULT_TIMEZONE,
                "currency": "EUR",
                "bank_route": "enable_banking",
                "first_weekday": "mon",
                "price_index": True,
                "chosen": True,
                "base_currency": "EUR",
                "base_currency_fixed": True,
            }
        }
    )


class RegionCountry(BaseModel):
    """One country an installation can have, with what it decides."""

    code: str = Field(..., description="ISO 3166-1 alpha-2.")
    currency: str = Field(..., description="ISO 4217: the default currency of a new account there.")
    bank_route: BankRoute = Field(..., description="The bank connection offered there.")
    base_currency: str = Field(
        ..., description="ISO 4217: the base currency an installation there starts with (#1851)."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"code": "US", "currency": "USD", "bank_route": "simplefin", "base_currency": "USD"}
        }
    )


class RegionOptions(BaseModel):
    """What the Region settings can choose from."""

    countries: list[RegionCountry] = Field(..., description="Every country, alpha-2, sorted by code.")
    timezones: list[str] = Field(..., description="Every IANA zone this installation's tz database knows.")
    base_currencies: list[str] = Field(
        ...,
        description="Every currency that can be the base, sorted: the ones the ECB publishes a rate for, and EUR.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "countries": [
                    {"code": "NL", "currency": "EUR", "bank_route": "enable_banking", "base_currency": "EUR"},
                    {"code": "US", "currency": "USD", "bank_route": "simplefin", "base_currency": "USD"},
                ],
                "timezones": ["America/New_York", "Europe/London"],
                "base_currencies": ["CHF", "EUR", "GBP", "USD"],
            }
        }
    )


class RegionWrite(BaseModel):
    """A new country, timezone or base currency, or several at once; an unknown value is a 422."""

    country: str | None = Field(None, description="ISO 3166-1 alpha-2.")
    timezone: str | None = Field(None, description="IANA zone name, e.g. America/New_York.")
    base_currency: str | None = Field(
        None,
        description="ISO 4217 (#1851), lower case taken as capitals. Refused with 422 and the reason for a code "
        "that does not exist (#1886) or a currency the ECB publishes no rate for, and with 409 once the ledger "
        "has data. Without it, a new country brings its own base while the ledger is empty.",
    )

    @field_validator("country")
    @classmethod
    def _known_country(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip().upper()
        if not region.is_country(v):
            raise ValueError("country must be an ISO 3166-1 alpha-2 code")
        return v

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not region.is_timezone(v):
            raise ValueError("timezone must be an IANA zone name, e.g. America/New_York")
        return v

    @field_validator("base_currency")
    @classmethod
    def _currency_code(cls, v: str | None) -> str | None:
        # A code that exists first (#1886), then `base_currency.choose` asks for an ECB quote.
        return None if v is None else money.currency_code(v)

    model_config = ConfigDict(
        json_schema_extra={"example": {"country": "US", "timezone": "America/New_York"}}
    )
