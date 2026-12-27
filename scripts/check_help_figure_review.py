#!/usr/bin/env python3
"""Change what a traced figure counts, and the paragraphs explaining it get read.

THE GAP THIS FILLS IS ONE ANOTHER GATE NAMES ITSELF. `check_help_figures.py` pins each help
section to a figure's `spec_version`, so a bump from `.v1` to `.v2` breaks the build where the
figure is EXPLAINED. Its own docstring admits what it cannot see: **a behaviour change that
skipped the version bump.** Nothing then fails, and the help quietly describes the old figure.

This is the backstop. It does not read prose and it does not judge correctness. It says: this
branch changed a file that DEFINES a figure the help explains, and did not open the pages that
explain it. Read them together.

WHY ONLY THE FILES THAT DEFINE A FIGURE, and why that is the whole design. The obvious version of
this check maps every source file the help names — 82 of them, through the glossary's `src:`
lines. Measured over the last 200 commits on main, that fires on **44%** of commits: one in two,
which is a gate people learn to click past rather than a gate. It also has no recall on the cases
that prompted it — three help sections went stale in one day, and none of the files involved was
in that map, because `src:` names where a MEANING is computed and those were where a LABEL is drawn.

A file defines a figure when its code holds the figure's version as a string: a constant
(`SPEC_VERSION = "buffer.v1"`), an entry of a dict of them (`SPEC_VERSIONS`, cashflow's three
figures) or an argument (`spec_version="category_spend.v1"`), read from the syntax tree. The
schemas are left out: the registry names every version and the API examples quote them, and
neither computes one. A version the help pins that no file holds is red, because a figure that
leaves the map leaves this check with it (#1995).

Narrowed to the files that define a pinned figure, the same measurement gives **6%** — thirteen
commits in two hundred, roughly one a fortnight, each naming one to three pages. That is a rate
worth reading.

THE FRONTEND CASES HAVE NO CHEAP MAP AND ARE NOT ATTEMPTED. Catching them needs a registry from
card or settings section to component file, and such a registry drifts exactly like the things
this project keeps finding drifted — you would be fighting the class with the class. That one
stays a rule in the handover: re-read a section before shipping it if code moved since,
especially if you moved it.

THE ESCAPE IS A DECISION, NOT A FLAG. If the pages are still correct, say so in a commit message:

    Help-reviewed: safe-to-spend money-in-and-out

That records who looked and when, in the history, where the next person can find it. There is no
environment variable and no allowlist, because both turn "I checked" into "I skipped".

Usage:
    python3 scripts/check_help_figure_review.py           # verify the branch against origin/main
    python3 scripts/check_help_figure_review.py --list    # the figure files and their pages
"""

from __future__ import annotations

import argparse
import ast
import functools
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HELP = REPO / "docs" / "help"
BACKEND = REPO / "backend" / "app"
# THE BRANCH IS MEASURED FROM `origin/main`, NOT `main` (#1592). A CI checkout is a detached merge
# commit with no local `main`, so this printed "skipped" and passed on every run there. A clone
# that cannot name the base says NOT RUN with the preflight's status for it (66, see
# scripts/lib/stage_runner.sh), which a workflow reads as the failure it is.
BASE = "origin/main"
NOT_RUN_EXIT = 66


def git(*args: str) -> str:
    return subprocess.run(  # list-form, no shell; args are constants + git refs
        ["git", *args],  # git from PATH, as check_ci_health.py does
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=30,
    ).stdout.strip()


def pinned_versions() -> dict[str, set[str]]:
    """Figure version -> the help pages that pin it with a `fig:` marker."""
    pinned: dict[str, set[str]] = {}
    for page in sorted(HELP.glob("*.md")):
        for match in re.finditer(r"<!--[^>]*?fig:\s*(\S+?)\s*-->", page.read_text(encoding="utf-8")):
            pinned.setdefault(match.group(1), set()).add(page.stem)
    return pinned


@functools.lru_cache(maxsize=1)
def defining_files(versions: frozenset[str]) -> dict[str, set[str]]:
    """Version -> the source files whose code holds it as a string (the module docstring says why
    the schemas are not among them)."""
    found: dict[str, set[str]] = {}
    for path in sorted(BACKEND.rglob("*.py")):
        if (BACKEND / "schemas") in path.parents:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value in versions:
                found.setdefault(node.value, set()).add(path.relative_to(BACKEND.parents[1]).as_posix())
    return found


def figure_files() -> dict[str, set[str]]:
    """Source file -> the help pages that explain a figure that file defines."""
    pinned = pinned_versions()
    out: dict[str, set[str]] = {}
    for version, sources in defining_files(frozenset(pinned)).items():
        for source in sources:
            out.setdefault(source, set()).update(pinned[version])
    return out


