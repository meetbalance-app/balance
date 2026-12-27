#!/usr/bin/env python3
"""Nothing git tracks may live under a directory the deploy scripts delete.

WHY THIS EXISTS. `scripts/apply_update.sh` removes `backend/storage/` and `backend/certs/` once
their contents have moved inside the service sandbox — that removal is the point of the move, not
a side effect. But `backend/certs/` held a TRACKED `.gitkeep`, so every install that had completed
the move carried a permanent ``D backend/certs/.gitkeep`` in `git status`.

A dirty tree is not cosmetic here. It is what `install.sh` refuses to update over, what
`deploy-review.sh` refuses to gate, and what every apply script checks before it touches anything.
Measured on 7 September 2026: an apply script refused to run on a box where the update had simply
done its job, and the operator had to be told why his own machine looked broken.

The repair is at the repo end, never at the script's: a placeholder for a directory the product no
longer uses should not be in the tree. Teaching the deploy script to spare it would undo the
sandbox move.

WHAT IT CHECKS. For each `rm -rf "$var"` in the deploy scripts whose `var` is assigned a path
under the repo root, it asks git whether anything is tracked there. Anything tracked is a failure,
named.

WHAT IT DOES NOT CHECK, said plainly so the green is not read as more than it is: it resolves only
assignments of the shape ``local? name="$REPO_ROOT/<literal>"`` in the same file — a path built
from two variables, or passed in, is invisible to it. It does not read the conditions guarding the
removal, so a deletion that can never fire is treated the same as one that always does. And it
says nothing about UNtracked files under those paths, which is the operator's data and none of its
business.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = [REPO / "scripts" / "apply_update.sh", REPO / "install.sh"]

#: `local legacy_certs="$REPO_ROOT/backend/certs"` — the shape the deploy scripts actually use.
_ASSIGN = re.compile(
    r'^\s*(?:local\s+)?([A-Za-z_][A-Za-z0-9_]*)="\$(?:REPO_ROOT|INSTALL_DIR|APP_DIR)/([^"$]+)"\s*$',
    re.MULTILINE,
)
_RM = re.compile(r'\brm\s+-rf\s+"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?"')


def tracked_under(rel: str) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "--", rel],
        capture_output=True,
        text=True,
    ).stdout.split()
    return out


def main() -> int:
    failures: list[tuple[str, str, list[str]]] = []
    checked: list[str] = []

    for script in SCRIPTS:
        if not script.exists():
            print(f"[deploy-deletions] cannot read {script}", file=sys.stderr)
            return 1
        text = script.read_text(encoding="utf-8")
        paths = dict(_ASSIGN.findall(text))
        for var in dict.fromkeys(_RM.findall(text)):
            rel = paths.get(var)
            if rel is None:
                continue  # a path this cannot resolve; see the docstring
            checked.append(rel)
            hits = tracked_under(rel)
            if hits:
                failures.append((script.name, rel, hits))

    if failures:
        print(
            "[deploy-deletions] FAILED — the deploy scripts delete a directory that git tracks, "
            "so every install that runs them keeps a dirty tree forever:\n"
            + "\n".join(
                f"  - {script} removes {rel}/, which still tracks:\n"
                + "\n".join(f"      {h}" for h in hits)
                for script, rel, hits in failures
            )
            + "\n\n  Untrack the file (`git rm --cached`) — the directory is legacy if the deploy\n"
            "  path deletes it. Do NOT teach the script to spare it: that undoes the move the\n"
            "  removal exists for. A dirty tree is what install.sh refuses to update over and\n"
            "  what every apply script checks before it touches anything.",
            file=sys.stderr,
        )
        return 1

    if not checked:
        print(
            "[deploy-deletions] FAILED — resolved no deletion target at all. Either the deploy "
            "scripts changed shape or this check has stopped measuring anything; a gate that "
            "measures nothing must not pass.",
            file=sys.stderr,
        )
        return 1

    print(
        f"[deploy-deletions] OK — {len(checked)} deletion target(s) resolved "
        f"({', '.join(sorted(set(checked)))}), none holds a tracked file."
    )
    print(
        "[deploy-deletions] NOT measured: paths built from more than one variable, the conditions "
        "guarding each removal, and untracked files (the operator's own data)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
