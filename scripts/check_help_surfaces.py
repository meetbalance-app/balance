#!/usr/bin/env python3
"""Every card and every settings section has a place in the help, and the help describes no others.

WHAT THIS IS FOR. A screen can be added, renamed or removed without anybody opening `docs/help/`,
and nothing notices — the help simply stops covering the app, one commit at a time. This asserts
the two directions of that in the only way a gate can: **existence**.

    every CardId          has a `{#card-<id>}` section somewhere in the corpus
    every `card-…` anchor names a card that still exists
    every settings tile   has a `{#setting-<key>}` section
    every `setting-…`     names a section en.json still has

WHAT IT DOES NOT CHECK, and the distinction is the same one `check_help_ids.py` draws: whether the
section is any GOOD. It cannot see a card that changed what it counts, a setting whose default
moved, or a section that describes the old behaviour in fluent prose. It says a place exists for
each thing. `check_help_citations.py` checks that quoted text still exists; neither of them, nor
any gate, checks that the help is right.

WHY AN ALLOWLIST INSTEAD OF A GREEN RUN. When this was written not one surface carried an anchor,
because the convention arrives with the gate — so the allowlist was every surface there is. That is
the measurement it was seeded from, not a regression, and the rule from `check_help_ids.py` carries
over unchanged: **the list only ever shrinks.** Never add an entry to make a run pass. An entry
removed is a section written, and the run says how many are left.

A trivially-full allowlist is still a working gate: a SIXTEENTH card lands in neither list and
fails. That is the failure it exists for. `--probe` runs the case on demand.

THE ANCHOR CONVENTION, which `gen-help.mjs` already supports and now validates:

    ## Net worth {#card-net-worth}
    ## Sync & matching {#setting-sync}

A heading id derived from its own words moves when the words are reworded. An explicit id is a
promise that other things can point at — which is the whole reason the errors page uses them.

Usage:
    python3 scripts/check_help_surfaces.py           # verify
    python3 scripts/check_help_surfaces.py --list    # every surface and where it is documented
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FRONTEND = REPO / "frontend" / "src"
CARD_IDS = FRONTEND / "hooks" / "use-dashboard-config.ts"
EN_JSON = FRONTEND / "lib" / "i18n" / "messages" / "en.json"
CONTENT = FRONTEND / "lib" / "help" / "content.json"

#: Surfaces a reader can meet that no typed anchor points at. THE LIST ONLY EVER SHRINKS, and it
#: has reached the floor: **it is empty.** Every card and every settings section carries a section
#: somewhere in the corpus, so the next surface added to the app fails this gate on its first run
#: rather than joining a backlog.
#:
#: Keep the shape rather than deleting it. An entry here is a promise with an expiry, and a future
#: surface may legitimately land before its page is written — but it costs a line naming the gap,
#: which is the whole point. NEVER add one to make a run pass.
#:
#: TWO THINGS WORTH KEEPING FROM HOW IT EMPTIED. The list was first split into "described in prose,
#: needs an anchor" and "not described anywhere", seeded from the table `check_help_citations.py
#: --list` prints. That table proves a page QUOTES a surface, which is not the same as describing
#: it: `errors.md` named **Settings → Activity log** twice and never said what it was, so an anchor
#: there would have landed a reader on an error code. Every entry was re-read against one question
#: before it was allowed to leave — somebody arriving from the app wanting to know what this
#: surface IS, do they get an answer?
ANCHOR_ONLY: dict[str, str] = {}

UNWRITTEN: dict[str, str] = {}

UNDOCUMENTED: dict[str, str] = {**ANCHOR_ONLY, **UNWRITTEN}


def slug(text: str) -> str:
    """`net_worth` and `notifMatrix` both become the hyphenated lowercase form of themselves."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", text)
    return text.replace("_", "-").lower()


def card_ids() -> list[str]:
    """The `CardId` union — the definition of what a card is.

    Parsed as text rather than imported: this runs in a bare pre-commit environment with no node,
    the same reason `gen_env_example.py` parses `config.py` instead of importing it. TypeScript
    binds `useCardLabels` to `Record<CardId, string>`, so this one list cannot drift from the
    labels the app draws.
    """
    source = CARD_IDS.read_text(encoding="utf-8")
    body = source[source.index("export type CardId") : source.index("export const MAX_COLUMNS")]
    return [f"card-{slug(name)}" for name in re.findall(r'\|\s*"([a-z_]+)"', body)]


def settings_sections() -> list[str]:
    """Every tile on the Settings screen that carries a title of its own.

    THIS LIST IS THE DICTIONARY, NOT THE APP, and the difference is measurable: **four of the
    twenty-four `settings.*.title` namespaces are read by no component at all.** They are

        settings.alerts.*         the live strings are the top-level `alerts.*` group
        settings.demo.*           the badge lives at `header.demoBadge`
        settings.reconcile.*      reconciliation is driven from `accountsPanel.*`
        settings.milestones.*     milestones are drawn from `netWorthTrend.milestones`

    All four name a real surface under a name it no longer uses. This function cannot tell that
    apart from a live section, and demands a help section for all four.

    A FIFTH ONE IS GONE, and it is the one that named nothing: `settings.incomeTargets.*` was
    deleted on 29 August 2026 along with sixteen other strings no component reads (#452). The help
    section it forced — "income has no target of its own" — was kept and its `{#setting-…}` anchor
    dropped, because the answer is real even though the screen never was.

    THAT IS THE SAFE DIRECTION and it is left alone deliberately: over-demanding costs a section
    nobody needed, under-demanding costs a screen nobody documented, and only the second is
    invisible. But a gate that does not say so implies its list IS the app, and the next person to
    read it would take `settings.incomeTargets` for a screen. It is not. (Writing that section is
    what found it: the honest answer turned out to be "income has no target of its own", which is
    a real question with a real answer, so the over-demand was not wasted. It will not always be.)

    The four renamed ones are the dangerous half, and #452 tracks them: the old key keeps its
    plausible name, so the next reader documents the wrong section without ever seeing the live one.
    """
    messages = json.loads(EN_JSON.read_text(encoding="utf-8"))
    found = [
        f"setting-{slug(key)}"
        for key, value in messages["settings"].items()
        if isinstance(value, dict) and "title" in value
    ]
    # The five sections large enough to have been given a top-level namespace instead of a nested
    # one. `settingsReceipt` has no `title` key and is reached by its own heading, so it is named
    # here rather than skipped — it is a section a reader meets either way.
    found += [
        f"setting-{slug(key.removeprefix('settings'))}"
        for key in messages
        if key.startswith("settings") and key != "settings"
    ]
    return sorted(set(found))


