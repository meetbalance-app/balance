#!/usr/bin/env python3
"""Name the PDF renderer's Chromium and hold it to the fix time for dependencies (#2097).

ASVS V15.2.1. The renderer drives the Chromium that Playwright downloads: the `browsers.json` of
`playwright-core` names the build, and `frontend/package-lock.json` pins that package by version and
hash. osv-scanner and npm audit judge the package, and no advisory database lists a Chromium build,
so no audit read it. This one reads the build out of the locked package itself (the tarball the
lockfile names, refused unless its hash is the lockfile's), prints it, and applies the rule of
`docs/rules/security.md`: a critical or high flaw is fixed on main within 30 days. Chrome ships its
security fixes in its releases, and a Playwright release is how they reach this Chromium, so the
audit fails once a newer stable `playwright-core` has been out for more than 30 days.

Exit 0: named, inside the fix time. 1: past it. 2: could not run, which never passes as clean.
Reads the npm registry; runs in `.github/workflows/dependency-audit.yml`. Stdlib only.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import sys
import tarfile
import time
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LOCKFILE = REPO / "frontend" / "package-lock.json"
PACKAGE = "playwright-core"
REGISTRY = "https://registry.npmjs.org/"
PACKAGE_URL = REGISTRY + PACKAGE
FIX_TIME = timedelta(days=30)


class CouldNotRun(Exception):
    """What the audit judges could not be read."""


def _fetch(url: str) -> bytes:
    if not url.startswith(REGISTRY):
        raise CouldNotRun(f"{url} is not on the npm registry")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=120) as answer:  # noqa: S310 — https registry only, checked above
                return answer.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
    raise AssertionError("unreachable")


def locked(lockfile: Path) -> tuple[str, str, str]:
    """The version of `playwright-core` the lockfile pins, the tarball's URL and its integrity."""
    packages = json.loads(lockfile.read_text(encoding="utf-8")).get("packages", {})
    entry = packages.get(f"node_modules/{PACKAGE}") or {}
    if not all(entry.get(key) for key in ("version", "resolved", "integrity")):
        raise CouldNotRun(f"{lockfile.name} pins no {PACKAGE} with a version, a URL and a hash")
    if not entry["resolved"].startswith(REGISTRY):
        raise CouldNotRun(f"{lockfile.name} takes {PACKAGE} from {entry['resolved']}, not the registry")
    return entry["version"], entry["resolved"], entry["integrity"]


def chromium(tarball: bytes, integrity: str) -> str:
    """The Chromium build the package's `browsers.json` names, once the bytes are the pinned ones."""
    algorithm, _, digest = integrity.partition("-")
    if algorithm != "sha512" or base64.b64encode(hashlib.sha512(tarball).digest()).decode() != digest:
        raise CouldNotRun(f"the {PACKAGE} tarball is not the one the lockfile pins (integrity)")
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
        member = tar.extractfile("package/browsers.json")
        if member is None:
            raise CouldNotRun(f"{PACKAGE} holds no browsers.json")
        browsers = json.loads(member.read())["browsers"]
    for browser in browsers:
        if browser.get("name") == "chromium" and browser.get("browserVersion"):
            return str(browser["browserVersion"])
    raise CouldNotRun(f"{PACKAGE}'s browsers.json names no Chromium")


def _stable(version: str) -> tuple[int, ...] | None:
    parts = version.split(".")
    return tuple(int(p) for p in parts) if len(parts) == 3 and all(p.isdigit() for p in parts) else None


def first_newer(document: dict, current: str) -> tuple[str, datetime] | None:
    """The first stable release newer than `current` that the registry still lists, and its date."""
    floor = _stable(current)
    if floor is None:
        raise CouldNotRun(f"the locked {PACKAGE} {current} is not a stable release")
    newer = [
        (datetime.fromisoformat(stamp.replace("Z", "+00:00")), version)
        for version, stamp in document["time"].items()
        if version in document["versions"] and (_stable(version) or ()) > floor
    ]
    if not newer:
        return None
    released, version = min(newer)
    return version, released


def main(*, fetch: Callable[[str], bytes] = _fetch, now: datetime | None = None) -> int:
    try:
        version, url, integrity = locked(LOCKFILE)
        build = chromium(fetch(url), integrity)
        newer = first_newer(json.loads(fetch(PACKAGE_URL)), version)
    except (CouldNotRun, OSError, ValueError, KeyError, TypeError, tarfile.TarError) as exc:
        print(f"✗ the PDF renderer's Chromium could not be audited: {exc}")
        return 2
    print(f"PDF renderer: Chromium {build}, from {PACKAGE} {version} (frontend/package-lock.json)")
    if newer is None:
        print(f"✓ {PACKAGE} {version} is the newest stable release")
        return 0
    newer_version, released = newer
    age = (now or datetime.now(UTC)) - released
    if age > FIX_TIME:
        print(
            f"✗ {PACKAGE} {newer_version} has been out {age.days} days: Chromium {build} is past the "
            f"{FIX_TIME.days}-day fix time. Update playwright in frontend/ (docs/rules/security.md)."
        )
        return 1
    print(f"✓ {PACKAGE} {newer_version} has been out {age.days} days, inside the {FIX_TIME.days}-day fix time")
    return 0


if __name__ == "__main__":
    sys.exit(main())
