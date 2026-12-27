#!/usr/bin/env python3
"""Repair one form of a message and its plural sibling still says the old thing.

Twice now. `settingsGovernance.bootstrapSuccess` (#535) and `accountsPanel.unlinkKeeps` (#486):
both times a sentence was corrected in the singular, the `_plural` beside it was never opened, and
the readers who saw the wrong version were the MAJORITY — a plural fires at two and up, so the one
form that stayed false is the one almost everybody reads.

WHAT THIS CAN AND CANNOT SEE. It cannot read two sentences and say whether they claim the same
thing; nothing cheap can. It can see that one member of a pair changed in this branch and the other
did not, and that the two now resemble each other less than they did before. That is a proxy, and
naming it as one is the point: it catches the shape of the defect, not its meaning.

WHY THE SIMILARITY HALF IS THERE. Measured over the 108 commits that have touched `en.json`:
asymmetric change — one member edited, the sibling left alone, both present throughout — happened
**three** times. Two were grammar tweaks that moved the pair 0.02 (`income.otherSources`, twice).
The third was #486, which moved it **0.99 -> 0.53**. The gap between 0.02 and 0.46 is wide enough
to put a line through, so the gate fires on a drop past 0.15 and merely mentions the rest. One
firing in 108 commits is a rate worth reading; three would already be noise on a repo this size.

A DELETED SIBLING IS NOT THIS DEFECT and is skipped: removing `bootstrapSuccess_plural` because
nothing can ever select it was a deliberate act, and key parity is `i18n:check`'s job. This gate
only looks at pairs that exist on both sides of the branch.

ENGLISH ONLY. When the English of one form moves and its translations do not, that is
`check_locale_source_drift.py`. This is the layer above: the source disagreeing with itself.

THE ESCAPE IS A DECISION, NOT A FLAG — the form `check_help_figure_review.py` uses. If the pair is
right as it stands, say so in a commit message:

    Variant-reviewed: accountsPanel.unlinkKeeps

That records who looked, in the history, where the next person finds it.

Usage:
    python3 scripts/check_i18n_variant_siblings.py            # verify the branch against origin/main
    python3 scripts/check_i18n_variant_siblings.py --list     # the pairs and how alike they are
    python3 scripts/check_i18n_variant_siblings.py --probe    # replay real history through it
"""
from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EN = "frontend/src/lib/i18n/messages/en.json"

# The runtime resolves exactly one variant suffix — `context.tsx:151` appends `_plural` and nothing
# else — so that is the whole family. A wider suffix list looks more thorough and is not: it pulls
# in `categoryNames.cat_income_other`, a category called "Other Income" that no plural rule touches.
SUFFIX = "_plural"

# Below this the pair is treated as having drifted apart. Measured, not chosen: see the docstring.
DROP = 0.15

# THE BRANCH IS MEASURED FROM `origin/main`, NOT `main` (#1592). A CI checkout is a detached merge
# commit with no local `main`, so this printed "skipped" and passed on every run there. A clone
# that cannot name the base says NOT RUN with the preflight's status for it (66, see
# scripts/lib/stage_runner.sh), which a workflow reads as the failure it is.
BASE = "origin/main"
NOT_RUN_EXIT = 66


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=30,
        check=False,
    ).stdout.strip()


