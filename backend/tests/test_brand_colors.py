"""The backend palette mirror must agree with the shipped CSS, value for value.

This is the mechanism that makes a palette change reach the PDF exporter and the report
emails. Before it existed, those two surfaces carried their own hexes — Tailwind indigo
and Tailwind greys — and no palette change had ever touched them.

The test parses `globals.css` rather than importing anything, so it fails on the day the
CSS changes and the mirror does not.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from app.services import brand_colors as bc

CSS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "app" / "globals.css"


def _light_tokens() -> dict[str, str]:
    """Every `--c-*: r g b;` declaration in the `:root` block, as hex."""
    text = CSS.read_text(encoding="utf-8")
    start = text.index(":root {")
    depth = 0
    end = start
    for i in range(text.index("{", start), len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                end = i
                break
    block = text[start:end]
    return {
        m.group(1): "#{:02x}{:02x}{:02x}".format(*(int(v) for v in m.group(2).split()))
        for m in re.finditer(r"--(c[0-9]+|c-[a-z0-9-]+):\s*(\d+ \d+ \d+);", block)
    }


# constant on this module -> CSS custom property (without the `--` prefix)
MIRRORED: dict[str, str] = {
    "BG_BASE": "c-bg-base",
    "BG_SURFACE": "c-bg-surface",
    "BG_ELEVATED": "c-bg-elevated",
    "BG_TINT": "c-bg-tint",
    "BORDER": "c-border",
    "BORDER_STRONG": "c-border-strong",
    "BORDER_SOFT": "c-border-soft",
    "TEXT_PRIMARY": "c-text-primary",
    "TEXT_SECONDARY": "c-text-secondary",
    "TEXT_MUTED": "c-text-muted",
    "TEXT_SUBTLE": "c-text-subtle",
    "INCOME": "c-income",
    "INCOME_TEXT": "c-income-text",
    "INCOME_SOFT": "c-income-soft",
    "EXPENSE": "c-expense",
    "EXPENSE_TEXT": "c-expense-text",
    "EXPENSE_SOFT": "c-expense-soft",
    "TRANSFER": "c-transfer",
    "TRANSFER_SOFT": "c-transfer-soft",
    "WARN": "c-warn",
    "WARN_SOFT": "c-warn-soft",
    "DANGER": "c-danger",
    "DANGER_SOFT": "c-danger-soft",
    "ACCENT": "c-accent",
    "ACCENT_TEXT": "c-accent-text",
    "ACCENT_SOFT": "c-accent-soft",
    "NEUTRAL": "c-neutral",
    # The wordmark's own tones. These were consumed by the PDF cover and the alert email
    # while sitting OUTSIDE this dict, so a palette change could move the token and leave
    # the mirror behind with nothing failing — the exact gap this module exists to close,
    # reproduced one level down. They are theme-independent by design (the mark keeps its
    # weight on any ground), which is a reason for their VALUE, not a reason to leave them
    # ungated.
    "BRAND_INK": "c-brand-ink",
    "BRAND_CREAM": "c-brand-cream",
    "BRAND_DOT": "c-brand-dot",
}

# Constants that deliberately mirror NO token, each with why. Listed rather than ignored so
# that `test_every_colour_constant_is_accounted_for` can prove the set is closed: a new
# constant must be classified, and cannot slip through as "probably fine".
UNMIRRORED: dict[str, str] = {
    "WHITE": "literal #ffffff — paper, not a theme colour. No token exists and none should.",
}


@pytest.mark.parametrize(("const", "token"), sorted(MIRRORED.items()))
def test_constant_matches_the_shipped_css_token(const: str, token: str) -> None:
    tokens = _light_tokens()
    assert token in tokens, f"--{token} is gone from globals.css; update brand_colors.py"
    assert getattr(bc, const) == tokens[token], (
        f"brand_colors.{const} is {getattr(bc, const)} but --{token} ships "
        f"{tokens[token]}. A palette change must update the mirror, or the PDF exporter "
        f"and report emails keep the old colours."
    )


def test_every_colour_constant_is_accounted_for() -> None:
    """No colour constant may exist without being either mirrored or explained.

    Coverage that is a hand-maintained list silently stops covering the moment someone adds
    a constant and forgets the list. This asserts the set is CLOSED, so the omission fails
    here instead of surfacing as an off-brand PDF months later.
    """
    constants = {
        name
        for name, value in vars(bc).items()
        if isinstance(value, str) and value.startswith("#") and not name.startswith("_")
    }
    unaccounted = constants - set(MIRRORED) - set(UNMIRRORED)
    assert not unaccounted, (
        f"brand_colors defines {sorted(unaccounted)} with no entry in MIRRORED (which token "
        f"it mirrors) or UNMIRRORED (why it has none). Classify it — an unclassified colour "
        f"is how the PDF exporter ended up rendering in Tailwind indigo."
    )
    stale = (set(MIRRORED) | set(UNMIRRORED)) - constants
    assert not stale, (
        f"{sorted(stale)} are listed here but no longer exist in brand_colors.py; remove "
        f"them so this file cannot claim coverage it does not have."
    )


def test_categorical_ladder_is_re_exported_intact() -> None:
    tokens = _light_tokens()
    assert list(bc.CAT_TONES) == [tokens[f"c{i}"] for i in range(1, len(bc.CAT_TONES) + 1)]




def _hexes_in_emitted_strings(source: str) -> list[tuple[int, str]]:
    """Every colour hex in text this module can EMIT — never in a comment or a docstring.

    3-digit hex counts. The 6-digit-only pattern let `color:#666` and `color:#999` sit in
    `email_alerts.py`'s own HTML — inside a file this check already scanned — because CSS
    shorthand never matched. A gate blind to the shortest form of the thing it looks for reads as
    coverage without being any.

    AND AN ISSUE NUMBER IS NOT A COLOUR. Once shorthand counted, `(#912)` in a docstring became a
    finding: every decimal issue reference between #100 and #999 is also a valid CSS shorthand, so
    the gate forbade this repository's own way of citing an issue in exactly the three files it
    watches. Scanning the parsed source instead of the raw lines settles it without weakening
    anything — comments and docstrings are not emitted, so a hex in one cannot reach a reader, and
    every hex that CAN reach one lives in a string literal this walk still sees, f-strings
    included.
    """
    tree = ast.parse(source)
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = getattr(node, "body", [])
            first = body[0] if body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                docstrings.add(id(first.value))

    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in docstrings:
            continue
        for hexval in re.findall(r"#(?:[0-9a-fA-F]{3}){1,2}\b", node.value):
            found.append((node.lineno, hexval))
    return found

def test_no_backend_surface_hardcodes_a_hex_outside_the_mirror() -> None:
    """The point of the mirror: nothing downstream may re-invent a colour.

    Scoped to the surfaces that were actually drifting. `category_palette.py` and this
    module ARE the sources, and demo seed data is checked separately.
    """
    root = Path(__file__).resolve().parents[1] / "app"
    known = {
        v.lower()
        for k, v in vars(bc).items()
        if isinstance(v, str) and v.startswith("#") and not k.startswith("_")
    } | {t.lower() for t in bc.CAT_TONES}

    del known  # the check below is stricter: no hex at all, not "a known hex"

    offenders: list[str] = []
    for name in (
        "services/report_workbook.py",
        "services/report_mailer.py",
        "services/email_alerts.py",
    ):
        path = root / name
        if not path.exists():
            continue
        for lineno, hexval in _hexes_in_emitted_strings(path.read_text(encoding="utf-8")):
            offenders.append(f"{name}:{lineno}: {hexval}")

    assert not offenders, (
        "backend surfaces carry hardcoded colours:\n  "
        + "\n  ".join(offenders)
        + "\nImport app.services.brand_colors and interpolate. A hex that merely MATCHES "
        "the palette today still will not follow it tomorrow, which is the whole failure "
        "this module exists to stop."
    )
