"""The help names a setting the way the screen draws it (#2075).

The glossary said the sync interval runs from one hour to a week, where the stepper stops at a day;
the notifications page said the shared low-balance threshold had no control on any screen, a month
after Settings gave it one, and quoted a push line the screen no longer shows; the glossary named a
drawer line by a label the drawer does not print. Each claim is read here against the code or the
English messages that draw it, so the next rename fails a test instead of the reader.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HELP = REPO / "docs" / "help"
EN = json.loads((REPO / "frontend/src/lib/i18n/messages/en.json").read_text(encoding="utf-8"))


def _section(page: str, heading: str) -> str:
    """The text under `heading` on a help page, up to the next heading of any level."""
    text = (HELP / page).read_text(encoding="utf-8")
    start = text.index(heading) + len(heading)
    following = re.search(r"^#{2,3} ", text[start:], re.MULTILINE)
    return text[start : start + following.start()] if following else text[start:]


def test_the_glossary_names_the_steps_the_sync_stepper_offers() -> None:
    stepper = (REPO / "frontend/src/components/settings/sections/sync-settings.tsx").read_text(
        encoding="utf-8"
    )
    steps = re.search(r"INTERVAL_STEPS = \[([^\]]+)\]", stepper)
    assert steps, "INTERVAL_STEPS not found in sync-settings.tsx"
    config = (REPO / "backend/app/core/config.py").read_text(encoding="utf-8")
    ceiling = re.search(r"if not \(1 <= v <= (\d+)\):\s+raise ValueError\(\"SYNC_INTERVAL_HOURS", config)
    assert ceiling, "the sync interval's ceiling not found in config.py"

    entry = _section("glossary.md", "### Sync interval (hours) {#g-sync-interval-hours}")
    named = set(re.findall(r"\b\d+\b", entry.split("-->", 1)[1]))
    for step in (s.strip() for s in steps.group(1).split(",")):
        assert step in named, f"the glossary's sync interval does not name the stepper's {step}"
    assert ceiling.group(1) in named, "the glossary does not name the interval's ceiling"


def test_the_low_balance_section_names_the_setting_that_holds_the_shared_threshold() -> None:
    matrix = EN["settings"]["notifMatrix"]
    section = _section("notifications.md", "### Low balance")
    assert f"**{matrix['lowBalanceFallback']}**" in section
    assert f"**{matrix['lowBalanceAuto']}**" in section
    assert f"Settings → {matrix['title']}" in section
    assert "no control on any screen" not in section


def test_if_nothing_arrives_quotes_the_line_the_push_bar_shows() -> None:
    section = _section("notifications.md", "## If nothing arrives")
    assert EN["settings"]["notifMatrix"]["pushDeviceActive"] in section
    assert f"**{EN['push']['disable']}**" in section


def test_the_glossary_names_the_drawer_line_by_its_label() -> None:
    glossary = (HELP / "glossary.md").read_text(encoding="utf-8")
    assert f"### {EN['moneyFlow']['drawerToppedUp']} {{#g-topped-up-from-savings}}" in glossary
