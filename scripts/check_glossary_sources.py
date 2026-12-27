#!/usr/bin/env python3
"""Every glossary definition names the code that fixes its meaning, and that code still exists.

WHY THIS EXISTS, and it is a measurement rather than a principle. 230 definitions of this app's
vocabulary were drafted from the strings a reader sees, each with the instruction to verify against
the code. A second reader then checked every one:

    correct           60
    imprecise        112
    wrong             32
    not user-facing   25

The number that matters is not 73% but the CALIBRATION. 198 of the 230 were self-reported
"verified — I read the computation". 53 of those held up. Self-certification does not work on this
material, because the failure is almost always the same quiet one: a definition that says "total of
X" where the code excludes internal transfers, converts per currency, or bounds a period. It reads
correct. It is checkable only against the computation.

So the anchor is not a courtesy — it is the thing that makes a second reading possible at all. A
definition with no source cannot be checked by anybody, ever, and will be believed.

WHAT THIS GATE ENFORCES:

    every term has a source          a definition nobody can check is not a definition
    the source resolves              the file exists; a named symbol is in it
    a versioned figure is pinned     `fig:` must match `traced_figures.py` EXACTLY

WHAT IT CANNOT ENFORCE, and this is the honest half: **whether the sentence is true.** No gate reads
prose. It makes the claim auditable and it fails when the ground moves. It does not make it right.
That sentence prints on every run.

THE `fig:` FIELD IS THE ONE BEHAVIOUR CHECK AVAILABLE. `backend/app/schemas/traced_figures.py`
registers each traced figure with a `spec_version` — `safe_to_spend.v1`, `buffer.v1`,
`ready_to_assign.v1`. That suffix is a DEFINITION version. A definition pinned to `.v1` fails the
build the day the registry says `.v2`, which is the one place the "behaviour changed, the words did
not" class is cheap to catch. Four commits in this repo moved what counts as spendable and every
one of them left the quoted strings alone; `check_help_citations.py` says in its own output that it
cannot see that. Here, for nineteen figures, something can.

THE CONVENTION, in an HTML comment because the corpus already carries metadata that way and because
a reader must never meet a file path:

    ### Safe to spend {#g-safe-to-spend}
    <!-- src: backend/app/services/buffer.py sym: compute_safe_to_spend fig: safe_to_spend.v1 -->

`src:` is required. `sym:` and `fig:` are optional and checked when present.

Usage:
    python3 scripts/check_glossary_sources.py           # verify
    python3 scripts/check_glossary_sources.py --list    # every term and its anchor
    python3 scripts/check_glossary_sources.py --probe   # prove it still rejects a broken anchor
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
GLOSSARY = REPO / "docs" / "help" / "glossary.md"
TRACED = REPO / "backend" / "app" / "schemas" / "traced_figures.py"

TERM = re.compile(r"^###\s+(.*?)\s+\{#(g-[a-z0-9-]+)\}\s*$")
ANY_HEADING = re.compile(r"^#{2,4}\s")
SOURCE = re.compile(r"^<!--\s*src:\s*(\S+)(?:\s+sym:\s*(\S+))?(?:\s+fig:\s*(\S+))?\s*-->\s*$")

LIMITS = (
    "This gate checks that every definition NAMES code that exists, and that a pinned figure\n"
    "version still matches the registry. It does not read the definition. A sentence can be\n"
    "anchored, current, and wrong — that is what the second reader is for."
)


def spec_versions() -> set[str]:
    """Every `spec_version` in the traced-figure registry, as text — no import, no app."""
    return set(re.findall(r'TracedFigure\(\s*"[^"]+",\s*"([^"]+)"', TRACED.read_text(encoding="utf-8")))


def terms(text: str) -> list[tuple[int, str, str, str | None]]:
    """(line, term, anchor, source-comment or None) for every term heading in the page."""
    out: list[tuple[int, str, str, str | None]] = []
    lines = text.splitlines()
    for index, line in enumerate(lines):
        match = TERM.match(line)
        if not match:
            continue
        # The source comment is the FIRST thing after the heading. Scanning to the next heading
        # instead would let a comment for one term be read as the previous term's.
        source = None
        for candidate in lines[index + 1 : index + 4]:
            if ANY_HEADING.match(candidate):
                break
            if candidate.strip():
                source = candidate.strip() if candidate.strip().startswith("<!--") else None
                break
        out.append((index + 1, match.group(1), match.group(2), source))
    return out


def check(entries: list[tuple[int, str, str, str | None]], versions: set[str]) -> list[str]:
    problems: list[str] = []
    seen: dict[str, str] = {}
    for line, term, anchor, source in entries:
        where = f"docs/help/glossary.md:{line}"
        if anchor in seen:
            problems.append(f"  {where}: anchor #{anchor} is already used by \"{seen[anchor]}\"")
        seen[anchor] = term
        if source is None:
            problems.append(f"  {where}: \"{term}\" has no `<!-- src: … -->` under its heading")
            continue
        match = SOURCE.match(source)
        if not match:
            problems.append(f"  {where}: \"{term}\" — source comment is malformed:\n      {source}")
            continue
        path, symbol, figure = match.groups()
        target = REPO / path
        if not target.exists():
            problems.append(f"  {where}: \"{term}\" — src: {path} does not exist")
            continue
        if symbol and symbol not in target.read_text(encoding="utf-8", errors="replace"):
            problems.append(f"  {where}: \"{term}\" — sym: {symbol} is not in {path}")
        if figure and figure not in versions:
            base = figure.rsplit(".", 1)[0]
            now = sorted(v for v in versions if v.startswith(base + "."))
            problems.append(
                f"  {where}: \"{term}\" — fig: {figure} is not in the traced-figure registry"
                + (f"\n      the registry now says: {', '.join(now)}" if now else "")
            )
    return problems


def probe() -> int:
    """Prove it still rejects, on the four ways an anchor goes bad."""
    versions = {"safe_to_spend.v1"}
    cases = [
        ("a term with no source at all", [(1, "Buffer", "g-buffer", None)], True),
        ("a source naming a file that is gone", [(1, "B", "g-b", "<!-- src: backend/app/gone.py -->")], True),
        (
            "a symbol that has been renamed",
            [(1, "B", "g-b", "<!-- src: backend/app/schemas/traced_figures.py sym: nope_xyz -->")],
            True,
        ),
        (
            "a figure whose definition version moved",
            [(1, "B", "g-b", "<!-- src: backend/app/schemas/traced_figures.py fig: safe_to_spend.v2 -->")],
            True,
        ),
        (
            "two terms claiming one anchor",
            [
                (1, "B", "g-b", "<!-- src: backend/app/schemas/traced_figures.py -->"),
                (9, "C", "g-b", "<!-- src: backend/app/schemas/traced_figures.py -->"),
            ],
            True,
        ),
        (
            "a well-formed entry",
            [(1, "B", "g-b", "<!-- src: backend/app/schemas/traced_figures.py fig: safe_to_spend.v1 -->")],
            False,
        ),
    ]
    ok = True
    for label, entries, expected in cases:
        failed = bool(check(entries, versions))
        if failed != expected:
            ok = False
        print(f"  {'REJECTS' if failed else 'accepts ':<9} {label}")
    print(f"\n[glossary-sources] probe {'ok' if ok else 'BROKEN'} — the gate can still fail.")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="print every term and its anchor")
    parser.add_argument("--probe", action="store_true", help="prove it rejects a broken anchor")
    args = parser.parse_args()

    if args.probe:
        return probe()

    if not GLOSSARY.exists():
        # Not an error. The page is being written; this gate arrives before it does.
        print("[glossary-sources] docs/help/glossary.md does not exist yet — nothing to check.")
        return 0

    entries = terms(GLOSSARY.read_text(encoding="utf-8"))
    versions = spec_versions()
    problems = check(entries, versions)

    if args.list:
        for _line, term, anchor, source in entries:
            print(f"  {anchor:<34} {term}\n      {source or 'NO SOURCE'}")
        return 0

    if problems:
        print("[glossary-sources] definitions whose anchor does not hold:\n", file=sys.stderr)
        print("\n".join(problems), file=sys.stderr)
        print(
            "\nA definition with no source cannot be checked by anybody and will be believed.\n"
            "If the code moved, move the anchor with it. If a figure's definition version moved,\n"
            "the definition itself is the thing to re-read — that is what the version is for.\n\n"
            + LIMITS,
            file=sys.stderr,
        )
        return 1

    pinned = sum(1 for _, _, _, s in entries if s and "fig:" in s)
    symbols = sum(1 for _, _, _, s in entries if s and "sym:" in s)
    print(
        f"[glossary-sources] {len(entries)} term(s), every one anchored to code that exists.\n"
        f"{symbols} name a symbol; {pinned} are pinned to a figure definition version.\n" + LIMITS
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
