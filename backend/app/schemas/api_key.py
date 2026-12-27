from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

# Available scopes.
VALID_SCOPES = frozenset({"read", "write", "sync", "admin"})


class ApiKeyCreate(BaseModel):
    """Request payload to create a new machine API key."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "CI pipeline",
                "scopes": ["read", "sync"],
                "expires_at": "2026-12-31T23:59:59Z",
                "current_password": "correct horse battery",
                "totp_code": "123456",
            }
        }
    )

    name: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Human-readable name identifying the API key.",
    )
    scopes: list[str] = Field(
        default_factory=list,
        description="List of permission scopes granted to the key (read, write, sync, admin).",
    )
    expires_at: datetime | None = Field(
        default=None,
        description="Optional expiry timestamp after which the key is no longer valid.",
    )
    # THE STEP-UP (#1584): asked once setup is complete, as a new passkey asks for it (#1353).
    current_password: str | None = Field(
        default=None,
        min_length=1,
        max_length=256,
        description=(
            "The user's current password, asked once setup is complete: creating a key is a "
            "step-up, as adding a passkey is (#1584)."
        ),
    )
    totp_code: str | None = Field(
        default=None,
        min_length=6,
        max_length=8,
        description=(
            "The current code from the authenticator app, asked with the password once setup is "
            "complete. A code works once."
        ),
    )


class ApiKeyRead(BaseModel):
    """A stored API key with its metadata, excluding the secret value."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "name": "CI pipeline",
                "key_prefix": "bal_a1b2c3",
                "scopes": ["read", "sync"],
                "is_active": True,
                "last_used_at": "2026-06-19T08:15:00Z",
                "expires_at": "2026-12-31T23:59:59Z",
                "created_at": "2026-06-01T12:00:00Z",
                "updated_at": "2026-06-19T08:15:00Z",
            }
        },
    )

    id: int = Field(..., description="Unique identifier of the API key.")
    name: str = Field(..., description="Human-readable name identifying the API key.")
    key_prefix: str = Field(..., description="Non-secret prefix used to identify the key.")
    scopes: list[str] = Field(..., description="List of permission scopes granted to the key.")
    is_active: bool = Field(..., description="Whether the key is currently active and usable.")
    last_used_at: datetime | None = Field(..., description="Timestamp of the most recent use, if any.")
    expires_at: datetime | None = Field(..., description="Expiry timestamp after which the key is invalid, if set.")
    created_at: datetime = Field(..., description="Timestamp when the key was created.")
    updated_at: datetime = Field(..., description="Timestamp when the key was last updated.")


class ApiKeyCreated(ApiKeyRead):
    """Returned once on creation — contains the plaintext key."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "name": "CI pipeline",
                "key_prefix": "bal_a1b2c3",
                "scopes": ["read", "sync"],
                "is_active": True,
                "last_used_at": None,
                "expires_at": "2026-12-31T23:59:59Z",
                "created_at": "2026-06-01T12:00:00Z",
                "updated_at": "2026-06-01T12:00:00Z",
                "plaintext_key": "bal_a1b2c3d4e5f6g7h8i9j0",
            }
        },
    )

    plaintext_key: str = Field(..., description="The full plaintext key, shown only once at creation time.")
