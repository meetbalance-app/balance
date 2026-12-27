#!/usr/bin/env python3
"""Where the help EXPLAINS a traced figure, it is pinned to that figure's definition version.

THE ONE BEHAVIOUR CHECK THIS PROJECT HAS. Every other help gate reads text: `check_help_ids.py`
asks whether a section exists, `check_help_surfaces.py` asks whether a screen has one,
`check_help_citations.py` asks whether quoted words are still in the app. All three say so in their
own output, because the failure they cannot see is the common one — **the behaviour changed and the
words did not.** A figure starts counting something different and every quoted string still
resolves.

`backend/app/schemas/traced_figures.py` is the one place that fault is cheap to catch. Each figure
carries a `spec_version` — `safe_to_spend.v1`, `net_worth.v1` — and that suffix is a DEFINITION
version, bumped when what the figure counts changes. A page pinned to `.v1` stops building the day
the registry says `.v2`, which puts the paragraphs describing that figure in front of whoever
changed it, at the moment they changed it.

That is not hypothetical here. Four commits have moved what counts as spendable — a card is a debt
and the spend that pays it is not a second one (`afdd070f`), a card is its own kind and not money
you can spend (`0303b821`), broker cash that is not spendable (`e4444c6b`), a withheld amount stays
withheld (`7eddf0fb`) — and #408 redefined a budget target. Every one of them left the quoted
strings alone.

BOTH DIRECTIONS, and the first one is the point:

    every spec_version in the registry   is pinned by at least one help section
    every `fig:` in the corpus            names a version the registry still has

The first is why this exists. Pinning only where a figure is DEFINED — which is what the glossary
did on its own — protects a one-line definition and leaves the four paragraphs that explain the
same figure unguarded. The explanation is the part a reader acts on.

THE SYNTAX, an HTML comment so no reader meets it, matching how `docs/help/` already carries
metadata and how the glossary anchors its definitions:

    ## Safe to spend {#card-safe-to-spend}
    <!-- fig: safe_to_spend.v1 -->

A section may pin more than one figure — the gauges explain income, expenses and cashflow, which
share `cashflow.v1`, and a page may legitimately explain two.

WHAT IT STILL CANNOT SEE. A figure whose behaviour changes without its `spec_version` being bumped.
That is a discipline the registry already asks for and `backend/tests/` enforces for the schema
side; this gate inherits it rather than replacing it. And it says nothing about whether the prose
is right — only that it was written against the version the code still claims.

Usage:
    python3 scripts/check_help_figures.py           # verify
    python3 scripts/check_help_figures.py --list    # every figure and where it is explained
    python3 scripts/check_help_figures.py --probe   # prove it still rejects a stale pin
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HELP = REPO / "docs" / "help"
TRACED = REPO / "backend" / "app" / "schemas" / "traced_figures.py"

#: Figures the help does not explain anywhere, each with the reason. ONLY EVER SHRINKS.
#: A figure a reader never meets needs no paragraph — but it needs a line here saying so, because
#: the alternative is a gate that quietly stops covering things.
UNEXPLAINED: dict[str, str] = {}

_FIG = re.compile(r"<!--[^>]*?\bfig:\s*([A-Za-z0-9_.]+)")
_HEADING = re.compile(r"^(#{2,4})\s+(.*?)(?:\s+\{#([a-z0-9-]+)\})?$")


def spec_versions() -> set[str]:
    """Every `spec_version` in the registry, parsed as text — no import, no app, no node."""
    return set(re.findall(r'TracedFigure\(\s*"[^"]+",\s*"([^"]+)"', TRACED.read_text(encoding="utf-8")))


def pins() -> list[tuple[str, str, int, str]]:
    """(version, page, line, the heading it sits under) for every `fig:` in the corpus."""
    out: list[tuple[str, str, int, str]] = []
    for path in sorted(HELP.glob("*.md")):
        heading = "(top of page)"
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            match = _HEADING.match(line)
            if match:
                heading = match.group(2).strip()
            for version in _FIG.findall(line):
                out.append((version, path.stem, number, heading))
    return out


def check(found: list[tuple[str, str, int, str]], versions: set[str], excused: dict[str, str]) -> list[str]:
    problems: list[str] = []
    for version, page, line, heading in found:
        if version in versions:
            continue
        base = version.rsplit(".", 1)[0]
        now = sorted(v for v in versions if v.startswith(base + "."))
        problems.append(
            f"  docs/help/{page}.md:{line} — \"{heading}\" is pinned to {version}, which the "
            f"registry no longer has"
            + (f"\n      it now says: {', '.join(now)}" if now else "")
        )
    pinned = {version for version, *_ in found}
    for version in sorted(versions - pinned - set(excused)):
        problems.append(f"  {version} is explained nowhere in the help, and is not excused")
    for version in sorted(set(excused) & pinned):
        problems.append(f"  {version} is explained now — remove it from UNEXPLAINED")
    return problems


def probe() -> int:
    """Prove it still fails, on the three ways this contract breaks."""
    versions = {"safe_to_spend.v1", "buffer.v1"}
    cases = [
        ("a definition version moved under a page that explains it",
         [("safe_to_spend.v2", "safe-to-spend", 3, "The sum")], {"buffer.v1": "x"}, True),
        ("a figure nobody explains, and nobody excused",
         [("safe_to_spend.v1", "safe-to-spend", 3, "The sum")], {}, True),
        ("a figure that got its section but kept its excuse",
         [("safe_to_spend.v1", "s", 3, "x"), ("buffer.v1", "s", 4, "x")], {"buffer.v1": "x"}, True),
        ("everything pinned and current",
         [("safe_to_spend.v1", "s", 3, "x"), ("buffer.v1", "s", 4, "x")], {}, False),
    ]
    ok = True
    for label, found, excused, expected in cases:
        failed = bool(check(found, versions, excused))
        if failed != expected:
            ok = False
        print(f"  {'REJECTS' if failed else 'accepts ':<9} {label}")
    print(f"\n[help-figures] probe {'ok' if ok else 'BROKEN'} — the gate can still fail.")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="every figure and where it is explained")
    parser.add_argument("--probe", action="store_true", help="prove it rejects a stale pin")
    args = parser.parse_args()

    if args.probe:
        return probe()

    versions = spec_versions()
    found = pins()

    if args.list:
        for version in sorted(versions):
            where = [f"{p}.md:{n} ({h})" for v, p, n, h in found if v == version]
            print(f"  {version:<24} {'; '.join(where) if where else '— ' + UNEXPLAINED.get(version, 'NOWHERE')}")
        return 0

    problems = check(found, versions, UNEXPLAINED)
    if problems:
        print("[help-figures] the help and the figure registry disagree:\n", file=sys.stderr)
        print("\n".join(problems), file=sys.stderr)
        print(
            "\nA bumped `spec_version` means the figure now counts something else. Re-read the\n"
            "sections pinned to it before moving the pin — that is the whole reason this fails\n"
            "rather than warning. Do NOT add an entry to UNEXPLAINED to make a run pass.",
            file=sys.stderr,
        )
        return 1

    pages = len({p for _, p, _, _ in found})
    print(
        f"[help-figures] {len(versions)} figure definition(s), all explained and pinned — "
        f"{len(found)} pin(s) across {pages} page(s).\n"
        "A bumped version breaks the build where the figure is EXPLAINED, not only where it is\n"
        "defined. It cannot see a behaviour change that skipped the version bump."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
