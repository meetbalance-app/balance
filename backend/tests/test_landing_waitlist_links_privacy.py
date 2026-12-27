"""Every waitlist form links to the privacy page, and the waitlist cannot go on without it (#487).

Acceptance 4 of #487: the form that takes an e-mail address links to the statement that says what
happens to it, in the reader's language. The issue's order is the waitlist after the privacy page
(`WAITLIST_ENABLED` goes on only once the page is online), so the build refuses the one switch
without the other, and the form names the page beside its own privacy line. The built pages are
held to it by `scripts/check_legal_pages.mjs` (`test_check_legal_pages.py`); this reads the source,
because the form is built only while the waitlist is on.
"""

from __future__ import annotations

import re
from pathlib import Path

LANDING = Path(__file__).resolve().parents[2] / "landing"


def test_the_form_links_to_the_privacy_page_of_its_own_locale() -> None:
    form = (LANDING / "src" / "components" / "WaitlistForm.tsx").read_text(encoding="utf-8")
    assert re.search(r"href=\{PRIVACY_URLS\[locale\]\}", form), "WaitlistForm.tsx does not link to the privacy page"
    assert "PRIVACY_ENABLED &&" in form, "the form would link to a privacy page that is not built"


def test_the_build_refuses_the_waitlist_without_the_privacy_page() -> None:
    config = (LANDING / "vite.config.ts").read_text(encoding="utf-8")
    assert re.search(r"if \(WAITLIST_ENABLED && !PRIVACY_ENABLED\)\s*\n?\s*throw new Error", config), (
        "vite.config.ts builds a waitlist form with no privacy page to link to"
    )
