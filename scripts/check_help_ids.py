#!/usr/bin/env python3
"""Every error code the backend can show a reader has a place in the help — and vice versa.

WHAT THIS CHECKS, AND IT IS ONLY ONE THING: **existence**. That a code has a section, and that a
section claims a code that is real. It does **not** check that the section is correct, that it
describes the failure the code is actually raised for, or that the advice in it still works. A
green run here means nobody can reach an error whose help page was never written; it means nothing
whatsoever about whether that page is any good. Read it as a floor, not as coverage.

WHY IT EXISTS. The frontend can hand a reader a link straight from an error message
(``ApiError.code`` -> ``/help?p=errors#<anchor>``). A link that lands on a page with no matching
section is worse than no link: it answers a question the reader did not ask and leaves theirs
standing. This makes that impossible to ship by accident, in both directions.

THE CONVENTION, so there is no second list to keep in step: a code ``sync.provider_error`` is
documented by an anchor ``sync-provider-error`` on the ``errors`` help page — every dot and every
underscore becomes a hyphen, which is how every other id in this corpus is spelled. The gate found
this mismatch on its own first run, in both directions at once, which is the shape it exists for.
Anchors are written explicitly in the markdown (``## Title {#sync-provider-error}``) precisely so
that rewording a heading cannot silently move them.

UNDOCUMENTED is a NAMED list that only grows downward. A code may sit in it while its page is
being written, with a reason, and the reason is read by a human at review time. Adding a name is
a deliberate act; the list must never be used to make a run pass.

Usage:
    python3 scripts/check_help_ids.py            # verify
    python3 scripts/check_help_ids.py --list     # print what it found, and exit 0
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BACKEND = REPO / "backend" / "app"
CONTENT = REPO / "frontend" / "src" / "lib" / "help" / "content.json"

#: The help page that documents error codes. One page, anchors per code.
ERRORS_PAGE = "errors"

#: Codes deliberately without a section, each with the reason a reviewer needs.
#: ONLY EVER SHRINKS. Adding an entry is a decision; never add one to make a run pass.
UNDOCUMENTED: dict[str, str] = {}

#: `_sync_error("code", ...)` — the one helper that mints a structured code today. Written to find
#: the code whether it sits on the same line as the call or on the next one.
_CODE_CALL = re.compile(r"_sync_error\(\s*\n?\s*\"([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+)\"")


def backend_codes() -> dict[str, list[str]]:
    """Every structured error code the backend can put in front of a reader, and where."""
    found: dict[str, list[str]] = {}
    for path in sorted(BACKEND.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "_sync_error(" not in text:
            continue
        for match in _CODE_CALL.finditer(text):
            code = match.group(1)
            where = f"{path.relative_to(REPO)}:{text.count(chr(10), 0, match.start()) + 1}"
            found.setdefault(code, []).append(where)
    return found


def help_anchors() -> set[str]:
    """The anchors on the errors page, as generated into the module the app renders."""
    if not CONTENT.exists():
        print(
            f"[help-ids] {CONTENT.relative_to(REPO)} is missing — run `npm run help:gen` in frontend/.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    corpus = json.loads(CONTENT.read_text(encoding="utf-8"))
    page = next((p for p in corpus.get("pages", []) if p.get("id") == ERRORS_PAGE), None)
    if page is None:
        print(f"[help-ids] there is no `{ERRORS_PAGE}` help page.", file=sys.stderr)
        raise SystemExit(1)
    return {heading["id"] for heading in page.get("headings", [])}


def anchor_for(code: str) -> str:
    """`sync.provider_error` -> `sync-provider-error`. Dots AND underscores become hyphens."""
    return code.replace(".", "-").replace("_", "-")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="print what was found and exit 0")
    args = parser.parse_args()

    codes = backend_codes()
    anchors = help_anchors()

    if args.list:
        for code, sites in sorted(codes.items()):
            state = "documented" if anchor_for(code) in anchors else "NOT DOCUMENTED"
            print(f"  {state:<16} {code:<32} {sites[0]}")
        return 0

    problems: list[str] = []

    # Forward: a code a reader can meet must have somewhere to land.
    for code, sites in sorted(codes.items()):
        if anchor_for(code) in anchors:
            continue
        if code in UNDOCUMENTED:
            continue
        problems.append(
            f"  - `{code}` has no section on the `{ERRORS_PAGE}` page.\n"
            f"      raised at {sites[0]}\n"
            f"      add `## <heading> {{#{anchor_for(code)}}}` to docs/help/{ERRORS_PAGE}.md,\n"
            f"      then run `npm run help:gen` in frontend/."
        )

    # Backward: a section that documents a code nobody raises is a page about a ghost, and it is
    # how a page outlives the thing it describes. The same failure as a dead link, pointing out.
    known = {anchor_for(code) for code in codes} | {anchor_for(code) for code in UNDOCUMENTED}
    for anchor in sorted(anchors):
        if not anchor.startswith("sync-"):
            continue  # an ordinary section of prose, not a code anchor
        if anchor not in known:
            problems.append(
                f"  - the `{ERRORS_PAGE}` page has a section `#{anchor}`, but no backend code\n"
                f"      maps to it. Either the code was removed and the section should go, or the\n"
                f"      anchor is misspelled."
            )

    # A stale entry is a lie about our own backlog: it says a page is missing that now exists.
    for code in sorted(UNDOCUMENTED):
        if code not in codes:
            problems.append(f"  - UNDOCUMENTED names `{code}`, which the backend no longer raises.")
        elif anchor_for(code) in anchors:
            problems.append(
                f"  - UNDOCUMENTED names `{code}`, but it IS documented now. Remove the entry."
            )

    if problems:
        print("[help-ids] the help and the error codes disagree:\n", file=sys.stderr)
        print("\n".join(problems), file=sys.stderr)
        print(
            "\nThis gate checks EXISTENCE, not correctness: it cannot tell whether a section\n"
            "describes the failure its code is raised for.",
            file=sys.stderr,
        )
        return 1

    waived = f", {len(UNDOCUMENTED)} deliberately undocumented" if UNDOCUMENTED else ""
    print(
        f"[help-ids] {len(codes)} error code(s) documented on the `{ERRORS_PAGE}` page{waived}. "
        "Existence only — this gate cannot see whether a section is correct."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
