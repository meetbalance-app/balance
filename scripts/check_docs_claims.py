#!/usr/bin/env python3
"""Small mechanical doc-claim asserts.

Two cheap equalities that have drifted before and are trivially checkable:

- every `ADR-NNNN` referenced anywhere in tracked markdown exists as a heading in
  docs/decisions.md (reference integrity for the append-only ADR log);
- the language count README claims (badge + prose "N languages") equals the number of
  locale files in frontend/src/lib/i18n/messages — the `xx.json` ones, not every file there.

Runs standalone (stdlib only): python3 scripts/check_docs_claims.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _tracked_md() -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "*.md"],
        capture_output=True, text=True, check=True,
    )
    return out.stdout.splitlines()


def main() -> int:
    problems: list[str] = []

    # ADR reference integrity.
    decisions = (REPO_ROOT / "docs" / "decisions.md").read_text(encoding="utf-8")
    defined = set(re.findall(r"^#+\s.*\b(ADR-\d{4})\b", decisions, re.MULTILINE))
    for md in _tracked_md():
        text = (REPO_ROOT / md).read_text(encoding="utf-8", errors="replace")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for ref in re.findall(r"\bADR-\d{4}\b", line):
                if ref not in defined:
                    problems.append(
                        f"{md}:{line_no}: {ref} is referenced but has no heading in "
                        "docs/decisions.md"
                    )

    # README language count vs the locale files on disk.
    # `[a-z][a-z].json` and NOT `*.json`. The provenance trail #464 added briefly lived in that
    # directory, and a bare glob counted it as a 23rd language — so this gate reported README as
    # wrong about a number README had right. It was the second reader fooled the same way on the
    # same day, which is what moved the trail out of `messages/` entirely. The narrow glob stays
    # anyway: it costs nothing and covers whatever else lands there.
    locales = len(
        [p for p in (REPO_ROOT / "frontend/src/lib/i18n/messages").glob("??.json") if p.stem.isalpha()]
    )
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for claim in re.findall(r"Languages-(\d+)-", readme) + re.findall(
        r"(\d+)\s+languages", readme
    ):
        if int(claim) != locales:
            problems.append(
                f"README.md claims {claim} languages but "
                f"frontend/src/lib/i18n/messages has {locales} locale files"
            )

    if problems:
        print("[docs-claims] mechanical doc claims out of sync:", file=sys.stderr)
        for p in sorted(set(problems)):
            print(f"  - {p}", file=sys.stderr)
        return 1
    print(f"[docs-claims] ADR references intact; language count {locales} consistent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
