"""The line under the landing's waitlist form says what the waitlist keeps (#2145, item 5).

Since the double opt-in (#2080) a waitlist row holds the address, its language and the moment its
own click confirmed it (`docs/rules/security.md`, "Stored"); the privacy page drafted in
`landing/src/legal.ts` says the same. The line under the form said "Just your email": it names all
three now, in every landing language, and still says what the address is for.

Read from `landing/src/copy.ts` by its literal text, one locale block at a time, as the landing's
other copy tests do (`test_landing_founding_copy.py`).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

COPY = (Path(__file__).resolve().parents[2] / "landing" / "src" / "copy.ts").read_text(encoding="utf-8")

#: Per locale: the address, its language, the confirmation and what it is for, each as a word the
#: line must hold.
KEPT = {
    "en": ("email", "language", "confirm", "launch"),
    "nl": ("e-mail", "taal", "bevestig", "launch"),
    "de": ("e-mail", "sprache", "bestätig", "launch"),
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
