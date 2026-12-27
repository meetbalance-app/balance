#!/usr/bin/env python3
"""Every command the docs tell someone to run must exist.

Scans code contexts (fenced blocks + backtick spans) of every tracked *.md file for
`make <target>`, `npm run <script>`, `bash scripts/<file>`, `python|python3 scripts/<file>`
and `python -m scripts.<module>` invocations, and fails if the target does not exist in the
Makefile, frontend/ or landing/ package.json, or the tracked script tree. Catches the
"docs document a command that was renamed/removed" drift class mechanically.

Runs standalone (stdlib only): python3 scripts/check_doc_commands.py
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Bare-name mentions that resolve to a tracked script by basename (the file lives under
# scripts/ but docs legitimately call it by name, e.g. "re-run apply_update.sh").
BASENAME_OK = {"install.sh", "apply_update.sh"}


def _tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files"], capture_output=True, text=True, check=True
    )
    return out.stdout.splitlines()


def _code_contexts(text: str) -> list[str]:
    """Fenced code blocks plus inline backtick spans — commands only count there."""
    contexts: list[str] = []
    fence = re.compile(r"^(?:```|~~~).*?$([\s\S]*?)^(?:```|~~~)\s*$", re.MULTILINE)
    rest = text
    for match in fence.finditer(text):
        contexts.append(match.group(1))
    rest = fence.sub("", text)
    contexts.extend(re.findall(r"`([^`\n]+)`", rest))
    return contexts


def _make_targets() -> set[str]:
    targets: set[str] = set()
    makefile = REPO_ROOT / "Makefile"
    if makefile.exists():
        for line in makefile.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)\s*:(?!=)", line)
            if m:
                targets.add(m.group(1))
    return targets


def _npm_scripts() -> set[str]:
    scripts: set[str] = set()
    for pkg in ("frontend/package.json", "landing/package.json"):
        path = REPO_ROOT / pkg
        if path.exists():
            scripts.update(json.loads(path.read_text(encoding="utf-8")).get("scripts", {}))
    return scripts


def main() -> int:
    tracked = _tracked_files()
    tracked_set = set(tracked)
    basenames = {Path(f).name for f in tracked}
    make_targets = _make_targets()
    npm_scripts = _npm_scripts()

    cmd_res = [
        # make <target>
        (re.compile(r"\bmake\s+([a-z][a-z0-9_.-]*)\b"), "make"),
        # npm run <script>
        (re.compile(r"\bnpm\s+run\s+([A-Za-z0-9:_-]+)"), "npm"),
        # bash scripts/foo.sh   |   python3 scripts/foo.py
        (re.compile(r"\b(?:bash|sh|python3?)\s+((?:backend/)?scripts/[A-Za-z0-9_./-]+)"), "file"),
        # python -m scripts.foo  (run from backend/)
        (re.compile(r"\bpython3?\s+-m\s+(scripts\.[A-Za-z0-9_.]+)"), "module"),
    ]

    problems: list[str] = []
    for md in [f for f in tracked if f.endswith(".md")]:
        text = (REPO_ROOT / md).read_text(encoding="utf-8", errors="replace")
        for context in _code_contexts(text):
            for regex, kind in cmd_res:
                for m in regex.finditer(context):
                    target = m.group(1)
                    ok = False
                    if kind == "make":
                        ok = target in make_targets
                    elif kind == "npm":
                        ok = target in npm_scripts
                    elif kind == "file":
                        ok = (
                            target in tracked_set
                            or f"backend/{target}" in tracked_set
                            or Path(target).name in basenames
                        )
                    elif kind == "module":
                        rel = target.replace(".", "/") + ".py"
                        ok = f"backend/{rel}" in tracked_set
                    if not ok and Path(target).name not in BASENAME_OK:
                        problems.append(f"{md}: `{m.group(0).strip()}` → no such target")

    if problems:
        print("[doc-commands] documented commands that do not resolve:", file=sys.stderr)
        for p in sorted(set(problems)):
            print(f"  - {p}", file=sys.stderr)
        print(
            "Fix the doc (or the renamed target), or extend BASENAME_OK in "
            "scripts/check_doc_commands.py with a justified entry.",
            file=sys.stderr,
        )
        return 1
    print("[doc-commands] every documented command resolves")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