def documented() -> dict[str, str]:
    """Typed `card-` / `setting-` anchors in the generated corpus, and the page holding each.

    `written` IS LOAD-BEARING, not a nicety. A prefix test alone reads two ordinary headings in
    this corpus as deliberate anchors — "Setting it up" slugs to `setting-it-up` and "Setting the
    settlement account" to `setting-the-settlement-account` — and then reports both as sections
    documenting settings that do not exist. The prefix convention collides with the English word
    that starts a great many headings. Only an id somebody typed is a promise.
    """
    content = json.loads(CONTENT.read_text(encoding="utf-8"))
    return {
        heading["id"]: page["id"]
        for page in content["pages"]
        for heading in page["headings"]
        if heading.get("written") and heading["id"].startswith(("card-", "setting-"))
    }


def compare(
    surfaces: list[str], anchors: dict[str, str], excused: dict[str, str]
) -> tuple[list[str], list[str], list[str]]:
    """(undocumented and unexcused, documented but gone from the app, excused but now written)."""
    return (
        [a for a in surfaces if a not in anchors and a not in excused],
        [a for a in anchors if a not in surfaces],
        [a for a in surfaces if a in anchors and a in excused],
    )


def probe() -> int:
    """Prove the gate still fails, on inputs shaped like the two changes it exists to catch."""
    cases = [
        (
            "a sixteenth card lands with no help section",
            ["card-net-worth", "card-receipts"],
            {},
            {"card-net-worth": "excused"},
        ),
        (
            "a card is removed but its section stays behind",
            ["card-net-worth"],
            {"card-goals": "safe-to-spend"},
            {"card-net-worth": "excused"},
        ),
        (
            "a surface gets its section but keeps its excuse",
            ["card-net-worth"],
            {"card-net-worth": "balances"},
            {"card-net-worth": "excused"},
        ),
        (
            "nothing changed",
            ["card-net-worth"],
            {},
            {"card-net-worth": "excused"},
        ),
    ]
    ok = True
    for label, surfaces, anchors, excused in cases:
        missing, orphaned, stale = compare(surfaces, anchors, excused)
        failed = bool(missing or orphaned or stale)
        expected = label != "nothing changed"
        if failed != expected:
            ok = False
        print(f"  {'FAILS' if failed else 'passes':<8} {label}")
    print(f"\n[help-surfaces] probe {'ok' if ok else 'BROKEN'} — the gate can still fail.")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="print every surface and its page")
    parser.add_argument("--probe", action="store_true", help="prove it still rejects a new surface")
    args = parser.parse_args()

    if args.probe:
        return probe()

    surfaces = card_ids() + settings_sections()
    anchors = documented()

    if args.list:
        for anchor in surfaces:
            where = anchors.get(anchor) or ("— " + UNDOCUMENTED.get(anchor, "MISSING"))
            print(f"  {anchor:<28} {where}")
        return 0

    missing, orphaned, stale = compare(surfaces, anchors, UNDOCUMENTED)

    if missing or orphaned:
        print("[help-surfaces] the help and the app disagree about what exists:\n", file=sys.stderr)
        for anchor in missing:
            kind = "card" if anchor.startswith("card-") else "settings section"
            print(f"  - {anchor}: this {kind} has no section in the help", file=sys.stderr)
        for anchor in orphaned:
            print(
                f"  - {anchor}: documented at docs/help/{anchors[anchor]}.md, but the app has no "
                f"such surface any more",
                file=sys.stderr,
            )
        print(
            "\nWrite the section and give its heading an explicit id — `## Title {#" + (
                missing[0] if missing else "card-example"
            ) + "}` — or, if the surface is gone, delete the section.\n"
            "Do NOT add an entry to UNDOCUMENTED to make this pass: that list is the gap measured\n"
            "when this gate was written, and it only ever shrinks.",
            file=sys.stderr,
        )
        return 1

    if stale:
        print("[help-surfaces] documented, but still listed as a gap:\n", file=sys.stderr)
        for anchor in stale:
            print(f"  - {anchor}: remove it from UNDOCUMENTED in {Path(__file__).name}", file=sys.stderr)
        return 1

    cards = sum(1 for a in surfaces if a.startswith("card-"))
    waiting_anchor = sum(1 for a in ANCHOR_ONLY if a not in anchors)
    unwritten = sum(1 for a in UNWRITTEN if a not in anchors)
    print(
        f"[help-surfaces] {len(surfaces)} surface(s) accounted for — {cards} dashboard cards and "
        f"{len(surfaces) - cards} settings sections.\n"
        f"{len(anchors)} have a section. {waiting_anchor} are described in prose and need only an "
        f"anchor; {unwritten} are not described anywhere.\n"
        "Existence only. This gate cannot see whether a section describes what the surface now does."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
