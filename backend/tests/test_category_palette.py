"""The backend palette map must agree with the frontend, byte-for-byte.

``app/services/category_palette.py`` reproduces ``getCategoryColor`` from
``frontend/src/lib/colors.ts``. If either side is edited alone the database and the
UI disagree about what colour a category is — the drift class ADR-0017 exists to
close, and the one that put Tailwind defaults into charts in the first place. This
test parses the TypeScript and compares.
"""

from __future__ import annotations

import re
from functools import reduce
from pathlib import Path

import pytest

from app.data.shipped_categories import REGIONAL_CATEGORIES, SHIPPED_CATEGORIES
from app.services.category_palette import (
    ASSIGNMENT,
    CAT_TONES,
    NEUTRAL,
    SEMANTIC,
    TEXTURES,
    _stable_index,
    color_for,
    texture_for,
)

# Which categories a chart can show TOGETHER. Mirrors the seeded hierarchy.
#: Kinderen joined them on 22 September 2026 (#1301) and its tone was settled by the designer's
#: rule of the same day, so the donut now shows NINE together and the invariant covers all nine.
TOP_LEVEL_SPEND = [
    "cat_wonen", "cat_fixed_costs", "cat_groceries", "cat_transport",
    "cat_dining", "cat_shopping", "cat_health", "cat_entertainment", "cat_children",
]
#: The trees an installation can hold: the one the migrations build, read from the shipped list so
#: a category that joins it (#1301: six on 22 September 2026) is covered the day it lands, and the
#: same tree with a country's own rows beside it (#1798: the ten American ones).
TREES = {
    "shipped": SHIPPED_CATEGORIES,
    **{region: SHIPPED_CATEGORIES + rows for region, rows in REGIONAL_CATEGORIES.items()},
}
CHILDREN: dict[str, dict[str, list[str]]] = {tree: {} for tree in TREES}
for _tree, _rows in TREES.items():
    for _cid, _name, _parent, _icon, _system in _rows:
        if _parent:
            CHILDREN[_tree].setdefault(_parent, []).append(_cid)

#: A head the designer counts into another head's family (her A3 of 5 October 2026): Transfers
#: stands beside Internal transfer in the pie on the same `--c-transfer`, so the two must differ.
JOINS_FAMILY = {"cat_transfers": "cat_internal"}

#: The two that took the first combination free IN THEIR FAMILY although the app already carried
#: three there (her answer on the table of ten, 5 October 2026): the family wins over the ceiling.
FAMILY_FIRST = frozenset({"cat_student_loan", "cat_sales_tax"})

#: The ladder a category walks when its head's tone is full in the family (her A3): `--c2` → `--c3`
#: → `--c4` → `--c1`, the head's own tone first.
LADDER = (1, 2, 3, 0)

#: The ten American rows as she confirmed them on 5 October 2026 (#2132), fixed so that a category
#: added later never moves one of them.
AMERICAN: dict[str, tuple[int | str, str]] = {
    "cat_transfers": ("transfer", "hatch"),
    "cat_card_payment": ("transfer", "stipple"),
    "cat_card_fees": (2, "hatch"),
    "cat_car_payment": (3, "stipple"),
    "cat_student_loan": (0, "solid"),
    "cat_sales_tax": (0, "hatch"),
    "cat_property_tax": (3, "solid"),
    "cat_tips": (3, "hatch"),
    "cat_retirement": ("accent", "hatch"),
    "cat_hsa": ("accent", "stipple"),
}


def _families(tree: str) -> dict[str, list[str]]:
    """Each family by its head: the head, its children, and a head that joins it with its own."""
    families: dict[str, list[str]] = {}
    for cid, _name, parent, _icon, _system in TREES[tree]:
        head = parent or cid
        families.setdefault(JOINS_FAMILY.get(head, head), []).append(cid)
    return families

COLORS_TS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "colors.ts"


@pytest.fixture(scope="module")
def ts() -> str:
    return COLORS_TS.read_text(encoding="utf-8")


def test_papier_tones_match(ts: str) -> None:
    block = re.search(r"categorical: \[(.*?)\]", ts, re.S)
    assert block, "could not find the first `categorical` array (LIGHT)"
    hexes = [h.lower() for h in re.findall(r"#[0-9a-fA-F]{6}", block.group(1))]
    assert tuple(hexes) == CAT_TONES, "Papier tones differ between colors.ts and category_palette.py"


