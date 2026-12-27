"""The architecture doc's auto-assign entry names the strategies the menu offers (#1958).

The menu went from five strategies to eight on 10 September 2026 and the help followed; the entry in
`docs/rules/dashboard-and-features.md` kept saying five and still named `averageThreeMonths`, which
no longer exists. This compares the entry's camel-case names with `AUTO_ASSIGN_STRATEGIES`, so a
strategy added or renamed without the doc fails here.
"""
from __future__ import annotations

import re
from pathlib import Path

from app.services.budget_envelopes import AUTO_ASSIGN_STRATEGIES

# The repository root is the first directory above this file that holds `docs/rules`: two up here,
# three in mutmut's sandbox (`backend/mutants/tests/`), where the envelopes' run selects this test
# (#2258).
DOC = (
    next(p for p in Path(__file__).resolve().parents if (p / "docs" / "rules").is_dir())
    / "docs" / "rules" / "dashboard-and-features.md"
)


def _auto_assign_entry() -> str:
    text = DOC.read_text(encoding="utf-8")
    match = re.search(r"^- \*\*Auto-assign and the selection band.*?(?=^- \*\*)", text, re.M | re.S)
    assert match, "the doc has no auto-assign entry to read"
    return match.group(0)


def test_the_entry_names_exactly_the_strategies_the_menu_offers() -> None:
    named = set(re.findall(r"`([a-z]+(?:[A-Z][a-z]*)+)`", _auto_assign_entry()))
    assert named == set(AUTO_ASSIGN_STRATEGIES), (
        f"missing {sorted(set(AUTO_ASSIGN_STRATEGIES) - named)}, "
        f"not a strategy {sorted(named - set(AUTO_ASSIGN_STRATEGIES))}"
    )
