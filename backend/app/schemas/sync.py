"""Read models for the Enable Banking routes that answered with a bare `JSONResponse` (#1030).

Five routes stood on `response_model=None` — the only five under `endpoints/` — so the OpenAPI
snapshot said `{}` for each, `check_api_docs.py` could not see a drift, and the frontend typed
them by hand inline. `docs/rules/config-and-conventions.md` says every JSON route carries a
Pydantic model and the exceptions are binary, file, redirect and stream. These are the five.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AspspListRead(BaseModel):
    """The banks that can be linked in a country, and how long a consent each grants."""

    country: str = Field(..., description="The two-letter ISO country the list is for.")
    aspsps: list[str] = Field(..., description="Bank names, in the provider's order, without duplicates.")
    consent_days: dict[str, int | None] = Field(
        default_factory=dict,
        description="Per bank name, the longest consent it grants in days (#1038); null when the bank does not say.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"country": "NL", "aspsps": ["ING", "Rabobank"], "consent_days": {"ING": 90, "Rabobank": 180}}
        }
    )


class ConnectRead(BaseModel):
    """Where to send the reader to authorise at the bank."""

    auth_url: str = Field(..., description="The bank's authorisation URL; open it in the browser.")
    message: str = Field(..., description="What to do with it.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"auth_url": "https://bank.example/auth", "message": "Open this URL in your browser."}}
    )


class CallbackRead(BaseModel):
    """The session the bank's return created, when the caller asked for JSON instead of the redirect."""

    status: Literal["ok"] = Field(..., description="Always `ok`; a failed return is a redirect or a 400 with a code.")
    message: str = Field(..., description="How many accounts this session links, and the total.")
    session_id: str | None = Field(default=None, description="The provider's session id.")
    accounts: list[dict[str, Any]] = Field(default_factory=list, description="The accounts the session lists, as the provider sent them.")
    total_sessions: int = Field(..., description="How many sessions are linked after this one.")
    remaining: int | None = Field(default=None, description="In batch recovery: how many known accounts still have no session.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "ok",
                "message": "Session created. 2 account(s) linked. Total linked: 1.",
                "session_id": "8d4c2e5a-0000-0000-0000-000000000000",
                "accounts": [{"uid": "acc-1", "name": "Current account", "iban": "NL00BANK0000000001"}],
                "total_sessions": 1,
                "remaining": None,
            }
        }
    )


class LinkedAccountRead(BaseModel):
    """One account a session lists, resolved to the row it stands for."""

    uid: str = Field(..., description="The provider's account uid under this session.")
    name: str | None = Field(default=None, description="The account's name.")
    iban: str | None = Field(default=None, description="The IBAN, or null when the provider sent none.")
    identification: str | None = Field(default=None, description="Another identifier when there is no IBAN (a card number, a hash).")
    account_id: str | None = Field(
        default=None,
        description="The stored account this entry stands for (#1179): its own uid when a row carries it, else the row an earlier consent created for the same account. Null when nothing stored matches.",
    )

    model_config = ConfigDict(
        json_schema_extra={"example": {"uid": "acc-1", "name": "Current account", "iban": "NL00BANK0000000001", "identification": None, "account_id": "acc-1"}}
    )


class BankSessionRead(BaseModel):
    """One bank link as the settings screen shows it — a provider session, or a local-only account standing in for one."""

    session_id: str = Field(..., description="The provider's session id, or `db-only:<account id>` for a local-only account.")
    accounts: list[LinkedAccountRead] = Field(default_factory=list, description="The accounts under this link.")
    valid_until: str | None = Field(default=None, description="When the consent ends (ISO 8601), or null.")
    reconnect_required: bool = Field(..., description="Whether the reader has to link the bank again.")
    no_accounts_from_bank: bool = Field(..., description="Whether the bank returned no accounts for this session.")
    aspsp_name: str | None = Field(default=None, description="The bank's name.")
    aspsp_country: str | None = Field(default=None, description="The bank's country.")
    psu_type: str | None = Field(default=None, description="`personal` or `business`; absent for a local-only account.")
    can_disconnect: bool = Field(..., description="Whether `DELETE /sync/disconnect/{id}` applies to this link.")
    source: Literal["session", "database_only"] = Field(..., description="A provider session, or an account with no session behind it.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "session_id": "8d4c2e5a-0000-0000-0000-000000000000",
                "accounts": [{"uid": "acc-1", "name": "Current account", "iban": "NL00BANK0000000001", "identification": None, "account_id": "acc-1"}],
                "valid_until": "2026-12-14T00:00:00Z",
                "reconnect_required": False,
                "no_accounts_from_bank": False,
                "aspsp_name": "ING",
                "aspsp_country": "NL",
                "psu_type": "personal",
                "can_disconnect": True,
                "source": "session",
            }
        }
    )


class SessionsListRead(BaseModel):
    """Every bank link, as the settings screen lists them."""

    sessions: list[BankSessionRead] = Field(default_factory=list, description="The links.")
    total: int = Field(..., description="How many.")

    model_config = ConfigDict(json_schema_extra={"example": {"sessions": [], "total": 0}})


class DisconnectRead(BaseModel):
    """The answer to removing a bank link."""

    status: Literal["ok"] = Field(..., description="Always `ok`; a refusal is a 4xx or 502 with a code.")
    message: str = Field(..., description="Which session was removed.")
    warning: str | None = Field(default=None, description="Set when the row was removed locally while the provider refused to close the consent (`?force=true`, #1101).")

    model_config = ConfigDict(json_schema_extra={"example": {"status": "ok", "message": "Session 8d4c2e5a removed.", "warning": None}})
