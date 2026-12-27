#!/usr/bin/env python3
"""No doc may name a preflight tier for the pre-push hook other than the one it runs.

WHY THIS EXISTS, and it is the second occurrence that earned it.

The pre-push hook ran the FULL gate until 22 August 2026 and the quick tier after it. Five
sentences across three files went on saying `--full`. On 25 August a push printed `61 of 72`
where the docs promised the complete gate — vitest, the production build and the E2E suite were
not in it — and two files disagreed with THEMSELVES within one screen: `CONTRIBUTING.md` said
`--quick` on one line and "always runs the full gate (`--full`)" nine lines later.

The first occurrence is #467: the split edited the INSTALLED copy of the hook and left the
versioned one — the one every other machine gets — passing `--full`. `check_installed_hooks_match.py`
came out of that one and covers it, because there the two copies are supposed to be identical.

Three gates were green while the claim was false, and that is the point of this file:

  · `check_doc_commands.py`  asserts a documented command EXISTS. `release_preflight.sh` exists and
                             `--full` is a real flag of it, so a false sentence walks straight through.
  · `check_docs_claims.py`   checks two specific equalities (ADR references, the README language
                             count). It has no opinion about the push gate.
  · `check_installed_hooks_match.py`  compares the two copies of the HOOK to each other. It never
                             compares a hook to a doc.

Existence, twice, and an equality that was not this one. None of them tests whether a sentence is
TRUE.

## What it reads, and the two shapes it cannot see

The hook is the authority: this parses the tier out of `scripts/hooks/pre-push` and fails loudly
if that file stops having exactly one invocation, because a check that quietly finds nothing is
worse than no check.

It reads every tracked `.md`, `.sh`, `.yml`/`.yaml` and `.py` file. Until #1031 it read `.md`
only, and the third occurrence lived in the three shapes it could not see: the MODES header of
`release_preflight.sh` itself said the hook invokes the full gate for a week after the hook moved
to the quick tier, `ci.yml` carried the same sentence as a comment, and a test docstring repeated
it. Widening the glob alone would have reported five units, one of them a recollection in
`check_installed_units.sh` quoting both flags — that one was rewritten in words first, the
convention below.

A claim is then a UNIT that mentions `pre-push` and names a tier. Two kinds of unit, both measured
against the real text before choosing them:

  sentence   A sentence may span source lines, which a line-scoped rule misses (one of the five
             had the flag on the line after "pre-push"). Paragraph scope was measured too and is
             worse: it flags CONTRIBUTING's legitimate `--fast` sentence, which sits in the same
             block as the false one.
  table row  A row's claim and its command live in different cells — CLAUDE.md's canonical row
             says "this is what the pre-push hook invokes" in one cell and gives the command in
             the next, so sentence scope alone never sees it. On a row only a flag ATTACHED to a
             `release_preflight.sh` invocation counts, which is what keeps a row that merely
             recounts history out of the findings.

NOT COVERED, printed on every run and repeated here so nobody has to run it to find out:

  · prose that names the tier in WORDS with no flag token — "runs the full `release_preflight.sh`"
    was one of the five and this check would not have caught it.
  · it cannot tell a claim from a recollection. A sentence that QUOTES a flag is read as claiming
    it, so history in this repo is written in words instead (see
    `docs/self-hosting/releases-and-versioning.md`).

Shown able to fail before it was trusted: `--ref f6b748e7` (the commit before the first repair)
reports six findings; with the wider glob, the commit before #1031 reports five; the working tree
reports none.

Runs standalone (stdlib only):
    python3 scripts/check_push_gate_claims.py
    python3 scripts/check_push_gate_claims.py --ref <commit>
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
HOOK = "scripts/hooks/pre-push"
TIERS = ("--quick", "--full", "--fast")
# A flag attached to an actual invocation, which is what separates a claim from a recollection on
# a table row. The trailing quote is NOT optional decoration: the hook calls the script through
# "$REPO_ROOT/scripts/release_preflight.sh", so a pattern that only allowed a backtick (which is
# how the docs write it, inside a span) read the hook as having no invocation at all. It cost two
# runs here before the assert below said so out loud.
INVOCATION = re.compile(r"""release_preflight\.sh["'`]?\s+(--\w+)""")


def _read(ref: str | None, path: str) -> str:
    if ref is None:
        return (REPO_ROOT / path).read_text(encoding="utf-8", errors="replace")
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "show", f"{ref}:{path}"],
        capture_output=True, text=True,
        # `check=False` on purpose: a file that does not exist at that ref is an empty doc, not an
        # error. A ref-scoped run is for auditing history, where files come and go.
        check=False,
    )
    return out.stdout


