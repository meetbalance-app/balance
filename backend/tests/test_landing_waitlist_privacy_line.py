"""The line under the landing's waitlist form says what the waitlist keeps and for what (#2145, item 5).

The form opens the reader's own mail program (`landing/src/components/WaitlistForm.tsx`), so the list
is the mail that arrives: the line names the address, the one note it is for, and that a reader
comes off the list by asking. The privacy page (`landing/src/legal.ts`) says the same.

Read from `landing/src/copy.ts` by its literal text, one locale block at a time.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

COPY = (Path(__file__).resolve().parents[2] / "landing" / "src" / "copy.ts").read_text(encoding="utf-8")

#: Per locale: the address, the one note, and leaving the list, each as words the line must hold.
KEPT = {
    "en": ("email address", "one note", "off the list"),
    "nl": ("e-mailadres", "ene bericht", "van de lijst"),
    "de": ("e-mail-adresse", "eine nachricht", "von der liste"),
}


def _privacy_line(locale: str) -> str:
    start = COPY.index(f"const {locale}: Copy = {{")
    block = COPY[start : COPY.index("\n};", start)]
    waitlist = block[block.index("\n  waitlist: {") :]
    waitlist = waitlist[: waitlist.index("\n  },")]
    found = re.search(r"\n    privacy: '((?:[^'\\]|\\.)*)',", waitlist)
    assert found, f"no privacy line in the {locale} waitlist copy"
    return found.group(1)


@pytest.mark.parametrize("locale", sorted(KEPT))
def test_the_waitlist_privacy_line_names_what_a_row_keeps(locale: str) -> None:
    line = _privacy_line(locale).lower()
    missing = [word for word in KEPT[locale] if word not in line]
    assert not missing, f"the {locale} line under the form leaves out {missing}: {line!r}"