def test_neutral_matches(ts: str) -> None:
    m = re.search(r'categoricalNeutral: "(#[0-9a-fA-F]{6})"', ts)
    assert m and m.group(1).lower() == NEUTRAL


def test_semantic_hexes_match(ts: str) -> None:
    light = re.search(r"const LIGHT: RawPalette = \{(.*?)\n\};", ts, re.S)
    assert light, "LIGHT palette block not found"
    for key, expected in SEMANTIC.items():
        m = re.search(rf'\n  {key}: "(#[0-9a-fA-F]{{6}})"', light.group(1))
        assert m, f"semantic key {key} not found in LIGHT"
        assert m.group(1).lower() == expected, f"{key} differs: {m.group(1)} vs {expected}"


def test_assignment_map_matches(ts: str) -> None:
    block = re.search(r"const CATEGORY_INDEX_BY_ID[^=]*= \{(.*?)\n\};", ts, re.S)
    assert block, "CATEGORY_INDEX_BY_ID not found"
    found: dict[str, tuple[int | str, str]] = {}
    for m in re.finditer(
        r'(cat_[a-z_]+): \{ kind: "(cat|sem)", (?:i: (\d+)|key: "([A-Za-z]+)"), tex: "(\w+)" \}',
        block.group(1),
    ):
        cid, kind, idx, key, tex = m.groups()
        found[cid] = ((int(idx) if kind == "cat" else str(key)), tex)
    assert found == ASSIGNMENT, (
        "assignment map differs.\n"
        f"only in TS: {sorted(set(found) - set(ASSIGNMENT))}\n"
        f"only in PY: {sorted(set(ASSIGNMENT) - set(found))}\n"
        f"different:  {sorted(k for k in set(found) & set(ASSIGNMENT) if found[k] != ASSIGNMENT[k])}"
    )


def test_top_level_spend_categories_are_pairwise_distinct() -> None:
    """The dashboard donut shows these eight together — none may collide."""
    ident = [(color_for(c), texture_for(c)) for c in TOP_LEVEL_SPEND]
    dupes = [c for c in TOP_LEVEL_SPEND if ident.count((color_for(c), texture_for(c))) > 1]
    assert len(set(ident)) == len(ident), f"top-level spend categories collide: {sorted(dupes)}"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_siblings_are_distinct_from_each_other_and_their_parent(tree: str) -> None:
    """A drill-down donut shows one parent's children together.

    This is the regression that made eight fixed-cost categories render as the same
    solid tone: they all inherited the parent's slot. No exception is allowed inside a
    family (her answer of 5 October 2026): two neighbours alike read as one area.
    """
    for head, members in _families(tree).items():
        seen: dict[tuple[str, str], str] = {}
        for cid in members:
            ident = (color_for(cid), texture_for(cid))
            prev = seen.get(ident)
            assert prev is None, f"{tree} {head}: {cid} and {prev} share {ident}"
            seen[ident] = cid


def test_all_twelve_combinations_are_used() -> None:
    """Four tones x three textures. Leaving a third unused was the original bug."""
    used = {
        (color_for(c), texture_for(c))
        for c, (slot, _) in ASSIGNMENT.items()
        if isinstance(slot, int)
    }
    assert len(used) == 12, f"only {len(used)}/12 combinations in use"


def test_no_combination_is_overcrowded() -> None:
    """The bound that matters is the CEILING, not perfect evenness.

    A combination carrying one category is ideal — it is unique. The failure mode is
    crowding: eight categories on one combination is what made Vaste Lasten unreadable.
    The family wins over the ceiling, by name: `FAMILY_FIRST` found nothing free under three.
    """
    from collections import Counter

    counts = Counter(
        (color_for(c), texture_for(c))
        for c, (slot, _) in ASSIGNMENT.items()
        if isinstance(slot, int) and c not in FAMILY_FIRST
    )
    hi = max(counts.values())
    worst = [k for k, v in counts.items() if v == hi]
    assert hi <= 3, f"{hi} categories share {worst} — crowded"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_each_family_rotates_through_textures(tree: str) -> None:
    """A drill-down must not be one texture repeated.

    Vrije tijd's four children were all stipple: distinct by tone, but uniform as a
    group when that family is opened on its own.
    """
    for parent, kids in CHILDREN[tree].items():
        if len(kids) < 3:
            continue  # too few children to demand all three
        textures = {texture_for(k) for k in kids}
        assert len(textures) >= 3, f"{tree} {parent}: children use only {sorted(textures)}"