# WHAT IS READ. Markdown, and — since #1031 — shell, workflow and Python files too: the header of
# `release_preflight.sh` itself said the hook runs `--full` for a week after the hook moved to
# `--quick`, `ci.yml` carried the same sentence in a comment and a test docstring repeated it, and
# a check that read only `.md` could not see any of the three. The hook is the authority and is
# not a claimant; this file names every tier by construction and is not one either.
DOC_SUFFIXES = (".md", ".sh", ".yml", ".yaml", ".py")
NOT_CLAIMANTS = frozenset({HOOK, "scripts/check_push_gate_claims.py"})


def _tracked_docs(ref: str | None) -> list[str]:
    args = ["git", "-C", str(REPO_ROOT), "ls-files"]
    if ref is not None:
        args = ["git", "-C", str(REPO_ROOT), "ls-tree", "-r", "--name-only", ref]

    out = subprocess.run(args, capture_output=True, text=True, check=True)
    return [
        p
        for p in out.stdout.splitlines()
        if p.endswith(DOC_SUFFIXES) and p not in NOT_CLAIMANTS
    ]


def hook_tier(ref: str | None) -> str:
    """The tier the hook actually passes. Loud when the hook's shape changes."""
    src = _read(ref, HOOK)
    found = [flag for flag in INVOCATION.findall(src) if flag in TIERS]
    distinct = set(found)
    if len(distinct) != 1:
        raise SystemExit(
            f"[push-gate-claims] cannot read a single tier out of {HOOK} — "
            f"invocations found: {found or 'none'}. The hook's shape changed; teach this check "
            "the new shape rather than deleting the stage."
        )
    return found[0]


def claims(text: str):
    """Every unit that says something about the hook, as (kind, text, tiers named)."""
    for para in re.split(r"\n\s*\n", text):
        flat = " ".join(para.split())
        # Split on table cells FIRST: without it the rows of one table run together and a tier from
        # a neighbouring row reads as this row's claim.
        for cell in flat.split("|"):
            for sentence in re.split(r"(?<=[.!?])\s+", cell):
                if "pre-push" in sentence:
                    named = [t for t in TIERS if t in sentence]
                    if named:
                        yield "sentence", sentence.strip(), named
    for line in text.splitlines():
        if line.lstrip().startswith("|") and "pre-push" in line:
            named = [f for f in INVOCATION.findall(line) if f in TIERS]
            if named:
                yield "table row", " ".join(line.split()), named


def main(argv: list[str]) -> int:
    ref: str | None = None
    if "--ref" in argv:
        ref = argv[argv.index("--ref") + 1]

    tier = hook_tier(ref)
    docs = _tracked_docs(ref)

    agreeing: list[tuple[str, str]] = []
    problems: list[tuple[str, str, list[str], str]] = []
    for path in docs:
        found = list(claims(_read(ref, path)))
        # One defect, not two: a row that merely restates a sentence already reported is dropped.
        sentences = [text for kind, text, _ in found if kind == "sentence"]
        for kind, text, named in found:
            if kind == "table row" and any(s and s in text for s in sentences):
                continue
            wrong = [t for t in named if t != tier]
            if wrong:
                problems.append((path, kind, wrong, text))
            else:
                agreeing.append((path, text))

    print(f"[push-gate-claims] the hook runs {tier} ({HOOK})")
    print(
        f"[push-gate-claims] read {len(docs)} tracked file(s) ({', '.join(DOC_SUFFIXES)}); "
        f"{len(agreeing) + len(problems)} unit(s) name a tier beside \"pre-push\"."
    )
    # THE SCOPE PRINTS ON EVERY RUN, NOT ONLY ON FAILURE. A gate that goes quiet when it passes
    # never shows the reader how narrow it is, and this one is narrow by construction.
    print("[push-gate-claims] NOT COVERED — two shapes this check cannot see:")
    print("  · prose that names the tier in WORDS with no flag token, e.g. "
          "\"runs the full `release_preflight.sh`\"")
    print("  · a recollection reads as a claim: a sentence QUOTING a flag is treated as naming it, "
          "so history is written in words")

    if not problems:
        for path, text in agreeing:
            print(f"  ok  {path}: {text[:96]}")
        return 0

    print(f"\n[push-gate-claims] FAIL — {len(problems)} doc unit(s) name a tier the hook does not run:")
    for path, kind, wrong, text in problems:
        print(f"  {path} [{kind}] claims {', '.join(wrong)}")
        print(f"      {text[:150]}")
    print(
        f"\n  The hook is the authority ({HOOK}). Either correct the sentence, or — if it only "
        f"RESTATES the tier — point at the hook instead of retyping it."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
