"""Canonical category → palette-tone mapping (ADR-0017).

The single backend source of truth for what colour a category is. It reproduces
``getCategoryColor`` from ``frontend/src/lib/colors.ts`` exactly — same tones, same
assignment map, same hash — so a row written by the recolour script agrees with what
the frontend computes for the same id.

Only the LIGHT tones live here. Colour is stored theme-agnostically; the frontend
resolves dark from the same slot via ``useChartColors()``.

Keep in lockstep with ``frontend/src/lib/colors.ts``. ``tests/test_category_palette.py``
asserts the two agree by parsing the TypeScript, so a drift fails the build.
"""

from __future__ import annotations

from typing import Final, Literal, cast

# ── Papier — the four fixed tones. Approved; never derived, never adjusted. ────
CAT_TONES: Final[tuple[str, ...]] = (
    "#2b3a31",  # Ink Green
    "#5c6b5c",  # Sage Deep
    "#a88c5c",  # Muted Ochre
    "#d8cfbc",  # Pale Sand
)
NEUTRAL: Final[str] = "#928c80"

# Semantic tones a category may take instead of a chart slot.
SEMANTIC: Final[dict[str, str]] = {
    "income": "#1f5540",
    # A lighter green from the same family. Needed because the income family has
    # FOUR members and only three textures, and the breakdown endpoint returns a
    # parent alongside its own children (dashboard.py: "Ensure parents are present
    # when only subcategories have spend"), so parent and child genuinely co-occur.
    "incomeSoftBright": "#7a9472",
    "transfer": "#6b6357",
    "accent": "#241e16",
    "subtle": "#8c8175",
}

# Category → (tone slot | semantic key, texture). Generated then frozen; mirrors
# CATEGORY_INDEX_BY_ID in frontend/src/lib/colors.ts entry for entry.
#
# Every category carries an EXPLICIT pair rather than inheriting its parent's tone.
#
# Guaranteed by construction, asserted in tests/test_category_palette.py:
#   - the 8 spend TOP-LEVELS occupy 8 distinct combinations (the dashboard donut)
#   - SIBLINGS under one parent are pairwise distinct, and differ from the parent
#   - all 12 combinations are in use, 2-3 categories each; a 4th only where a family needs it
# 26 categories over 12 combinations makes cross-FAMILY sharing unavoidable; those
# never appear as siblings, and direct labelling carries identity beyond the twelve.
ASSIGNMENT: Final[dict[str, tuple[int | str, str]]] = {
    "cat_construction_deposit": (0, "hatch"),
    "cat_clothing": (0, "solid"),
    "cat_dining": (0, "hatch"),
    "cat_education": (0, "solid"),
    "cat_energy": (0, "stipple"),
    "cat_entertainment": (3, "hatch"),
    "cat_fixed_costs": (1, "solid"),
    "cat_groceries": (2, "solid"),
    "cat_health": (2, "hatch"),
    "cat_home": (1, "solid"),
    "cat_housing": (1, "hatch"),
    "cat_insurance": (1, "hatch"),
    "cat_loans": (1, "stipple"),
    "cat_other_entertainment": (0, "hatch"),
    "cat_other_fixed_costs": (2, "solid"),
    "cat_personal_care": (3, "stipple"),
    "cat_pets": (2, "hatch"),
    "cat_childcare": (1, "stipple"),
    "cat_gifts": (3, "stipple"),
    "cat_charity": (0, "stipple"),
    # KINDEREN'S TONE, by her five-step rule of 22 September 2026: not the child's tone
    # (Kinderopvang is `--c2` stipple, and parent and child appear together when the group opens),
    # not the neutral (that one means "no name here"), then the least-occupied tone among the eight
    # top-level groups in `--c1 … --c4` order, and within it the first free texture in the order
    # solid, hatch, stipple. A GATE DECIDES THE TIE: `test_no_combination_is_overcrowded` allows at
    # most three categories on one pair, and every `--c1` and `--c2` pair already carries three.
    # `--c3` and `--c4` carry two each; order takes `--c3`, where only stipple is free.
    "cat_children": (2, "stipple"),
    "cat_shopping": (1, "hatch"),
    "cat_sport": (0, "stipple"),
    "cat_subscriptions": (2, "stipple"),
    "cat_tax": (3, "solid"),
    "cat_telecom": (3, "hatch"),
    "cat_transport": (3, "solid"),
    "cat_travel": (1, "solid"),
    "cat_renovation": (1, "stipple"),
    "cat_wonen": (0, "solid"),
    "cat_income_oneoff": ("incomeSoftBright", "solid"),
    "cat_cash": ("subtle", "hatch"),
    "cat_income": ("income", "solid"),
    "cat_income_other": ("income", "stipple"),
    "cat_internal": ("transfer", "solid"),
    # PROVISIONAL — pending the designer's answer. "Savings & Investments" is the one
    # CATEGORY drawn in a semantic INTERACTION colour. Her model ("the four tones are ranks, not
    # names") does not fit this map, which requires every seeded category to hold a fixed tone;
    # picking one here would be answering that question by hand, so the choice stays hers.
    "cat_savings": ("accent", "solid"),
    "cat_salary": ("income", "hatch"),
    "cat_uncategorized": ("subtle", "solid"),
    # THE AMERICAN ROWS (#2132), her rule of 5 October 2026: the head's tone, else down `--c2` →
    # `--c3` → `--c4` → `--c1` to the first pair free IN THE FAMILY, even past three in the app.
    # Each pair's rank stands behind it; the table is in docs/rules/design-system.md.
    "cat_transfers": ("transfer", "hatch"),  # 1st; one family with Internal transfer
    "cat_card_payment": ("transfer", "stipple"),  # 1st
    "cat_card_fees": (2, "hatch"),  # 3rd
    "cat_car_payment": (3, "stipple"),  # 3rd
    "cat_student_loan": (0, "solid"),  # 4th: nothing in Fixed costs was free under three
    "cat_sales_tax": (0, "hatch"),  # 4th: as Student loan
    "cat_property_tax": (3, "solid"),  # 3rd
    "cat_tips": (3, "hatch"),  # 3rd
    "cat_retirement": ("accent", "hatch"),  # 1st; the accent is no ladder tone
    "cat_hsa": ("accent", "stipple"),  # 1st
}