def branch_range() -> str | None:
    """`<merge-base>..HEAD` from origin/main, or None when HEAD adds nothing to it.

    Raises LookupError when this clone cannot name the base: a check that cannot measure."""
    if not git("rev-parse", "--verify", "--quiet", BASE):
        raise LookupError(f"{BASE} does not resolve in this clone")
    base = git("merge-base", BASE, "HEAD")
    head = git("rev-parse", "HEAD")
    if not base:
        raise LookupError(f"{BASE} and HEAD share no commit in this clone (a shallow fetch?)")
    return None if base == head else f"{base}..HEAD"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="the figure files and their pages")
    parser.add_argument("--probe", action="store_true", help="replay real history through it")
    args = parser.parse_args()

    mapping = figure_files()
    pinned = pinned_versions()
    unmapped = sorted(set(pinned) - set(defining_files(frozenset(pinned))))
    if unmapped:
        print("[help-figure-review] the help pins a figure no source file defines:", file=sys.stderr)
        for version in unmapped:
            print(f"  {version}   ({', '.join(sorted(pinned[version]))})", file=sys.stderr)
        print(
            "\nA figure outside the map is outside this check. Hold its version in the code that\n"
            "computes it as a string (a constant, a dict entry or an argument), or correct the\n"
            "`fig:` marker.",
            file=sys.stderr,
        )
        return 1

    if args.probe:
        # Replayed against the repo's own history rather than a mock: the last commits on main
        # that touched one of these files are exactly the shape this gate exists to catch, and if
        # it stays silent on all of them it is measuring nothing.
        found = 0
        for sha in git("log", "--format=%H", "-400", "main").split():
            changed = set(git("show", "--name-only", "--format=", "--diff-filter=ACMR", sha).split())
            touched = sorted(f for f in changed if f in mapping)
            if not touched:
                continue
            want: set[str] = set()
            for source in touched:
                want |= mapping[source]
            opened = {p for p in want if f"docs/help/{p}.md" in changed}
            verdict = "would PASS" if want <= opened else "would FAIL"
            print(f"  {verdict}  {sha[:8]}  {', '.join(f.split('/')[-1] for f in touched)}"
                  f"  ->  {', '.join(sorted(want - opened)) or 'all pages opened'}")
            found += 1
            if found == 8:
                break
        print(f"\n[help-figure-review] replayed {found} real commit(s). A run that flags none of "
              f"these is measuring nothing.")
        return 0 if found else 1

    if args.list:
        for source, pages in sorted(mapping.items()):
            print(f"  {source}\n      {', '.join(sorted(pages))}")
        return 0

    try:
        span = branch_range()
    except LookupError as why:
        print(f"NOT RUN — {why}, so this branch has nothing to be compared with: git fetch origin main")
        return NOT_RUN_EXIT
    if span is None:
        print(f"[help-figure-review] HEAD adds nothing to {BASE} — no change to judge.")
        return 0

    changed = set(git("diff", "--name-only", "--diff-filter=ACMR", span).split())
    touched = sorted(f for f in changed if f in mapping)
    if not touched:
        print(
            f"[help-figure-review] this branch changes none of the {len(mapping)} files that "
            "define a figure the help explains."
        )
        return 0

    want: set[str] = set()
    for source in touched:
        want |= mapping[source]
    opened = {p for p in want if f"docs/help/{p}.md" in changed}
    reviewed: set[str] = set()
    for line in git("log", "--format=%B", span).splitlines():
        match = re.match(r"\s*Help-reviewed:\s*(.+)$", line, re.I)
        if match:
            reviewed |= set(match.group(1).replace(",", " ").split())

    unread = sorted(want - opened - reviewed)
    if not unread:
        print(
            f"[help-figure-review] {len(touched)} figure file(s) changed; all "
            f"{len(want)} page(s) explaining them were opened or reviewed."
        )
        return 0

    print("[help-figure-review] a figure changed and the pages explaining it were not read:\n", file=sys.stderr)
    for source in touched:
        print(f"  {source}", file=sys.stderr)
        for page in sorted(mapping[source]):
            state = "opened" if page in opened else "reviewed" if page in reviewed else "NOT READ"
            print(f"      docs/help/{page}.md   {state}", file=sys.stderr)
    print(
        "\nThis does not say the help is wrong — it says nobody looked. `check_help_figures.py`\n"
        "catches a bumped `spec_version`; this catches the change that did not bump one, which is\n"
        "the case that gate says in its own output it cannot see.\n\n"
        "Read them. If they are still correct, record that in a commit message:\n\n"
        f"    Help-reviewed: {' '.join(unread)}\n",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
