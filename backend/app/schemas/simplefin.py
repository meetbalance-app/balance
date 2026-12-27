"""Read and write models for the SimpleFIN Bridge routes (#1795).

Nothing here carries the access URL or the setup token back: the status says whether a connection
is stored, which institutions and accounts it syncs, and what the bridge last said, cleaned.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SimpleFinConnectRequest(BaseModel):
    """The setup token the reader copied from SimpleFIN Bridge."""

    setup_token: str = Field(
        ...,
        min_length=1,
        max_length=4096,
        description="The SimpleFIN setup token: the base64 of a claim URL. It works once.",
    )

    model_config = ConfigDict(
        json_schema_extra={"example": {"setup_token": "<the setup token SimpleFIN Bridge showed>"}}
    )


class SimpleFinLinkRequest(BaseModel):
    """The manual account a SimpleFIN account takes over (#1838)."""

    manual_account_id: str = Field(
        ..., min_length=1, max_length=128, description="The id of a manual account in the same currency."
    )

    model_config = ConfigDict(
        json_schema_extra={"example": {"manual_account_id": "3b9e0c4d-1f2a-4e5b-8c6d-7e8f9a0b1c2d"}}
    )


class SimpleFinLinkCandidateRead(BaseModel):
    """A manual account a SimpleFIN account may take over: one in its currency (#1838)."""

    account_id: str = Field(..., description="The manual account's id.")
    name: str = Field(..., description="The manual account's name.")
    transactions: int = Field(..., description="How many visible transactions it holds.")
    first_booking: date | None = Field(default=None, description="The day its first visible transaction stands on.")
    last_booking: date | None = Field(default=None, description="The day its last visible transaction stands on.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "3b9e0c4d-1f2a-4e5b-8c6d-7e8f9a0b1c2d",
                "name": "Chase checking",
                "transactions": 312,
                "first_booking": "2025-01-02",
                "last_booking": "2026-09-29",
            }
        }
    )


class SimpleFinLinkedRead(BaseModel):
    """The manual account a SimpleFIN account took over (#1838)."""

    name: str = Field(..., description="The manual account's name when it was linked.")
    history_from: date | None = Field(
        default=None, description="The day the account's first visible transaction stands on."
    )

    model_config = ConfigDict(
        json_schema_extra={"example": {"name": "Chase checking", "history_from": "2025-01-02"}}
    )


class SimpleFinAccountRead(BaseModel):
    """One account this connection syncs."""

    account_id: str = Field(..., description="The local account id.")
    name: str = Field(..., description="The account's name as SimpleFIN states it.")
    currency: str = Field(..., description="The account's ISO 4217 currency.")
    last_synced: datetime | None = Field(
        default=None, description="When this account's transactions were last written, UTC."
    )
    linked: SimpleFinLinkedRead | None = Field(
        default=None, description="The manual account it took over, when it took one over (#1838)."
    )
    link_candidates: list[SimpleFinLinkCandidateRead] = Field(
        default_factory=list,
        description=(
            "The manual accounts in its currency it may take over, by name; empty once it took one "
            "over (#1838)."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "7f1d3c2a-5b6e-5f00-9a1b-2c3d4e5f6a7b",
                "name": "TOTAL CHECKING",
                "currency": "USD",
                "last_synced": "2026-09-30T08:17:00Z",
                "linked": None,
                "link_candidates": [
                    {
                        "account_id": "3b9e0c4d-1f2a-4e5b-8c6d-7e8f9a0b1c2d",
                        "name": "Chase checking",
                        "transactions": 312,
                        "first_booking": "2025-01-02",
                        "last_booking": "2026-09-29",
                    }
                ],
            }
        }
    )


class SimpleFinInstitutionRead(BaseModel):
    """One bank connection at the bridge, and its accounts."""

    name: str = Field(..., description="The institution's name as SimpleFIN states it.")
    url: str | None = Field(default=None, description="The institution's website, when SimpleFIN names one.")
    accounts: list[SimpleFinAccountRead] = Field(
        default_factory=list, description="The accounts of this institution Balance syncs."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Chase Bank",
                "url": "https://www.chase.com",
                "accounts": [
                    {
                        "account_id": "7f1d3c2a-5b6e-5f00-9a1b-2c3d4e5f6a7b",
                        "name": "TOTAL CHECKING",
                        "currency": "USD",
                        "last_synced": "2026-09-30T08:17:00Z",
                    }
                ],
            }
        }
    )


