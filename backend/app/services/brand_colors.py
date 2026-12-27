"""The backend's mirror of the LIGHT palette — one place, parity-tested.

Backend surfaces cannot read CSS custom properties: the Excel workbook draws with literal
colours, and email clients strip `var()`. Before this module each of them carried its own
hardcoded hexes, and they had drifted a long way — the annual-report PDF (retired with #734)
was rendering in **Tailwind indigo**, and the report emails in Tailwind greys. Neither had
ever been touched by a palette change, so a redesign updated the app and left every
printed and emailed artefact behind.

Everything here mirrors the LIGHT theme, because both surfaces render light: a PDF is
printed and an email has no theme.

Keep in lockstep with ``frontend/src/app/globals.css``. ``tests/test_brand_colors.py``
parses the CSS and asserts every value below matches, so a palette change either updates
this file or fails the build. That is the whole point — the next palette must reach the
PDF and the email without anyone remembering.

Related: ``category_palette.py`` mirrors the *categorical* ladder for stored category
colours, under the same parity discipline.
"""

from __future__ import annotations

from typing import Final

BG_BASE: Final[str] = "#f3f0ec"
BG_SURFACE: Final[str] = "#f8f5f1"
BG_ELEVATED: Final[str] = "#efece6"
BG_TINT: Final[str] = "#f6f4f1"

BORDER: Final[str] = "#e1ded6"
BORDER_STRONG: Final[str] = "#cfcbc1"
BORDER_SOFT: Final[str] = "#ece9e3"

TEXT_PRIMARY: Final[str] = "#241e16"
TEXT_SECONDARY: Final[str] = "#574e42"
TEXT_MUTED: Final[str] = "#6e6355"
TEXT_SUBTLE: Final[str] = "#8c8175"

# Fill and text roles differ where the fill does not clear AA as type (ADR-0017
# decision 9). Use the *_TEXT value for anything a reader has to read.
INCOME: Final[str] = "#1f5540"
INCOME_TEXT: Final[str] = "#1f5540"
INCOME_SOFT: Final[str] = "#e4ebe2"
EXPENSE: Final[str] = "#a54d3e"
EXPENSE_TEXT: Final[str] = "#9a4834"
EXPENSE_SOFT: Final[str] = "#f2e3de"
TRANSFER: Final[str] = "#6b6357"
TRANSFER_SOFT: Final[str] = "#e8e5de"
WARN: Final[str] = "#9f7c16"
WARN_SOFT: Final[str] = "#f0e7d6"
DANGER: Final[str] = "#7a2a1e"
DANGER_SOFT: Final[str] = "#f0ddd6"

ACCENT: Final[str] = "#241e16"
ACCENT_TEXT: Final[str] = "#241e16"
ACCENT_SOFT: Final[str] = "#ebe7e0"

# The wordmark. Ink and cream are the logo's own two tones, deliberately NOT the theme's
# text colours — the mark keeps its weight on any ground.
BRAND_INK: Final[str] = "#2a241b"
BRAND_CREAM: Final[str] = "#ece4d3"
BRAND_DOT: Final[str] = "#b1a07f"

WHITE: Final[str] = "#ffffff"

# Re-exported from the categorical mirror so a caller needing chart colours has one
# import rather than two, and cannot pick a tone that disagrees with a stored row.
from app.services.category_palette import CAT_TONES, NEUTRAL  # noqa: E402

__all__ = [
    "ACCENT",
    "ACCENT_SOFT",
    "ACCENT_TEXT",
    "BG_BASE",
    "BG_ELEVATED",
    "BG_SURFACE",
    "BG_TINT",
    "BORDER",
    "BORDER_SOFT",
    "BORDER_STRONG",
    "BRAND_CREAM",
    "BRAND_DOT",
    "BRAND_INK",
    "CAT_TONES",
    "DANGER",
    "DANGER_SOFT",
    "EXPENSE",
    "EXPENSE_SOFT",
    "EXPENSE_TEXT",
    "INCOME",
    "INCOME_SOFT",
    "INCOME_TEXT",
    "NEUTRAL",
    "TEXT_MUTED",
    "TEXT_PRIMARY",
    "TEXT_SECONDARY",
    "TEXT_SUBTLE",
    "TRANSFER",
    "TRANSFER_SOFT",
    "WARN",
    "WARN_SOFT",
    "WHITE",
]
