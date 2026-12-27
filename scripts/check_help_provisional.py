#!/usr/bin/env python3
"""A help section that exists because of an open defect says so, and stops being true when it closes.

WHY. Some of what the help has to say is only true until somebody fixes it. Three cards read a
different set of transactions from the gauges above them (#458). The currency card prints the date
of the freshest rate under a warning the oldest one triggered (#455). On a phone, "Download backup"
fetches the whole database and throws it away (#457 family). Describing those honestly is the right
answer while they are true — a reader meeting the behaviour deserves to find it explained rather
than to conclude they misread the screen.

But the paragraph is then a liability with no expiry. The fix lands, the words stay, and the help
now describes behaviour the app no longer has — which is the exact failure every other gate here
admits it cannot see, arriving through the front door this time.

So it gets an expiry, and the expiry is the issue itself:

    :::warn Three of the six count something else
    <!-- until: #458 -->
    …
    :::

CLOSING THE ISSUE FAILS THIS GATE. Not because closing is wrong, but because the reason the
paragraph existed is gone and somebody has to re-read it. Usually that means deleting it; sometimes
the fix was partial and the paragraph needs rewriting. Either way it is a decision, and the point
is that it gets made rather than missed.

THE DISTINCTION THIS ENFORCES, and it is the owner's: a difference that LASTS — a smaller screen,
a different order, a control that is a sheet instead of a popover — is ordinary documentation and
carries no marker. A difference that is a DEFECT carries `until:`. Writing the second without the
marker is how a bug report becomes permanent documentation of itself.

A MARKER MAY NOT BE OLDER THAN THE ISSUE IT NAMES (#580). Pointing at an issue that did not exist
yet means the number was guessed or copied, and a guessed number expires against the wrong defect.

    Say plainly what this catches: NOTHING that has ever happened here. All 23 markers the corpus
    has ever carried are younger than their issue, the closest by 3h12m (#463 on
    budgets-and-envelopes.md: issue 2026-08-20T19:17Z, marker 20:29Z). It is a cheap invariant on a
    field one `gh` call already returns, not a measured defect — and it would NOT have caught the
    case that prompted it. That paragraph was FALSE when written, three hours after a correctly
    numbered issue, arriving with 84 lines of fresh prose. No date relation separates it from the
    other 22. Whether a marked sentence is true is not something this gate can see, and the margins
    it prints are the honest extent of what it does.

DEGRADES RATHER THAN BLOCKING, the same way `check_ci_health.py` does: no `gh`, no network, not
authenticated, or `HELP_PROVISIONAL_SKIP=1` → say so loudly and pass. A gate that cannot reach
GitHub must not stop a local push, and a gate that skips silently is the bug it exists to prevent.

CLOSING THE ISSUE IS THE FULL-REPAIR CASE. THE PARTIAL ONE IS THE ONE THAT HAPPENED (#478). Twice,
in the same pull request that wrote the text:

  * #462 — PR #453 repaired the phone backup button and did not close the issue. `backups.md` went
    on saying "No file is saved." Six false sentences.
  * #461 — the same PR gated the read path and left the announcing path ungated.
    `forecast-and-subscriptions.md` went on describing six figures as recomputed when none are.

In both, this gate was green and correct by its own rule: the issue was open, so the section was
allowed to describe a live defect. So there is a second condition, and it does not wait for a
close: **the branch changed a file the issue names, so the paragraph gets read.**

THE ESCAPE IS NARROWER THAN `check_help_figure_review.py`'S, AND THE MEASURED CASE IS WHY. There,
opening the page in the same range counts as reading it. Here it does not: in the case that
prompted this, the partial fix, the page and the marker were all in ONE commit (`9834c9f4`), and
the prose was false on arrival. A page appearing in a diff is not evidence that the marked
paragraph was checked against the change. The only escape is the same sentence that gate uses, said
on purpose:

    Help-reviewed: forecast-and-subscriptions

WHICH PATHS COUNT. The issue's own body, parsed for path-shaped tokens and resolved against the
tree — an exact match, or a unique suffix, so `dashboard/kpi-hero.tsx:631` finds the one file it
can mean. Narrowed to `backend/app/` and `frontend/src/` and excluding tests: an issue cites its
scripts, its hooks and its docs as context, and none of those change what the app does, which is
what the paragraph describes. WHAT THIS DELIBERATELY DOES NOT READ is where an issue number appears
in a commit message. Measured on the range that prompted this: neither #461 nor #462 appears in any
subject, both appear once in the body of the commit that WROTE the markers, and a rule reading that
fires on prose.

Usage:
    python3 scripts/check_help_provisional.py                     # verify this branch
    python3 scripts/check_help_provisional.py --list              # every section and its issue
    python3 scripts/check_help_provisional.py --probe A..B        # replay a real range through it
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HELP = REPO / "docs" / "help"
GH_TIMEOUT = 15  # never hang the push path

_UNTIL = re.compile(r"<!--\s*until:\s*#(\d+)\s*-->")
_HEADING = re.compile(r"^#{2,4}\s+(.*?)(?:\s+\{#[a-z0-9-]+\})?$")
_REVIEWED = re.compile(r"\s*Help-reviewed:\s*(.+)$", re.IGNORECASE)

# A path-shaped token in an issue body: two or more segments and a source extension, with any
# `:41` suffix left for the caller to strip. Prose is full of dotted words; a slash is what makes
# a token a path.
# LONGEST EXTENSION FIRST, and this was a real miss: with `ts` before `tsx` the alternation
# stopped at `mobile-settings.ts`, which is tracked by nothing, so an issue that named its
# file exactly resolved to nothing at all — while the issue beside it resolved fine and made
# the extractor look like it worked.
_BODY_PATH = re.compile(r"(?:[\w.-]+/)+[\w.-]+\.(?:tsx|ts|mjs|jsx|js|py)\b")

# The trees where a change alters what the app DOES. An issue cites its scripts, its hooks and its
# docs as context; none of those change the behaviour a provisional paragraph describes.
_APP_TREES = ("backend/app/", "frontend/src/")


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        capture_output=True, text=True, cwd=REPO, timeout=GH_TIMEOUT, check=False,
    ).stdout.strip()


def tracked(ref: str | None = None) -> list[str]:
    """Every tracked file, at `ref` or in the working tree."""
    out = git("ls-tree", "-r", "--name-only", ref) if ref else git("ls-files")
    return out.splitlines()


def issue_paths(body: str, files: list[str]) -> list[str]:
    """The app files an issue names — exact, or by a suffix that can only mean one file."""
    exact = set(files)
    found: set[str] = set()
    for token in _BODY_PATH.findall(body or ""):
        if token in exact:
            candidates = [token]
        else:
            # `dashboard/kpi-hero.tsx` is how an issue writes a path it has already located. A
            # suffix that matches two files is ambiguous and is dropped rather than guessed.
            candidates = [f for f in files if f.endswith("/" + token)]
            if len(candidates) != 1:
                continue
        for path in candidates:
            if path.startswith(_APP_TREES) and ".test." not in path and ".spec." not in path:
                found.add(path)
    return sorted(found)


def branch_range() -> str | None:
    """`main..HEAD`, or None when there is nothing to compare (on main, or no main)."""
    if not git("rev-parse", "--verify", "--quiet", "main"):
        return None
    base = git("merge-base", "main", "HEAD")
    head = git("rev-parse", "HEAD")
    return None if not base or base == head else f"{base}..HEAD"


def reviewed_in(span: str) -> set[str]:
    """Pages a commit message in this range says were read on purpose."""
    pages: set[str] = set()
    for line in git("log", "--format=%B", span).splitlines():
        match = _REVIEWED.match(line)
        if match:
            pages |= set(match.group(1).replace(",", " ").split())
    return pages


def moved(
    span: str,
    markers: list[tuple[int, str, int, str]],
    bodies: dict[int, str],
    files: list[str],
) -> list[tuple[int, str, int, str, list[str], bool]]:
    """Per marker whose issue's code this range changed: (…, the files, was it recorded as read).

    Both halves are returned rather than one, because a run that says "nothing changed" when
    something changed and was reviewed is describing the wrong thing.
    """
    changed = set(git("diff", "--name-only", "--diff-filter=ACMR", span).split())
    reviewed = reviewed_in(span)
    out = []
    for issue, page, line, heading in markers:
        touched = [f for f in issue_paths(bodies.get(issue, ""), files) if f in changed]
        if touched:
            out.append((issue, page, line, heading, touched, page in reviewed))
    return out


def _utc(stamp: str) -> datetime:
    """Both sides carry an offset — git the author's, GitHub a `Z` — so neither may be compared raw."""
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(UTC)


