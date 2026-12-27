"""Schemas for reader-level preferences.

The VALUE is an opaque string on purpose. What is inside it is the browser's own shape — JSON for
the board's layout, ``"1"``/``"0"`` for a flag — and typing it here would be a second definition of
something only the frontend changes. The one thing the server does enforce is the allowlist of
keys and a size cap; both live in `app/models/reader_preference.py`, beside the reasoning.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ReaderPreferenceWrite(BaseModel):
    """One preference's new value."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"value": '{"hidden":["currency"],"version":7}'}},
    )

    value: str = Field(
        ...,
        description=(
            "The preference's value, opaque to the server. Capped at 64 KiB; the whole set "
            "measures about 1.4 kB in practice."
        ),
    )


class ReaderPreferences(BaseModel):
    """Every stored preference, keyed by name.

    A key the reader has never chosen is ABSENT rather than empty: the browser needs to tell "never
    chosen — keep what you have and offer it up" apart from "chosen, and it is nothing".
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "items": {
                    "dashboard.config": '{"hidden":[],"version":7}',
                    "dashboard.rest": "0",
                    "theme": "dark",
                }
            }
        }
    )

    items: dict[str, str] = Field(
        default_factory=dict,
        description="Stored preferences by key. Keys outside the allowlist are never returned.",
    )
