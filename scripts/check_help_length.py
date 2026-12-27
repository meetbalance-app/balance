"""A help page stays under the word ceiling, and a page already past it may not grow (#1590).

WHY. The owner's rule of 24 September 2026 has two halves. A page above 1,500 words carries at
least one drawing, and `check_help_standard.py` holds that half. A page may run to about 2,000
words when its subject needs them, with headings that lead the reader through it and short
paragraphs; that half had no gate, and on 26 September 2026 eighteen of the twenty-eight English
pages were past it, the glossary at more than five times the ceiling. A reader comes to a page for
one answer, and on a long page it sits somewhere in the middle.

WHAT IT MEASURES, per English page in `docs/help/`:
  * a page not in `OVER_CEILING` has at most `CEILING_WORDS` words;
  * a page in `OVER_CEILING` has no more words than its cap, and is still past the ceiling: a page
    trimmed under it leaves the list;
  * every page in `OVER_CEILING` exists.
Words are counted as `check_help_standard.py` counts them for its figure floor, split on white
space with the metadata comment included, so the two numbers a writer meets are one number.

THE LIST ONLY SHRINKS. It was seeded on 26 September 2026 with every page past the ceiling, each
capped at its length that day plus a hundred words, rounded up to ten: room for a correction a
paragraph long, not for a new section. Lower a cap when a page is trimmed, drop the page once it is
under the ceiling, and never add a page or raise a cap to make a run pass. A page past its cap is
trimmed in the same change, where the text gets better for it, and never to dodge a drawing: that
is the other half of the same rule. `backend/tests/test_check_help_length.py` holds the seed and
fails on a page or a cap the seed did not have.

WHAT IT DOES NOT MEASURE, said out loud: whether a page is well organised, whether its paragraphs
are short, or whether a short page says enough. The translated pages under `docs/help/<locale>/`
follow their English page and are not counted.

Usage:
    python3 scripts/check_help_length.py           # the gate: exit 0, or 1 naming each page
    python3 scripts/check_help_length.py --list    # every page's length against its limit
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HELP_DIR = REPO / "docs" / "help"

#: The owner's ceiling of 24 September 2026: about 2,000 words, when the subject needs them.
CEILING_WORDS = 2000

#: The pages past the ceiling on 26 September 2026, each capped at its length that day plus a
#: hundred words, rounded up to ten. THE LIST ONLY SHRINKS: never add a page or raise a cap.
OVER_CEILING: dict[str, int] = {
    "balances.md": 4930,
    "banks-and-consent.md": 3040,
    "brokers-and-investments.md": 3450,
    "budgets-and-envelopes.md": 8360,
    "categories-and-rules.md": 2920,
    "copilot.md": 4350,
    "errors.md": 4360,
    "glossary.md": 11000,
    "how-balance-learns.md": 3540,
    "importing.md": 3150,
    "money-in-and-out.md": 5270,
    "notifications.md": 3360,
    "safe-to-spend.md": 2810,
    "security.md": 4770,
    "the-transaction-list.md": 5780,
    "what-balance-does.md": 4530,
    "what-you-are-worth.md": 2890,
}

NOT_MEASURED = (
    "[help-length] NOT measured: whether a page is well organised or its paragraphs short, and the "
    "translated pages, which follow their English page."
)


def words(text: str) -> int:
    """The count `check_help_standard.py` uses for its figure floor: split on white space."""
    return len(text.split())


def findings(pages: dict[str, str]) -> list[str]:
    """One line per page past the ceiling or its cap, and per entry the list should drop."""
    out: list[str] = []
    for name in sorted(pages):
        count = words(pages[name])
        cap = OVER_CEILING.get(name)
        if cap is None:
            if count > CEILING_WORDS:
                out.append(
                    f"docs/help/{name}: {count} words, past the ceiling of {CEILING_WORDS}. "
                    "Trim it or split it in two; the list of longer pages only shrinks."
                )
        elif count > cap:
            out.append(
                f"docs/help/{name}: {count} words against its cap of {cap}. A page past the "
                "ceiling may not grow: trim as much as you add."
            )
        elif count <= CEILING_WORDS:
            out.append(
                f"docs/help/{name}: {count} words, under the ceiling now. Remove its entry from "
                "OVER_CEILING; the list only shrinks."
            )
    for name in sorted(set(OVER_CEILING) - set(pages)):
        out.append(f"docs/help/{name}: in OVER_CEILING, but there is no such page. Remove the entry.")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="print every page's length against its limit")
    args = parser.parse_args(argv)

    pages = {path.name: path.read_text(encoding="utf-8") for path in sorted(HELP_DIR.glob("*.md"))}
    if not pages:
        print(f"[help-length] no pages under {HELP_DIR}")
        return 1
    if args.list:
        for name in sorted(pages, key=lambda n: (-words(pages[n]), n)):
            limit = OVER_CEILING.get(name, CEILING_WORDS)
            print(f"[help-length] {words(pages[name]):6} of {limit:6}  {name}")

    found = findings(pages)
    if found:
        print(f"[help-length] {len(found)} finding(s):")
        for line in found:
            print(f"  - {line}")
        print(NOT_MEASURED)
        return 1
    listed = sum(1 for name in pages if name in OVER_CEILING)
    print(
        f"[help-length] OK — {len(pages) - listed} page(s) under {CEILING_WORDS} words; "
        f"{listed} longer page(s) within their cap, on a list that only shrinks."
    )
    print(NOT_MEASURED)
    return 0


if __name__ == "__main__":
    sys.exit(main())
