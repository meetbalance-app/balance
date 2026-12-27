#!/usr/bin/env python3
"""Backend code nothing calls fails the gate, unless its line in the allowlist says who does (#1560).

WHY THIS EXISTS. Ruff catches an unused import or variable inside one file; nothing caught a
function, a class or a route handler that no other file calls, and the round of #1560 found dozens.
It deleted them; this keeps them from coming back.

WHAT IT RUNS. vulture, pinned, through `uvx` — the way the gate runs markdownlint through `npx`:
a reader of the code is not a dependency of the app, so it is not in `pyproject.toml` or the lock.
It reads `backend/app` at 60 % confidence, with the decorators that register a function with a
framework set aside (FastAPI routes and middleware, pydantic validators, SQLAlchemy listeners).

WHAT FAILS. Every finding at 80 % or more (an unused import, unreachable code), and at 60 % every
unused function, method, class or property, unless `dead_code_allowlist.txt` names it — its file
under `backend/` and its name — with the reason after a `#`. An allowlist line that matches no
finding fails too, so an entry cannot outlive the code it excuses.

WHAT IT CANNOT SEE, printed on every run. Unused variables and attributes at 60 %: in `backend/app`
they are almost all pydantic and SQLAlchemy fields, read by serialisation that vulture cannot follow
(some 660 findings, a handful real). A caller outside `backend/app` — a script, a migration, a test —
is invisible to it, which is why a seam or a script's import is an allowlist line with its reason.
An entry is keyed by file and name, not class: one line excuses every unused definition of that name
in that file (two classes' `from_text`), so a second one a later change leaves behind goes unseen.

Runs standalone (stdlib + uvx): python3 scripts/check_dead_code.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"
ALLOWLIST = Path(__file__).resolve().parent / "dead_code_allowlist.txt"

VULTURE = "vulture==2.16"
#: Decorators that hand a function to a framework, which then calls it by registration.
IGNORE_DECORATORS = (
    "@router.*",
    "@app.*",
    "@field_validator",
    "@model_validator",
    "@model_serializer",
    "@computed_field",
    "@event.listens_for",
)
#: At the 60 % band only these kinds are held; see "what it cannot see" above.
DEFINITION_KINDS = frozenset({"function", "method", "class", "property"})
ALWAYS_FROM = 80

_FINDING = re.compile(r"^(?P<path>[^:]+):(?P<line>\d+): (?P<what>.+?) '(?P<name>[^']+)' \((?P<conf>\d+)% confidence")
_ENTRY = re.compile(r"^(?P<key>\S+:\S+)\s+#\s*(?P<reason>\S.*)$")


def parse_findings(output: str) -> list[dict[str, str]]:
    """vulture's report lines, as path, line, kind, name and confidence."""
    found = []
    for line in output.splitlines():
        m = _FINDING.match(line.strip())
        if m:
            what = m["what"]
            kind = what.removeprefix("unused ") if what.startswith("unused ") else what
            found.append({"path": m["path"], "line": m["line"], "kind": kind, "name": m["name"], "conf": m["conf"]})
    return found


def held(finding: dict[str, str]) -> bool:
    return int(finding["conf"]) >= ALWAYS_FROM or finding["kind"] in DEFINITION_KINDS


def read_allowlist(text: str) -> tuple[dict[str, str], list[str]]:
    """`path:name` -> reason, and every line that is neither a comment nor a valid entry."""
    entries: dict[str, str] = {}
    malformed: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _ENTRY.match(line)
        if m is None or m["key"] in entries:
            malformed.append(raw)
            continue
        entries[m["key"]] = m["reason"]
    return entries, malformed


def judge(findings: list[dict[str, str]], entries: dict[str, str]) -> tuple[list[dict[str, str]], list[str]]:
    """(findings no entry excuses, entries no finding matches)."""
    keyed = {f"{f['path']}:{f['name']}": f for f in findings if held(f)}
    unexcused = [f for key, f in keyed.items() if key not in entries]
    stale = sorted(key for key in entries if key not in keyed)
    return unexcused, stale


def run_vulture() -> str:
    uvx = shutil.which("uvx")
    if uvx is None:
        raise SystemExit("[dead-code] uvx is not on PATH; it ships with uv (docs/rules/config-and-conventions.md)")
    cmd = [uvx, "--quiet", VULTURE, "app", "--min-confidence", "60",
           "--ignore-decorators", ",".join(IGNORE_DECORATORS)]
    # Exit 3 means "found something"; anything else above 0 is vulture failing to run.
    done = subprocess.run(cmd, cwd=BACKEND, capture_output=True, text=True, check=False)
    if done.returncode not in (0, 3):
        raise SystemExit(f"[dead-code] vulture did not run (exit {done.returncode}):\n{done.stderr.strip()}")
    return done.stdout


def main() -> int:
    findings = parse_findings(run_vulture())
    entries, malformed = read_allowlist(ALLOWLIST.read_text(encoding="utf-8"))
    unexcused, stale = judge(findings, entries)
    rel = ALLOWLIST.relative_to(REPO)
    for raw in malformed:
        print(f"[dead-code] {rel}: not `path:name  # reason`, or a second line for one name: {raw.strip()}")
    if unexcused:
        print(f"[dead-code] {len(unexcused)} definition(s) in backend/app nothing calls:")
        for f in unexcused:
            print(f"  - backend/{f['path']}:{f['line']}  {f['kind']} '{f['name']}' ({f['conf']} %)")
        print(f"  Delete it, with the test that only kept it alive — or, when something outside backend/app\n"
              f"  calls it, add `{{path}}:{{name}}  # who calls it` to {rel}.")
    if stale:
        print(f"[dead-code] {len(stale)} line(s) in {rel} excuse nothing vulture reports any more; delete them:")
        for key in stale:
            print(f"  - {key}")
    skipped = sum(1 for f in findings if not held(f))
    print(f"[dead-code] NOT COVERED: {skipped} unused variable/attribute finding(s) at 60 % (fields read by "
          "serialisation); callers outside backend/app; a second unused definition of an allowlisted name in its file.")
    if malformed or unexcused or stale:
        return 1
    print(f"[dead-code] {VULTURE} over backend/app: 0 unexcused, {len(entries)} allowlisted with a reason")
    return 0


if __name__ == "__main__":
    sys.exit(main())
