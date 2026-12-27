from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION, EurNamesKept
from app.schemas.money import MoneyNumber, MoneyTwins, Quantity

Blockchain = Literal["BTC", "ETH"]

_BTC_LEGACY = re.compile(r"^[13][a-km-zA-HJ-NP-Z1-9]{25,34}$")
_BTC_BECH32 = re.compile(r"^(bc1|BC1)[0-9a-zA-HJ-NP-Z]{6,87}$")
_ETH_ADDR = re.compile(r"^0x[0-9a-fA-F]{40}$")


def _validate_address(blockchain: str, address: str) -> str:
    if blockchain == "BTC":
        if not (_BTC_LEGACY.match(address) or _BTC_BECH32.match(address)):
            raise ValueError(
                "Invalid Bitcoin address (expected P2PKH, P2SH or Bech32 P2WPKH)."
            )
    elif blockchain == "ETH" and not _ETH_ADDR.match(address):
        raise ValueError(
            "Invalid Ethereum address (expected 0x followed by 40 hex characters)."
        )
    return address


class CryptoWalletCreate(BaseModel):
    """Payload to register a crypto wallet to track by its public address."""

    label: str = Field(..., max_length=255, description="Human-readable wallet label.")
    blockchain: Blockchain = Field(
        ..., description="Blockchain network of the wallet ('BTC' or 'ETH')."
    )
    address: str = Field(
        ..., max_length=128, description="Public on-chain wallet address."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "label": "Cold storage",
                "blockchain": "BTC",
                "address": "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq",
            }
        }
    )

    @field_validator("address")
    @classmethod
    def validate_address(cls, v: str, info: object) -> str:
        data = getattr(info, "data", {})
        blockchain = data.get("blockchain", "")
        if blockchain:
            return _validate_address(blockchain, v.strip())
        return v.strip()


class CryptoWalletUpdate(BaseModel):
    """Partial update for a crypto wallet — all fields optional."""

    label: str | None = Field(
        default=None, max_length=255, description="New wallet label."
    )
    is_active: bool | None = Field(
        default=None, description="Whether the wallet is actively synced."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "label": "Hardware wallet",
                "is_active": True,
            }
        }
    )


class CryptoWalletRead(MoneyTwins, EurNamesKept):
    """A tracked crypto wallet with its latest synced balances."""

    _eur_names = {"balance_eur": "balance_base"}
    money_twins = {"balance_base": ("balance_eur_minor", None)}

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "wallet_1a2b3c4d",
                "label": "Cold storage",
                "blockchain": "BTC",
                "address": "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq",
                "base_currency": "USD",
                "balance_native": 0.5,
                "balance_base": 31250.0,
                "last_synced_at": "2026-06-19T10:30:00Z",
                "last_error": None,
                "is_active": True,
                "created_at": "2026-06-01T08:00:00Z",
                "updated_at": "2026-06-19T10:30:00Z",
            }
        },
    )

    id: str = Field(..., description="Unique wallet identifier.")
    label: str = Field(..., description="Human-readable wallet label.")
    blockchain: str = Field(..., description="Blockchain network of the wallet.")
    address: str = Field(..., description="Public on-chain wallet address.")
    balance_native: Quantity = Field(
        ..., description="Latest balance in the chain's native unit (e.g. BTC, ETH)."
    )
    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    balance_base: MoneyNumber | None = Field(
        ...,
        # The column is still `balance_eur` (#1852 renames what the database holds).
        validation_alias=AliasChoices("balance_base", "balance_eur"),
        description=(
            "Latest balance converted to the base currency (`base_currency`); `balance_eur` until "
            "#1850. Null where the stored value is no number."
        ),
    )
    last_synced_at: datetime | None = Field(
        ..., description="Timestamp of the last successful balance sync, if any."
    )
    last_error: str | None = Field(
        ..., description="Error message from the last failed sync, if any."
    )
    is_active: bool = Field(..., description="Whether the wallet is actively synced.")
    created_at: datetime = Field(..., description="When the wallet was registered.")
    updated_at: datetime = Field(..., description="When the wallet was last updated.")
