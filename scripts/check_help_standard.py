#!/usr/bin/env python3
"""The help meets the standard this project set for it: explained where it lives, and drawn.

WHAT THE OTHER SEVEN CANNOT SEE. Every existing help gate asks about EXISTENCE, and each says so
in its own output: `check_help_surfaces.py` asks whether a screen has a section, `check_help_ids.py`
whether an error code has one, `check_help_capabilities.py` whether a capability is named
*anywhere* in the corpus, `check_help_citations.py` whether quoted words still exist. All of them
pass on a help that is thin, scattered and undrawn — which is what the help was measured to be on
11 September 2026: 27 articles, 74,000 words, and **ten** drawings between them, seventeen articles
with none, and the 6,456-word article about the most rebuilt screen in the product carrying a
single figure that is about something else.

TWO RULES, and neither is a matter of taste.

  1 · A CAPABILITY IS EXPLAINED WHERE IT LIVES. `check_help_capabilities.py` is satisfied by a
      mention anywhere, and that is a real hole rather than a hypothetical one: *Age of Money*
      shipped, and its only appearance in the help is a line in the glossary. A reader on the
      Budgets screen searching the Budgets article finds nothing. This asserts that each
      enumeration is named in the article that OWNS its screen — the glossary may repeat it, and
      may not be the only place that has it.

  2 · A LONG ARTICLE IS DRAWN. Past a certain length prose stops being the right instrument: the
      reader needs to see the two balances, the two sides of the transfer, the three windows. The
      floor is 1,500 words since the owner's rule of 24 September 2026 — "above 1,500 words at
      least one drawing" — after an article was trimmed to just under the old floor of 2,000 to
      avoid drawing it. A page is not trimmed to stay under this number; it is drawn.

THE EXEMPTION LIST ONLY EVER SHRINKS, the rule `check_help_ids.py` set and this inherits, and it
has now shrunk to its floor. It was SEEDED with ten entries — every article over the word floor and
undrawn on the day the gate was written — each carrying a one-line brief for the drawing it owed.
Nine drawings later, on 11-12 September 2026, the nine briefs are spent and what is left is the two
articles that will never be drawn: a dictionary and a list of error codes, both read by jumping to
one entry.

SO AN ENTRY ADDED FROM HERE MEANS SOMETHING DIFFERENT from an entry that was seeded. There is no
backlog to hide in any more: the next entry would be a NEW claim that a long article is better
without a drawing, and it has to argue that on its own. Never add one to make a run pass.

ONE BRIEF ON THAT LIST WAS FALSE, which is the reason every drawing since has been checked against
the code before a line of it was written. `money-in-and-out.md` was owed "the sign rule: one payment
leaving, the same payment refunded, and why the second is not income" — and a refund IS income here
(`budget_envelopes.py:519`); only the forecast keeps one out. A brief is a guess until something
reads the product.

WHAT IT DOES NOT CHECK, because a gate that hides its reach goes blind:
  - Whether a figure is any GOOD, or even related to the article it sits in. It counts `:::figure`
    lines. `check_help_figures.py` checks the id resolves; `check_help_figure_review.py` pins the
    explanation to the figure's definition version. None of the three can read a drawing.
  - Whether the PROSE is current. No gate here can, and every one of them says so.
  - Articles under the floor. A 900-word page with no drawing is not a finding, and treating it as
    one would fill the list with noise and hide the ones that matter.

Run: python3 scripts/check_help_standard.py
     python3 scripts/check_help_standard.py --probe
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HELP_DIR = REPO / "docs" / "help"

#: Which article owns which enumeration's screen. The key is the enumeration's own name in
#: `check_help_capabilities.ENUMERATIONS`, so adding one there and forgetting it here is a loud
#: KeyError rather than a rule that quietly checks nothing.
OWNING_ARTICLE: dict[str, str] = {
    "target kind": "budgets-and-envelopes.md",
    "auto-assign strategy": "budgets-and-envelopes.md",
}

#: Where prose stops being enough. See rule 2 above for why this number and not a rounder one.
FIGURE_FLOOR_WORDS = 1500

#: Articles over the floor that carry no drawing, each with what a drawing there would show.
#:
#: THE LIST ONLY SHRINKS. Seeded on 11 September 2026 from the corpus as it stood, so an entry is a
#: task with its brief already written — never a way to make a red run green.
FIGURELESS_BY_DESIGN: dict[str, str] = {
    # ── Reference rather than explanation. These two will not be drawn ──
    "glossary.md": "a dictionary, read by jumping to one entry; a drawing belongs in the article "
    "each entry points at, not in the list of them",
    "errors.md": "one block per error code, reached from the error itself; the drawing that would "
    "help belongs to the feature that failed",
}


def _capabilities_module():
    """The gate next door, imported rather than copied — it owns the enumerations and the labels."""
    path = REPO / "scripts" / "check_help_capabilities.py"
    spec = importlib.util.spec_from_file_location("check_help_capabilities", path)
    if spec is None or spec.loader is None:  # pragma: no cover — only if the file is gone
        msg = f"cannot import {path}"
        raise SystemExit(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def words(text: str) -> int:
    return len(text.split())


def figures(text: str) -> int:
    return len(re.findall(r"^:::figure\s", text, re.MULTILINE))


def judge_depth(cap, pages: dict[str, str]) -> list[str]:
    """Rule 1 — every capability is named in the article that owns its screen."""
    out: list[str] = []
    messages = json.loads(cap.MESSAGES.read_text(encoding="utf-8"))
    for what, module, name, dotted in cap.ENUMERATIONS:
        article = OWNING_ARTICLE[what]
        text = pages.get(article)
        if text is None:
            out.append(f"{article}: owns '{what}' but there is no such article")
            continue
        members = cap.tuple_members(cap.REPO / module, name)
        labels = cap.label_group(messages, dotted)
        for line in cap.findings(cap.flatten(text), what, members, labels):
            out.append(f"{article}:{line.strip()} — it may also be in the glossary, but not ONLY")
    return out


def judge_figures(pages: dict[str, str]) -> list[str]:
    """Rule 2 — a long article is drawn, or says in writing what its drawing would show."""
    out: list[str] = []
    for name in sorted(pages):
        text = pages[name]
        if words(text) < FIGURE_FLOOR_WORDS or figures(text) > 0:
            continue
        if name not in FIGURELESS_BY_DESIGN:
            out.append(
                f"{name}: {words(text)} words and no drawing. Add one (a component in "
                f"frontend/src/components/help/figures/, named from a `:::figure` line), or an "
                f"entry saying what a drawing there would show."
            )

    # THE OTHER DIRECTION, twice over. An entry for an article nobody has any more hides the next
    # one behind a stale line; an entry for an article that HAS been drawn means the work was done
    # and the list stopped describing the corpus.
    for name, _ in sorted(FIGURELESS_BY_DESIGN.items()):
        if name not in pages:
            out.append(f"{name}: on the exemption list, but no such article exists any more")
        elif figures(pages[name]) > 0:
            out.append(
                f"{name}: now carries a drawing but is still listed as figureless — remove the "
                f"entry, the list only shrinks"
            )
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--probe", action="store_true", help="prove the gate can fail, over throwaway inputs"
    )
    args = parser.parse_args()

    if args.probe:
        long_undrawn = {"invented.md": "word " * (FIGURE_FLOOR_WORDS + 1)}
        found = judge_figures(long_undrawn)
        if not any(f.startswith("invented.md") for f in found):
            print("[help-standard] PROBE FAILED — a long undrawn article went unreported", file=sys.stderr)
            return 1
        body = ":::figure x\n" + "word " * (FIGURE_FLOOR_WORDS + 1)
        drawn = dict.fromkeys(FIGURELESS_BY_DESIGN, body)
        if not judge_figures(drawn):
            print("[help-standard] PROBE FAILED — a stale exemption went unreported", file=sys.stderr)
            return 1
        print("[help-standard] probe: both directions of the figure rule report.")
        return 0

    pages = {p.name: p.read_text(encoding="utf-8") for p in sorted(HELP_DIR.glob("*.md"))}
    if not pages:
        print(f"[help-standard] no articles under {HELP_DIR}", file=sys.stderr)
        return 1

    found = judge_depth(_capabilities_module(), pages) + judge_figures(pages)
    if found:
        print("[help-standard] the help is below the standard it set for itself:", file=sys.stderr)
        for f in found:
            print(f"  - {f}", file=sys.stderr)
        return 1

    over = [n for n, t in pages.items() if words(t) >= FIGURE_FLOOR_WORDS]
    drawn = [n for n in over if figures(pages[n]) > 0]
    total = sum(figures(t) for t in pages.values())
    print(
        f"[help-standard] {len(pages)} articles, {total} drawings. "
        f"{len(drawn)} of {len(over)} articles over {FIGURE_FLOOR_WORDS} words are drawn; "
        f"{len(FIGURELESS_BY_DESIGN)} are exempt and say what their drawing would show. "
        f"Every capability is named in the article that owns its screen."
    )
    print(
        "  NOT MEASURED: whether a drawing is any good or even related to its article, and whether\n"
        "  the PROSE is current — no gate here can read either, and every one of them says so."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
