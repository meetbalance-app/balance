#!/usr/bin/env python3
"""Every file the web app manifest advertises is a file this repo ships.

WHY THIS EXISTS. `frontend/public/manifest.webmanifest` listed two screenshots,
``/screenshots/dashboard.png`` and ``/screenshots/mobile.png``, against a directory that has never
existed in this repository's history — not deleted, never created. A browser reading the manifest
asks for both, gets two 404s, and drops the richer install prompt without saying so anywhere a
person would look. Nothing failed; the feature simply was not there, quietly, for as long as the
file has existed.

WHY A CHECK AND NOT JUST THE REPAIR. Removing two lines fixes today. The manifest names eight paths
in three places (`icons`, `screenshots`, and an `icons` list inside each `shortcuts` entry), and a
renamed or dropped icon fails exactly the same way: silently, in a surface no test opens. This
asserts the whole set instead of the two that happened to be wrong.

WHAT IT DOES NOT CHECK: that a file is a valid image, or that its bytes match the `sizes` it
declares. A path that resolves is the claim being made here.

Run: python3 scripts/check_manifest_assets.py   (wired as a preflight stage)
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "frontend" / "public" / "manifest.webmanifest"
PUBLIC = ROOT / "frontend" / "public"


def advertised(doc: dict) -> list[tuple[str, str]]:
    """Every (where, src) the manifest names, including the icons nested in shortcuts."""
    found: list[tuple[str, str]] = []
    for key in ("icons", "screenshots"):
        for entry in doc.get(key, []):
            if isinstance(entry, dict) and "src" in entry:
                found.append((key, entry["src"]))
    for i, entry in enumerate(doc.get("shortcuts", [])):
        name = entry.get("short_name") or entry.get("name") or str(i)
        for icon in entry.get("icons", []):
            if "src" in icon:
                found.append((f"shortcuts[{name}].icons", icon["src"]))
    return found


def main() -> int:
    if not MANIFEST.is_file():
        print(f"[manifest] {MANIFEST.relative_to(ROOT)} not found", file=sys.stderr)
        return 1
    try:
        doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"[manifest] {MANIFEST.relative_to(ROOT)} is not valid JSON: {exc}", file=sys.stderr)
        return 1

    paths = advertised(doc)
    if not paths:
        print("[manifest] the manifest advertises no files at all — nothing to check", file=sys.stderr)
        return 1

    missing = []
    for where, src in paths:
        # Only same-origin absolute paths are ours to ship; an external URL is someone else's.
        if not src.startswith("/"):
            continue
        if not (PUBLIC / src.lstrip("/")).is_file():
            missing.append((where, src))

    if missing:
        print(
            f"[manifest] {len(missing)} of {len(paths)} advertised file(s) do not exist under "
            f"frontend/public — a browser asks for each and gets a 404:",
            file=sys.stderr,
        )
        for where, src in missing:
            print(f"  - {where}: {src}", file=sys.stderr)
        print(
            "\nEither ship the file at that path, or take the entry out of the manifest. An entry "
            "that names nothing is not a smaller feature, it is a broken request.",
            file=sys.stderr,
        )
        return 1

    print(f"[manifest] {len(paths)} advertised file(s) — every one of them exists.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
