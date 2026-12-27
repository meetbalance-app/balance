#!/usr/bin/env python3
"""The install one-liner is ONE command, wherever it is written.

The landing shows it (``COMMAND`` in landing/src/page/Install.tsx); README.md, the self-hosting docs
and the incident log tell the same reader the same thing. On 2026-09-04 the landing said
``wget -qO- … | bash`` while five docs still said ``curl -fsSL … | bash``: one command on six
places drifts the moment one of them moves, and the reader who copies from the docs and the one
who copies from the site then run different things.

WHAT THIS CHECKS. The canonical form is read from App.tsx — the site is what most readers see, so
it is the source and the docs follow it. Every tracked text file is scanned; a line that pipes the
public installer's URL into a shell must contain the canonical command verbatim. A mention of the
URL without a pipe — a link, a ``diff <(curl …)`` probe, a path — is not the one-liner and is left
alone. Fewer than two one-liners found is a failure too: the pattern stopped matching, not the
drift stopped happening. This file describes the pattern it scans for, so it skips itself.

WHAT IT DOES NOT COVER: what meetbalance.app actually serves (scripts/smoke_public.sh), and a
one-liner that appends arguments (``| bash -s -- …``) is judged on the command before them.

Runs standalone (stdlib only): python3 scripts/check_install_oneliner.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE = REPO_ROOT / "landing" / "src" / "page" / "Install.tsx"
TEXT_SUFFIXES = {".md", ".sh", ".py", ".ts", ".tsx", ".mjs", ".js", ".yml", ".yaml", ".txt", ".html"}
# Point-in-time records quote what was run at the time; a built tree is not a source.
SKIP_PREFIXES = ("docs/records/", "landing/dist/")

ONE_LINER = re.compile(r"meetbalance\.app/install\.sh[^\n]*\|\s*(?:bash|sh)\b")


def canonical() -> str:
    text = SOURCE.read_text(encoding="utf-8")
    match = re.search(r"COMMAND = '([^']+)'", text)
    if not match:
        print(f"[install-oneliner] COMMAND not found in {SOURCE.relative_to(REPO_ROOT)} — nothing to compare against")
        sys.exit(1)
    return match.group(1)


def tracked_text_files() -> list[Path]:
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files"], capture_output=True, text=True, check=True
    )
    files = []
    own = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()
    for rel in out.stdout.splitlines():
        if rel == own or rel.startswith(SKIP_PREFIXES) or Path(rel).suffix not in TEXT_SUFFIXES:
            continue
        path = REPO_ROOT / rel
        if path.is_file():
            files.append(path)
    return files


def main() -> int:
    command = canonical()
    findings: list[str] = []
    sites = 0
    for path in tracked_text_files():
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(lines, 1):
            if not ONE_LINER.search(line):
                continue
            sites += 1
            if command not in line:
                findings.append(f"{path.relative_to(REPO_ROOT)}:{number}: {line.strip()}")
    if sites < 2:
        findings.append(f"only {sites} one-liner(s) found in the tree — the pattern no longer matches what the docs write")
    if findings:
        print(f"[install-oneliner] {len(findings)} place(s) that do not write the landing's command `{command}`:")
        for finding in findings:
            print(f"  - {finding}")
        print("Change the docs to the landing's form, or change COMMAND in landing/src/page/Install.tsx and the docs together.")
        return 1
    print(f"[install-oneliner] {sites} one-liner(s) across the tree, all `{command}`.")
    print("  NIET GEMETEN: what meetbalance.app serves — that is scripts/smoke_public.sh.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
