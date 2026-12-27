#!/usr/bin/env python3
"""A translation still corresponds to the English it was made from.

`buildFromSource` fills a locale key only where the existing value is null, and that is deliberate:
it is what stops a machine run from flattening `nl`, which is hand-written native Dutch. The
protection has a cost nobody was paying attention to — once a value exists, no rerun of
`npm run i18n:translate` will ever revisit it, however far the English underneath has moved.

Measured on one instance (#464): four labels on the manual-transaction form were repaired in
`en.json`, and twenty of the twenty-two locales still carried the old wording — German offered
"Rechnung" for an account and "Gegner" for a counterparty. `npm run i18n:check` cannot see this. It
tests key parity and script ranges; a value that is a fluent translation of a sentence nobody says
any more is complete, well-formed, and wrong.

WHAT MAKES IT CHECKABLE is the trail #464 laid: `frontend/src/lib/i18n/source-hashes.json` records,
per key, `sha256(english).slice(0, 12)` at the moment a value was filled. If today's English hashes
to something else, every locale filled from the old text is stale — and this says so by name.

SCOPED TO THE TRAIL, and that scope is the whole design. A key with no entry means "provenance
predates the trail", which is true and is not a finding; asserting anything about those keys would
be inventing a measurement. The trail grows as the translator fills values, so the reach of this
check grows with it — and it prints its own reach every run, because a check that silently covers
64 of 3,197 keys reads as a check that covers the corpus.

WHAT TO DO WHEN IT FIRES. Either the translations are stale — refill them (`npm run i18n:translate`
after nulling those keys) — or the English change was cosmetic and the translations still hold, in
which case the trail entry is what needs updating, deliberately, in the same commit as the English.
There is no allowlist: both answers are a line of work, and neither is a flag.

Run: python3 scripts/check_locale_source_drift.py   (wired as a preflight stage)
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
I18N = REPO / "frontend" / "src" / "lib" / "i18n"
TRAIL = I18N / "source-hashes.json"
SOURCE = I18N / "messages" / "en.json"

# Locales that are filled by hand and are nobody's machine output. Their values are not evidence of
# anything about the English, so they are not counted as stale.
HAND_MAINTAINED = {"nl"}


def value_at(tree: dict, dotted: str):
    """The value at `a.b.c`, or None when the path does not resolve."""
    node = tree
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node if isinstance(node, str) else None


def locales_carrying(key: str) -> list[str]:
    """Which locale files hold a value for this key — the ones a stale source would have reached."""
    out = []
    for path in sorted((I18N / "messages").glob("??.json")):
        if not path.stem.isalpha() or path.stem in {"en"} | HAND_MAINTAINED:
            continue
        try:
            tree = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if value_at(tree, key):
            out.append(path.stem)
    return out


def main() -> int:
    if not TRAIL.exists():
        print(
            f"[locale-drift] no trail at {TRAIL.relative_to(REPO)} — nothing has been recorded yet.\n"
            f"              That is not a pass for the corpus; it is an empty measurement."
        )
        return 0

    trail = json.loads(TRAIL.read_text(encoding="utf-8"))
    entries: dict[str, str] = trail.get("entries") or {}
    english = json.loads(SOURCE.read_text(encoding="utf-8"))

    stale: list[tuple[str, str, list[str]]] = []
    vanished: list[str] = []

    for key, recorded in sorted(entries.items()):
        current = value_at(english, key)
        if current is None:
            vanished.append(key)
            continue
        if hashlib.sha256(current.encode("utf-8")).hexdigest()[:12] != recorded:
            stale.append((key, current, locales_carrying(key)))

    if vanished:
        print(
            f"[locale-drift] {len(vanished)} key(s) on the trail no longer exist in en.json:",
            file=sys.stderr,
        )
        for key in vanished[:20]:
            print(f"  - {key}", file=sys.stderr)
        print(
            "\nA key that was removed leaves its trail entry behind, and every locale keeps the\n"
            "translation of a string the app no longer has. Remove the entry with the key.",
            file=sys.stderr,
        )
        return 1

    if stale:
        print(
            f"[locale-drift] {len(stale)} English string(s) changed after their translations were "
            f"filled:\n",
            file=sys.stderr,
        )
        for key, current, carriers in stale:
            who = ", ".join(carriers) if carriers else "no locale has filled it yet"
            print(f'  - {key}\n      en.json now: "{current[:70]}"\n      carried by: {who}', file=sys.stderr)
        print(
            "\nThose translations are of an English sentence that no longer exists, and no rerun of\n"
            "`npm run i18n:translate` will revisit them — it fills only where a value is null.\n"
            "Either null those keys and refill them, or — if the English change was cosmetic and the\n"
            "translations still hold — update the trail entry in the same commit as the English.",
            file=sys.stderr,
        )
        return 1

    print(
        f"[locale-drift] OK — {len(entries)} key(s) on the trail, all still hashing to today's "
        f"en.json. The trail covers what has been filled since it began ({trail.get('began', '?')}); "
        f"keys with no entry are not measured."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