def provisional() -> list[tuple[int, str, int, str]]:
    """(issue, page, line, the nearest heading above it) for every `until:` in the corpus."""
    out: list[tuple[int, str, int, str]] = []
    for path in sorted(HELP.glob("*.md")):
        heading = "(top of page)"
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            match = _HEADING.match(line)
            if match:
                heading = match.group(1).strip()
            for issue in _UNTIL.findall(line):
                out.append((int(issue), path.stem, number, heading))
    return out


def marker_added(page: str, issue: int) -> str | None:
    """When this file first carried this marker, ISO-8601 — or None when git cannot say."""
    log = subprocess.run(
        ["git", "log", "--format=%aI", "--reverse", "-S", f"until: #{issue}", "--",
         f"docs/help/{page}.md"],
        capture_output=True, text=True, timeout=GH_TIMEOUT, cwd=REPO, check=False,
    )
    first = log.stdout.strip().splitlines()
    return first[0] if log.returncode == 0 and first else None


def issue_facts(number: int) -> tuple[str, str, str] | None:
    """(OPEN|CLOSED, createdAt, body), or None when GitHub could not be reached at all."""
    try:
        result = subprocess.run(
            ["gh", "issue", "view", str(number), "--json", "state,createdAt,body"],
            capture_output=True, text=True, timeout=GH_TIMEOUT, cwd=REPO, check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        # A deleted or transferred issue is not the same as an unreachable API. Both land here, and
        # both are worth a human look rather than a pass — but only the first is worth failing on,
        # and telling them apart from the exit code alone is not reliable. Treated as unreachable.
        return None
    try:
        payload = json.loads(result.stdout)
        return str(payload["state"]).upper(), str(payload["createdAt"]), str(payload.get("body") or "")
    except (ValueError, KeyError):
        return None


def probe(span: str) -> int:
    """Replay a real range: which markers, as they stood at its end, this would have named."""
    if ".." not in span:
        print(f"[help-provisional] --probe wants a range like A..B, not {span!r}", file=sys.stderr)
        return 2
    end = span.split("..")[-1] or "HEAD"
    files = tracked(end)
    markers: list[tuple[int, str, int, str]] = []
    for path in git("ls-tree", "--name-only", end, "docs/help/").splitlines():
        if not path.endswith(".md"):
            continue
        heading = "(top of page)"
        for number, line in enumerate(git("show", f"{end}:{path}").splitlines(), start=1):
            match = _HEADING.match(line)
            if match:
                heading = match.group(1).strip()
            for issue in _UNTIL.findall(line):
                markers.append((int(issue), Path(path).stem, number, heading))
    if not markers:
        print(f"[help-provisional] no `until:` marker existed at {end}. Nothing to replay.")
        return 1

    bodies: dict[int, str] = {}
    for issue in sorted({i for i, *_ in markers}):
        fact = issue_facts(issue)
        if fact is None:
            print(f"[help-provisional] could not reach GitHub for #{issue} — probe incomplete.")
            return 0
        bodies[issue] = fact[2]

    named = [h[:5] for h in moved(span, markers, bodies, files) if not h[5]]
    print(f"[help-provisional] {span}: {len(markers)} marker(s) stood at {end}; "
          f"{len(named)} would have been named.\n")
    for issue, page, line, heading, touched in named:
        print(f"  would NAME  docs/help/{page}.md:{line}  `until: #{issue}`  \"{heading}\"")
        for path in touched:
            print(f"                 {path}")
    for issue, page, line, _heading in markers:
        if not any(page == p and issue == i for i, p, *_ in named):
            print(f"  silent      docs/help/{page}.md:{line}  `until: #{issue}`")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="every provisional section")
    parser.add_argument("--probe", metavar="A..B", help="replay a real commit range through it")
    args = parser.parse_args()

    if args.probe:
        return probe(args.probe)

    found = provisional()
    if not found:
        print("[help-provisional] no section is marked provisional. Nothing to expire.")
        return 0

    if os.environ.get("HELP_PROVISIONAL_SKIP") == "1":
        print(
            f"[help-provisional] SKIPPED by HELP_PROVISIONAL_SKIP=1 — {len(found)} provisional "
            f"section(s) NOT checked against their issues."
        )
        return 0

    facts = {issue: issue_facts(issue) for issue in sorted({i for i, *_ in found})}
    states = {issue: (fact[0] if fact else None) for issue, fact in facts.items()}
    unreachable = [issue for issue, state in states.items() if state is None]

    # The margin is printed whether or not it fails: a gate that only speaks when angry leaves the
    # reader no way to see how close the corpus runs to the line it enforces.
    ages = {(issue, page): marker_added(page, issue) for issue, page, *_ in found}

    if args.list:
        for issue, page, line, heading in found:
            when, made = ages.get((issue, page)), (facts.get(issue) or (None, None))[1]
            print(f"  #{issue:<6} {states.get(issue) or 'unreachable':<12} "
                  f"docs/help/{page}.md:{line}  {heading}")
            print(f"           issue {made or '?'}   marker {when or 'not in this history'}")
        return 0

    guessed = [
        (issue, page, line, heading, ages[(issue, page)], facts[issue][1])
        for issue, page, line, heading in found
        if facts.get(issue) and ages.get((issue, page))
        and _utc(ages[(issue, page)]) < _utc(facts[issue][1])
    ]
    if guessed:
        print("[help-provisional] a marker is older than the issue it names:\n", file=sys.stderr)
        for issue, page, line, heading, when, made in guessed:
            print(f"  docs/help/{page}.md:{line} — \"{heading}\" was marked `until: #{issue}` at "
                  f"{when}, but #{issue} was opened at {made}", file=sys.stderr)
        print(
            "\nThe number was guessed or copied from another marker, and a guessed number expires\n"
            "against the wrong defect. Point it at the issue this paragraph is actually waiting on.",
            file=sys.stderr,
        )
        return 1

    expired = [(i, p, ln, h) for i, p, ln, h in found if states.get(i) == "CLOSED"]
    if expired:
        print("[help-provisional] a section outlived the defect it describes:\n", file=sys.stderr)
        for issue, page, line, heading in expired:
            print(f"  docs/help/{page}.md:{line} — \"{heading}\" is marked `until: #{issue}`, "
                  f"which is CLOSED", file=sys.stderr)
        print(
            "\nRe-read it. Usually the paragraph goes; sometimes the fix was partial and it needs\n"
            "rewriting against what the app does now. Do not just remove the marker — the marker\n"
            "is the only thing that made this a decision instead of a paragraph nobody revisits.",
            file=sys.stderr,
        )
        return 1

    span = branch_range()
    if span is None:
        print("[help-provisional] nothing to compare against main — the second condition "
              "(a changed file the issue names) was NOT measured.")
    else:
        files = tracked()
        bodies = {issue: (fact[2] if fact else "") for issue, fact in facts.items()}
        hits = moved(span, found, bodies, files)
        stale = [h[:5] for h in hits if not h[5]]
        if not stale:
            if hits:
                pages = sorted({p for _, p, *_ in hits})
                print(f"[help-provisional] this branch changes code behind "
                      f"{len(hits)} marked section(s); recorded as read: {', '.join(pages)}.")
            else:
                named = {f for issue, *_ in found for f in issue_paths(bodies.get(issue, ""), files)}
                print(f"[help-provisional] this branch changes none of the {len(named)} app "
                      f"file(s) those issues name.")
        if stale:
            print("[help-provisional] a paragraph describes a defect whose code this branch "
                  "changed:\n", file=sys.stderr)
            for issue, page, line, heading, touched in stale:
                print(f"  docs/help/{page}.md:{line} — \"{heading}\" is marked "
                      f"`until: #{issue}`, and this branch changes:", file=sys.stderr)
                for path in touched:
                    print(f"      {path}", file=sys.stderr)
            print(
                "\nThe issue is still open, so the paragraph is allowed to describe a live "
                "defect —\nbut part of that defect just moved, which is how #461 and #462 went "
                "false inside the\nvery pull request that wrote them. Read the paragraph against "
                "what the app does now.\n\n"
                "Opening the page is not the escape here: in that case the fix, the page and the "
                "marker\nwere one commit. Say it on purpose in a commit message:\n\n"
                f"    Help-reviewed: {' '.join(sorted({p for _, p, *_ in stale}))}\n",
                file=sys.stderr,
            )
            return 1

    if unreachable:
        print(
            f"[help-provisional] WARNING — could not reach GitHub for "
            f"{', '.join(f'#{i}' for i in unreachable)}. "
            f"{len(found) - len([f for f in found if f[0] in unreachable])} of {len(found)} "
            f"provisional section(s) checked; the rest are UNVERIFIED, not passing."
        )
        return 0

    print(
        f"[help-provisional] {len(found)} section(s) describe an open defect and say which one: "
        f"{', '.join(f'#{i}' for i in sorted(states))}.\n"
        "Each fails this gate when its issue closes, so the words cannot outlive the behaviour."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
