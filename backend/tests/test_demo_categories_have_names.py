"""Every category the demo seeds has a name in the reader's language — "de demo is de etalage" (owner, 14 September 2026).

Nine of the demo's twenty-five `cat_*` ids stood in no `categoryNames` dictionary, so on demo.
and on the review instance those rows printed their English seed name inside a Dutch screen.
`en.json` is the source dictionary and every locale mirrors its keys (`i18n:check`), so one look
at `en.json` is the gate: a demo id added later without a name fails here.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEMO = REPO / "backend" / "app" / "services" / "demo_data.py"
# The American household (#1822) seeds its own budgets and targets on the same ids.
DEMO_US = REPO / "backend" / "app" / "services" / "demo_household_us.py"
EN = REPO / "frontend" / "src" / "lib" / "i18n" / "messages" / "en.json"

_CAT_ID = re.compile(r'"(cat_[a-z0-9_]+)"')


def test_every_demo_category_id_has_a_name_in_the_source_dictionary() -> None:
    seeded = set(_CAT_ID.findall(DEMO.read_text(encoding="utf-8")))
    seeded |= set(_CAT_ID.findall(DEMO_US.read_text(encoding="utf-8")))
    assert seeded, "no cat_* ids found in demo_data.py — this test is looking in the wrong place"
    names = json.loads(EN.read_text(encoding="utf-8"))["categoryNames"]
    unnamed = sorted(seeded - set(names))
    assert unnamed == [], f"demo categories with no categoryNames entry (add en + nl by hand, the rest by i18n:translate): {unnamed}"
