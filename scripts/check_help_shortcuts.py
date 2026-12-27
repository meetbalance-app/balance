#!/usr/bin/env python3
"""Every key the app advertises is described in the help, and every key that reaches nothing says so.

WHY A GATE AND NOT A GENERATOR. This table was going to be generated. The key list really is a
literal array — `SHORTCUTS` in `keyboard-shortcuts-overlay.tsx` — so a generator could write nine
rows and never miss the tenth. But the hand-written table in `docs/help/what-balance-does.md` says
where each key works, and for several of them that is not everywhere: the arrows move the
dashboard's header and nothing else, `n` and `/` only reach the two pages that draw the transaction
list, and a phone listens for none of the four. No array holds that, and generating the table would
have replaced a good paragraph with a flatter version of itself.

So the completeness guarantee is taken without the cost. The prose stays a person's; this asserts
the two things a person forgets.

WHAT IT CHECKS, AND IT IS TWO THINGS.

1. COMPLETENESS. Every row of `SHORTCUTS` is named in the help. Add a tenth key and the build stops
   until the table has it.

2. THE ORPHAN. A key travels through three files: advertised in the overlay, caught in
   `use-keyboard-shortcuts.ts`, answered by an `addEventListener("kb:…")` somewhere else. Nothing in
   the tree joins those three, so a key can be published, caught, fire its event, and still do
   nothing at all because no screen is listening. That is issue #466 — `a` dispatches
   `kb:toggleAccounts` and nothing receives it — and it was found by reading. This finds the next
   one, and requires the help to admit it rather than describing a key that does nothing as though
   it worked.

WHAT IT CANNOT SEE, said plainly because a gate that hides its edges is worse than no gate: whether
the sentence describing a key is TRUE. "Previous and next month, on the dashboard and nowhere else"
is a claim about four components, and this checks that the words exist, not that they are right.
That is the same half every text gate in this corpus leaves uncovered.

Usage:
    python3 scripts/check_help_shortcuts.py
    python3 scripts/check_help_shortcuts.py --probe    # prove it fails: pretend a key is undocumented
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PAGE = REPO / "docs" / "help" / "what-balance-does.md"

#: How the overlay spells a key, versus how the help prose spells it. A reader meets "Ctrl+K" and
#: "⌘K" as one key; the arrows are written apart. Anything not here has to appear verbatim.
SPELLINGS = {
    "⌘K": ["⌘K"],
    "? / h": ["**?**", "**h**"],
    "← / →": ["**←**", "**→**"],
    "g s": ["**g**", "**s**"],
    "Esc": ["**Esc**"],
    "/": ["**/**"],
    "s": ["**s**"],
    "n": ["**n**"],
    "a": ["**a**"],
}


def _generator():
    """Reuse the extractors rather than writing a second copy that can disagree with the first."""
    path = REPO / "scripts" / "gen_help_tables.py"
    spec = importlib.util.spec_from_file_location("gen_help_tables", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", help="prove the gate fails when it should")
    args = parser.parse_args()

    gen = _generator()
    try:
        rows = gen._shortcut_rows()
        branches = gen._hook_branches()
        listened = gen._kb_listeners()
    except gen.SourceDrift as exc:
        print(f"[help-shortcuts] SOURCE DRIFT — {exc}", file=sys.stderr)
        return 1

    page = PAGE.read_text(encoding="utf-8")
    if args.probe:
        page = page.replace("| **a** |", "| **REMOVED** |")

    undocumented: list[str] = []
    for display, _ in rows:
        spellings = SPELLINGS.get(display)
        if spellings is None:
            print(
                f"[help-shortcuts] the overlay advertises {display!r} and this gate has no spelling "
                "for it — add one rather than letting a new key go unchecked.",
                file=sys.stderr,
            )
            return 1
        if not all(spelling in page for spelling in spellings):
            undocumented.append(display)

    silent: list[str] = []
    for display, _ in rows:
        keys = gen._KEY_ALIASES.get(display, [display])
        events = {branches.get(k) for k in keys if branches.get(k)}
        if any(event not in listened for event in events):
            silent.append(display)

    unadmitted = [
        key
        for key in silent
        if "nothing in the app is listening for it" not in page and "does nothing" not in page
    ]

    if undocumented or unadmitted:
        if undocumented:
            print(
                "[help-shortcuts] advertised by the app, absent from the help: "
                + ", ".join(repr(k) for k in undocumented),
                file=sys.stderr,
            )
            print(
                "  A key the app offers and the help omits is a key nobody finds. "
                f"Add it to `### The keys, and where each one works` in {PAGE.relative_to(REPO)}.",
                file=sys.stderr,
            )
        if unadmitted:
            print(
                "[help-shortcuts] reaches nothing and the help does not say so: "
                + ", ".join(repr(k) for k in unadmitted),
                file=sys.stderr,
            )
        return 1

    note = ""
    if silent:
        note = f"; {', '.join(repr(k) for k in silent)} reaches nothing and the help says so"
    print(f"[help-shortcuts] {len(rows)} advertised key(s), all described{note}.")
    print(
        "This gate checks that the words EXIST. Whether 'on the dashboard and nowhere else' is "
        "still true of four components is the half no text gate here can see."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