def flatten(tree: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in tree.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            out.update(flatten(value, path))
        elif isinstance(value, str):
            out[path] = value
    return out


def english_at(ref: str | None) -> dict[str, str] | None:
    """The flattened English at a ref, or from the working tree when ref is None."""
    if ref is None:
        return flatten(json.loads((REPO / EN).read_text(encoding="utf-8")))
    raw = subprocess.run(
        ["git", "show", f"{ref}:{EN}"],
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=30,
        check=False,
    )
    if raw.returncode != 0:
        return None
    try:
        return flatten(json.loads(raw.stdout))
    except json.JSONDecodeError:
        return None


def alike(one: str, other: str) -> float:
    return difflib.SequenceMatcher(None, one, other).ratio()


def diverged(before: dict[str, str], after: dict[str, str]) -> list[tuple[str, str, float, float]]:
    """Pairs where one form moved, the other did not, and both exist on both sides."""
    found = []
    for plural in sorted(k for k in after if k.endswith(SUFFIX)):
        base = plural[: -len(SUFFIX)]
        members = (base, plural)
        if any(m not in before or m not in after for m in members):
            continue  # added or deleted — not this defect
        moved = [m for m in members if before[m] != after[m]]
        if len(moved) != 1:
            continue
        found.append(
            (base, moved[0], alike(before[base], before[plural]), alike(after[base], after[plural]))
        )
    return found


def reviewed_in(span: str) -> set[str]:
    """Keys a commit message in this range says were looked at deliberately."""
    out: set[str] = set()
    for line in git("log", "--format=%B", span).splitlines():
        head, sep, rest = line.partition(":")
        if sep and head.strip().lower() == "variant-reviewed":
            out.update(part.strip() for part in rest.split(",") if part.strip())
    return out


def branch_range() -> str | None:
    """`<merge-base>..HEAD` from origin/main, or None when HEAD adds nothing to it.

    Raises LookupError when this clone cannot name the base: a check that cannot measure."""
    if not git("rev-parse", "--verify", "--quiet", BASE):
        raise LookupError(f"{BASE} does not resolve in this clone")
    base, head = git("merge-base", BASE, "HEAD"), git("rev-parse", "HEAD")
    if not base:
        raise LookupError(f"{BASE} and HEAD share no commit in this clone (a shallow fetch?)")
    return None if base == head else f"{base}..HEAD"


def report(
    pairs: list[tuple[str, str, float, float]], excused: set[str], english: dict[str, str]
) -> int:
    """`english` is the side being JUDGED, not the working tree: `--against` reads an old commit,
    where the keys may since have been renamed, and printing the pair from disk showed two dashes."""
    broke = [p for p in pairs if p[3] < p[2] - DROP and p[0] not in excused]
    quiet = [p for p in pairs if p not in broke]

    for base, moved, _was, now in quiet:
        why = "reviewed in a commit message" if base in excused else f"still {now:.2f} alike"
        print(f"[i18n-variant-siblings] note: {base} — only {moved.split('.')[-1]} moved, {why}.")

    if not broke:
        print(
            f"[i18n-variant-siblings] no pair drifted apart in this branch "
            f"({len(pairs)} changed one form only)."
        )
        return 0

    print("\n[i18n-variant-siblings] a message was repaired in one form and not the other:\n")
    for base, moved, was, now in broke:
        print(f"  {base}")
        print(f"    changed: {moved.split('.')[-1]}   alike {was:.2f} -> {now:.2f}")
        print(f"      one:  {english.get(base, '—')}")
        print(f"      many: {english.get(base + SUFFIX, '—')}")
    print(
        "\n  A plural fires at two and up, so the form left behind is the one most readers see.\n"
        "  Repair the sibling, or record the decision in a commit message:\n"
        f"      Variant-reviewed: {broke[0][0]}"
    )
    return 1


def probe() -> int:
    """Replay every commit that touched en.json. A gate that flags none of them measures nothing."""
    shas = git("log", "--format=%H", "--reverse", "--", EN).split()
    flagged = 0
    for sha in shas:
        before, after = english_at(f"{sha}~1"), english_at(sha)
        if before is None or after is None:
            continue
        for base, _moved, was, now in diverged(before, after):
            verdict = "would FAIL" if now < was - DROP else "would pass"
            if now < was - DROP:
                flagged += 1
            subject = git("log", "--format=%s", "-1", sha)[:52]
            print(f"  {verdict}  {sha[:8]}  {base:44} {was:.2f} -> {now:.2f}   {subject}")
    print(
        f"\n[i18n-variant-siblings] replayed {len(shas)} commit(s) that touched the English; "
        f"{flagged} would have failed."
    )
    return 0 if flagged else 1


def listing() -> int:
    english = english_at(None) or {}
    pairs = sorted(k[: -len(SUFFIX)] for k in english if k.endswith(SUFFIX))
    for base in pairs:
        print(f"  {alike(english[base], english[base + SUFFIX]):.2f}  {base}")
    print(f"\n[i18n-variant-siblings] {len(pairs)} pair(s) in {EN}.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="the pairs and how alike they are")
    parser.add_argument("--probe", action="store_true", help="replay real history through it")
    parser.add_argument("--against", metavar="REF", help="compare one commit against its parent")
    args = parser.parse_args()

    if args.probe:
        return probe()
    if args.list:
        return listing()

    if args.against:
        before, after = english_at(f"{args.against}~1"), english_at(args.against)
        if before is None or after is None:
            print(f"[i18n-variant-siblings] {EN} is not readable at {args.against}.")
            return 1
        one_commit = f"{args.against}~1..{args.against}"
        return report(diverged(before, after), reviewed_in(one_commit), after)

    try:
        span = branch_range()
    except LookupError as why:
        print(f"NOT RUN — {why}, so this branch has nothing to be compared with: git fetch origin main")
        return NOT_RUN_EXIT
    if span is None:
        print(f"[i18n-variant-siblings] HEAD adds nothing to {BASE} — no pair to judge.")
        return 0

    before, after = english_at(span.split("..")[0]), english_at(None)
    if before is None or after is None:
        print(f"NOT RUN — {EN} is not readable at the merge base, so no pair can be compared.")
        return NOT_RUN_EXIT
    return report(diverged(before, after), reviewed_in(span), after)


if __name__ == "__main__":
    sys.exit(main())