class SimpleFinErrorRead(BaseModel):
    """One message from the bridge's error list, cleaned before it is shown."""

    code: str = Field(..., description="SimpleFIN's error code, e.g. `con.auth` or `act.missingdata`.")
    message: str = Field(..., description="SimpleFIN's message, with credentials and control characters removed.")
    institution: str | None = Field(default=None, description="The institution it is about, when it names a connection.")
    account_name: str | None = Field(default=None, description="The account it is about, when it names one.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "code": "con.auth",
                "message": "Authentication failed for Chase Bank",
                "institution": "Chase Bank",
                "account_name": None,
            }
        }
    )


class SimpleFinStatusRead(BaseModel):
    """Where the SimpleFIN Bridge connection stands."""

    connected: bool = Field(..., description="True when an access is stored; the access itself is never returned.")
    connected_at: datetime | None = Field(default=None, description="When the setup token was claimed, UTC.")
    revoked: bool = Field(
        default=False,
        description="True when SimpleFIN refused the access (403): syncing has stopped until the reader connects again.",
    )
    revoked_message: str | None = Field(default=None, description="What the refusal means and what to do.")
    last_sync_at: datetime | None = Field(default=None, description="When a SimpleFIN sync last wrote an account, UTC.")
    last_error: str | None = Field(default=None, description="Why the last SimpleFIN request failed, when it did.")
    errors: list[SimpleFinErrorRead] = Field(
        default_factory=list, description="The bridge's error list from the last sync, cleaned."
    )
    institutions: list[SimpleFinInstitutionRead] = Field(
        default_factory=list, description="The institutions and accounts this connection syncs."
    )
    history_complete: bool = Field(
        default=False, description="True once the history was read back as far as the bank or the history setting goes."
    )
    requests_last_day: int = Field(default=0, description="Requests sent to SimpleFIN in the last 24 hours.")
    request_budget: int = Field(..., description="The most requests Balance sends in 24 hours; SimpleFIN allows about 24.")
    next_request_at: datetime | None = Field(
        default=None, description="When the budget allows a request again, when it is spent; UTC."
    )
    next_sync_at: datetime | None = Field(default=None, description="When the scheduled sync runs next, when one is scheduled.")
    has_manual_accounts: bool = Field(
        default=False,
        description=(
            "True when any manual account exists, in any currency: a SimpleFIN account with none in "
            "its own then says so in place of the link (#1838)."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "connected": True,
                "connected_at": "2026-09-29T19:02:11Z",
                "revoked": False,
                "revoked_message": None,
                "last_sync_at": "2026-09-30T08:17:00Z",
                "last_error": None,
                "errors": [],
                "institutions": [
                    {
                        "name": "Chase Bank",
                        "url": "https://www.chase.com",
                        "accounts": [
                            {
                                "account_id": "7f1d3c2a-5b6e-5f00-9a1b-2c3d4e5f6a7b",
                                "name": "TOTAL CHECKING",
                                "currency": "USD",
                                "last_synced": "2026-09-30T08:17:00Z",
                            }
                        ],
                    }
                ],
                "history_complete": True,
                "requests_last_day": 3,
                "request_budget": 20,
                "next_request_at": None,
                "next_sync_at": "2026-09-30T14:17:00Z",
                "has_manual_accounts": False,
            }
        }
    )


class SimpleFinDisconnectRead(BaseModel):
    """The answer to forgetting the SimpleFIN access."""

    status: Literal["ok"] = Field(..., description="Always `ok`; nothing stored is a 404 with a code.")
    message: str = Field(..., description="What was forgotten, what stays, and where the access is revoked.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "ok",
                "message": "The SimpleFIN access was forgotten; your accounts and transactions stay. "
                "Revoke the access at SimpleFIN Bridge too.",
            }
        }
    )