@pytest.mark.parametrize("tree", sorted(TREES))
def test_every_category_has_a_stored_tone(tree: str) -> None:
    """Every row of every tree draws from the table (#2132), never from the hash: the hash knows no
    family, so it can give two neighbours one tone and texture. Read from the tree itself, not from
    the migrations, whose SQL does not spell every shipped id in quotes."""
    missing = sorted(cid for cid, *_rest in TREES[tree] if cid not in ASSIGNMENT)
    assert not missing, f"{tree} categories with no stored tone: {missing}"


def test_the_american_rows_carry_the_values_she_confirmed() -> None:
    assert set(AMERICAN) == {cid for cid, *_rest in REGIONAL_CATEGORIES["us"]}
    assert {cid: ASSIGNMENT.get(cid) for cid in AMERICAN} == AMERICAN


def test_a_family_first_category_takes_the_first_combination_free_in_its_family() -> None:
    """Her rule for a family with nothing free under three: walk the head's tone, then the ladder,
    and take the first combination none of the family held when the category was added."""
    rows = TREES["us"]
    for cid in sorted(FAMILY_FIRST):
        place = next(i for i, row in enumerate(rows) if row[0] == cid)
        head = rows[place][2]
        assert head is not None
        held = {(color_for(r[0]), texture_for(r[0])) for r in rows[:place] if (r[2] or r[0]) == head}
        tone = ASSIGNMENT[head][0]
        assert isinstance(tone, int)
        walk = [(CAT_TONES[t], tex) for t in (tone, *(t for t in LADDER if t != tone)) for tex in TEXTURES]
        assert (color_for(cid), texture_for(cid)) == next(c for c in walk if c not in held), cid


def test_hash_is_unsigned_32_bit_like_js() -> None:
    """JS `>>> 0` masks to 32 bits; an unmasked Python int diverges on longer ids."""
    for seed in ("tone:cat_zzz", "tone:" + "x" * 64, "tex:cat_a_very_long_custom_name"):
        expected = reduce(lambda h, c: (h * 31 + ord(c)) & 0xFFFFFFFF, seed, 0) % 4
        assert _stable_index(seed, 4) == expected


def test_hash_uses_utf16_code_units_not_code_points() -> None:
    """`charCodeAt` is UTF-16. A non-BMP id is two units in JS, one under ord()."""
    seed = "tone:cat_" + "\U0001F600"  # one code point, two UTF-16 units
    code_point_hash = reduce(lambda h, c: (h * 31 + ord(c)) & 0xFFFFFFFF, seed, 0) % 4
    units = memoryview(seed.encode("utf-16-le", "surrogatepass")).cast("H")
    code_unit_hash = reduce(lambda h, u: (h * 31 + u) & 0xFFFFFFFF, units, 0) % 4
    assert _stable_index(seed, 4) == code_unit_hash
    if code_unit_hash != code_point_hash:
        assert _stable_index(seed, 4) != code_point_hash


def test_every_seeded_category_has_an_explicit_tone() -> None:
    """A seeded category falling through to the hash is a gap, not a feature."""
    versions = (Path(__file__).resolve().parents[1] / "alembic" / "versions").glob("*.py")
    seeded: set[str] = set()
    for f in versions:
        seeded |= set(re.findall(r"'(cat_[a-z_]+)'", f.read_text(encoding="utf-8")))
    # A category the migrations DELETE is not seeded any more, however often its id appears in the
    # SQL that removes it and in the downgrade that restores it (#1301 merges Particulier away).
    # The shipped list is what a fresh install ends up with, so that is the set to ask about.
    shipped = {cid for cid, *_rest in SHIPPED_CATEGORIES}
    missing = sorted((seeded & shipped) - set(ASSIGNMENT))
    assert not missing, f"seeded categories with no explicit tone assignment: {missing}"


def test_color_for_is_total_and_stable() -> None:
    for cid in ASSIGNMENT:
        colour = color_for(cid)
        assert re.fullmatch(r"#[0-9a-f]{6}", colour), f"{cid} -> {colour}"
        assert colour == color_for(cid)
    assert color_for("") == NEUTRAL
    assert color_for("cat_made_up_by_a_user") in CAT_TONES


def test_texture_for_is_total() -> None:
    for cid, (_, tex) in ASSIGNMENT.items():
        assert texture_for(cid) == tex
    assert texture_for("cat_made_up_by_a_user") in {"solid", "hatch", "stipple"}
    assert texture_for("") == "solid"