Texture = Literal["solid", "hatch", "stipple"]
TEXTURES: Final[tuple[Texture, ...]] = ("solid", "hatch", "stipple")


def _stable_index(seed: str, size: int) -> int:
    """The frontend's ``_stablePaletteIndex``, byte-for-byte.

    JS: ``hash = (hash * 31 + seed.charCodeAt(i)) >>> 0`` — an unsigned 32-bit
    rolling hash, truncated after EVERY character rather than once at the end.

    Two details make Python agree with JS rather than merely look similar:

    * ``& 0xFFFFFFFF`` reproduces ``>>> 0``. Without it a Python int grows
      unbounded and the two diverge on longer ids.
    * ``charCodeAt`` returns UTF-16 **code units**, not code points, so a
      non-BMP character is two iterations in JS and one under ``ord()``.
      Category ids are ASCII slugs today, but a user-created id need not be.
    """
    h = 0
    for unit in memoryview(seed.encode("utf-16-le", "surrogatepass")).cast("H"):
        h = (h * 31 + unit) & 0xFFFFFFFF
    return h % size


def color_for(category_id: str) -> str:
    """The canonical tone for a category id. Deterministic and stable forever."""
    cid = (category_id or "").strip()
    if not cid:
        return NEUTRAL
    entry = ASSIGNMENT.get(cid)
    if entry is not None:
        slot = entry[0]
        return CAT_TONES[slot] if isinstance(slot, int) else SEMANTIC[slot]
    # Unmapped (user-created): hash across the four tones, same seed as the frontend.
    return CAT_TONES[_stable_index(f"tone:{cid}", len(CAT_TONES))]


def texture_for(category_id: str) -> Texture:
    """The texture channel — the second half of the 4 tones x 3 textures matrix.

    Not stored in the database; the frontend computes it from the same id. Exposed
    here so the recolour preview can show the full identity a category will carry.
    """
    cid = (category_id or "").strip()
    if not cid:
        return "solid"
    entry = ASSIGNMENT.get(cid)
    if entry is not None:
        return cast(Texture, entry[1])
    return TEXTURES[_stable_index(f"tex:{cid}", len(TEXTURES))]
