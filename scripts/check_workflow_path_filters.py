#!/usr/bin/env python3
"""Workflow path filters must point at paths that exist.

A `paths:` filter naming a file that was moved or never existed silently disables the
workflow for the changes it was meant to gate — CI looks configured but never runs. This
check resolves every push/pull_request path filter in .github/workflows/*.yml against
git ls-files (glob-aware) and fails on dead patterns.

Runs standalone (stdlib only): python3 scripts/check_workflow_path_filters.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Dead filters that are known and tracked, kept here so the check can land while their fix
# belongs to another change. Remove the entry when the fix lands — the check then enforces it.
KNOWN_DEAD: dict[tuple[str, str], str] = {
    # (workflow, pattern): reason. Kept for filters whose fix belongs to another change.
    # Empty: install-test.yml's apply_update.sh filter (C37) was corrected to
    # scripts/apply_update.sh, so every tracked path filter now resolves.
}


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files"], capture_output=True, text=True, check=True
    )
    return out.stdout.splitlines()


def _patterns(workflow_text: str) -> list[str]:
    """Every quoted or bare list item under a `paths:` key (push/pull_request blocks)."""
    patterns: list[str] = []
    in_paths = False
    paths_indent = 0
    for line in workflow_text.splitlines():
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if re.match(r"^paths(-ignore)?:\s*$", stripped):
            in_paths = True
            paths_indent = indent
            continue
        if in_paths:
            if stripped.startswith("- "):
                item = stripped[2:].strip().strip("'\"")
                patterns.append(item)
                continue
            if stripped and indent <= paths_indent:
                in_paths = False
    return patterns


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    # GitHub's filter syntax: `**` crosses directory boundaries, `*` does not.
    parts: list[str] = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "*":
            if pattern[i : i + 2] == "**":
                parts.append(".*")
                i += 2
            else:
                parts.append("[^/]*")
                i += 1
        elif ch == "?":
            parts.append("[^/]")
            i += 1
        else:
            parts.append(re.escape(ch))
            i += 1
    return re.compile("".join(parts) + r"$")


def _matches_any(pattern: str, tracked: list[str]) -> bool:
    compiled = _glob_to_regex(pattern)
    return any(compiled.match(f) for f in tracked)


def main() -> int:
    tracked = _tracked()
    problems: list[str] = []
    for wf in sorted((REPO_ROOT / ".github" / "workflows").glob("*.yml")):
        text = wf.read_text(encoding="utf-8")
        for pattern in _patterns(text):
            if pattern.startswith("!"):
                continue
            if _matches_any(pattern, tracked):
                continue
            key = (wf.name, pattern)
            if key in KNOWN_DEAD:
                print(f"  · {wf.name}: dead filter '{pattern}' (known: {KNOWN_DEAD[key]})")
                continue
            problems.append(f"{wf.name}: paths filter '{pattern}' matches no tracked file")

    if problems:
        print("[workflow-filters] dead path filters (workflow never triggers on them):",
              file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        print("Fix the filter, or add a justified KNOWN_DEAD entry in "
              "scripts/check_workflow_path_filters.py.", file=sys.stderr)
        return 1
    print("[workflow-filters] every workflow path filter matches a tracked file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
