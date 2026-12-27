#!/usr/bin/env python3
"""Hold the API reference's Scalar bundle to the advisory database (#2175).

ASVS V15.2.1. `backend/scripts/install_scalar_assets.sh` downloads `@scalar/api-reference` at a
fixed version and keeps it only by its hash, and no lockfile holds it, so neither osv-scanner nor
npm audit reads it: an advisory against that version went unnoticed until someone bumped the pin
by hand. This reads the version out of the installer and asks OSV, the database osv-scanner reads,
for advisories against exactly that version of the npm package.

Exit 0: none known. 1: advisories for the pinned version. 2: could not run, which never passes as
clean. Reads api.osv.dev; runs in `.github/workflows/dependency-audit.yml`. Stdlib only.
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INSTALLER = REPO / "backend" / "scripts" / "install_scalar_assets.sh"
PACKAGE = "@scalar/api-reference"
OSV_QUERY = "https://api.osv.dev/v1/query"


class CouldNotRun(Exception):
    """What the audit judges could not be read."""


def pinned(installer: Path) -> str:
    """The one `VERSION=` the installer downloads."""
    found = re.findall(r'^VERSION="([^"]+)"$', installer.read_text(encoding="utf-8"), re.M)
    if len(found) != 1:
        raise CouldNotRun(f"{installer.name} holds {len(found)} VERSION= lines, not one")
    return found[0]


def _query(version: str) -> dict:
    body = json.dumps({"package": {"name": PACKAGE, "ecosystem": "npm"}, "version": version})
    request = urllib.request.Request(
        OSV_QUERY, data=body.encode(), headers={"Content-Type": "application/json"}
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310 — the fixed https OSV address above
                return json.loads(answer.read())
        except OSError:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
    raise AssertionError("unreachable")


def main(*, query: Callable[[str], dict] = _query) -> int:
    try:
        version = pinned(INSTALLER)
        found = sorted(str(vuln["id"]) for vuln in query(version).get("vulns", []))
    except (CouldNotRun, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"✗ the Scalar bundle could not be audited: {exc}")
        return 2
    if found:
        print(f"✗ {PACKAGE} {version}, pinned in {INSTALLER.name}: {', '.join(found)}")
        return 1
    print(f"✓ {PACKAGE} {version}, pinned in {INSTALLER.name}: no known advisory (OSV)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
