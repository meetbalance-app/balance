#!/usr/bin/env python3
"""No clock but the installation's: a new Amsterdam literal, or a zone built from a literal, fails (#1799).

WHAT THIS IS FOR. The installation's timezone is a setting (`INSTALLATION_TIMEZONE`); every date,
month and scheduled job reads it through `app/core/timezone.local_tz()`, and the browser through
`frontend/src/lib/installation-region.ts`. The code assumed Europe/Amsterdam in 29 places before
that, and the one that cost the most was a constant: `LOCAL_TZ = ZoneInfo("Europe/Amsterdam")`,
imported everywhere and moved by nothing. A new `"Europe/Amsterdam"` written into a module is how
the next such place arrives, so this refuses it.

WHAT IT CHECKS, in the code the app runs (backend/app, backend/scripts, frontend/src,
frontend/lib, frontend/scripts, frontend/server.mjs, landing/src, scripts):

    a quoted "Europe/Amsterdam"            anywhere outside the tests and the places listed below
    ZoneInfo("<any literal zone>")        in the backend, where the zone is the setting's

The places listed below are the setting's default and its copy for the browser's first paint;
each carries its reason. What stays on Amsterdam's (or another fixed) clock on purpose without a
literal — the ECB's publication clock, the systemd timers, the tests — is the documented list in
docs/rules/backend-architecture.md, "What stays fixed on purpose (#1799)".

WHAT IT CANNOT SEE: a zone spelled any other way (built from pieces, read from a file), a comment
that describes Amsterdam (text is allowed; only a string literal is code), and an assumption that
has no zone in it at all — `datetime.now()` on the host's clock. Those are the documented list's.

Runs standalone (stdlib only):
    python3 scripts/check_fixed_zone.py            # the gate
    python3 scripts/check_fixed_zone.py --list     # every literal found and why it may stay
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

SCANNED = (
    "backend/app/",
    "backend/scripts/",
    "frontend/src/",
    "frontend/lib/",
    "frontend/scripts/",
    "frontend/server.mjs",
    "landing/src/",
    "scripts/",
)
SUFFIXES = (".py", ".ts", ".tsx", ".mjs", ".js")

#: Where the literal may stand, and why. Keep the reason: a place without one is a place nobody can
#: say is still needed.
ALLOWED: dict[str, str] = {
    "backend/app/core/config.py": "the setting's default: an installation that never chose reads "
    "Europe/Amsterdam, which is what it always assumed",
    "frontend/src/lib/installation-region.ts": "the browser's copy of that default, for the first "
    "paint before the backend's answer arrives",
    "scripts/check_fixed_zone.py": "this gate, which names what it looks for",
}

AMSTERDAM = re.compile(r"""["'`]Europe/Amsterdam["'`]""")
LITERAL_ZONE = re.compile(r"""\bZoneInfo\(\s*[rbuf]*["']""")


def _is_test(path: str) -> bool:
    return (
        path.startswith(("backend/tests/", "frontend/e2e/", "frontend/src/test/"))
        or re.search(r"\.test\.(?:ts|tsx|mjs|js)$", path) is not None
        or "/__tests__/" in path
        or path.startswith("scripts/tests/")
        or Path(path).name.startswith("test_")
    )


def _files() -> list[str]:
    """Tracked and new (untracked, not ignored) files: a literal in a file not yet added counts."""
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    return sorted(
        {
            p
            for p in out
            if p.endswith(SUFFIXES)
            and any(p == s or p.startswith(s) for s in SCANNED)
            and not _is_test(p)
            and (REPO_ROOT / p).is_file()
        }
    )


def findings() -> tuple[list[str], list[str]]:
    """(refused, allowed): `path:line: text` for every literal, split by the list above."""
    refused: list[str] = []
    allowed: list[str] = []
    for path in _files():
        text = (REPO_ROOT / path).read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            hit = AMSTERDAM.search(line) or (
                path.startswith("backend/") and LITERAL_ZONE.search(line)
            )
            if not hit:
                continue
            where = f"{path}:{number}: {line.strip()}"
            (allowed if path in ALLOWED else refused).append(where)
    return refused, allowed


def main(argv: list[str]) -> int:
    refused, allowed = findings()
    if "--list" in argv:
        for where in allowed:
            print(f"allowed  {where}\n         because {ALLOWED[where.split(':', 1)[0]]}")
        for where in refused:
            print(f"REFUSED  {where}")
    if refused:
        print(
            "check_fixed_zone: a fixed timezone in code — read the installation's instead "
            "(backend: app.core.timezone.local_tz(); frontend: lib/installation-region):"
        )
        for where in refused:
            print(f"  {where}")
        print(
            "If a place must stay on a fixed clock on purpose, add it to ALLOWED here with its "
            "reason and to docs/rules/backend-architecture.md, 'What stays fixed on purpose'."
        )
        return 1
    print(f"check_fixed_zone: OK — {len(allowed)} listed place(s), no other fixed zone in code.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
