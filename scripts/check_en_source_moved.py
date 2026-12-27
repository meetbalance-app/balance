#!/usr/bin/env python3
"""An English string that MOVED leaves twenty translations of the sentence it replaced.

THE DEFECT THIS EXISTS FOR (#637, measured 2026-08-30). `accountsPanel.balanceHint` was rewritten
in `en.json`. Twenty locales kept a translation of the old sentence. Both i18n gates were green:
`i18n:check` measures key parity and script ranges, and `check_locale_source_drift.py` measures
only the keys on the provenance trail — 626 of 3512 today, because that trail can only grow when a
value is FILLED, and a key that already had a value everywhere before the trail began is never
filled again. The reach is therefore permanent, not a backlog.

WHY THIS FILE INSTEAD OF BACKFILLING THAT TRAIL. Stamping every existing key with today's English
hash would give instant full coverage and assert something nobody measured: that each existing
translation was made from precisely this English. `i18n-translate.mjs` refused that on purpose, and
it was right to.

WHAT THIS ASSERTS INSTEAD, which is true by construction: `en-source-snapshot.json` records what
`en.json` SAID at the moment it was taken. Nothing about translations, nothing about the past. From
that moment on, a key whose English hashes differently has definitely moved underneath every
machine-filled locale — and this says which keys, by name.

SO THE TWO GATES DIVIDE THE CORPUS CLEANLY:
  * a key filled since 2026-08-22       -> the provenance trail measures it against its own source
  * a key present when the snapshot was taken -> this measures whether that source has since moved
  * a key added after the snapshot      -> the trail catches it when the translator fills it

HAND-MAINTAINED LOCALES ARE NOT EVIDENCE. `nl` is written by a person; a stale Dutch sentence is a
person's problem, not a machine's, and counting it here would say something about the machine that
is not true. It is listed as affected but never decides the exit code.

WHEN IT FIRES there are exactly two honest answers, and neither is a flag:
  * the translations are stale — refill them (null the keys, run `npm run i18n:translate`), then
    re-take the snapshot in the same commit;
  * the English change was cosmetic and the translations still hold — re-take the snapshot,
    deliberately, in the same commit as the English.

Run: python3 scripts/check_en_source_moved.py            (wired as a preflight stage)
     python3 scripts/check_en_source_moved.py --write    (re-take the snapshot, deliberately)
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
I18N = REPO / "frontend" / "src" / "lib" / "i18n"
MESSAGES = I18N / "messages"
SOURCE = MESSAGES / "en.json"
SNAPSHOT = I18N / "en-source-snapshot.json"

#: Written by a person in native language; never machine output, so never evidence about one.
HAND_MAINTAINED = {"nl"}
#: The source itself.
SOURCE_LOCALE = "en"


def _flatten(node: object, prefix: str = "") -> dict[str, str]:
    """Every leaf in the message tree, as `a.b.c` -> its string form."""
    out: dict[str, str] = {}
    if isinstance(node, dict):
        for key, value in node.items():
            out.update(_flatten(value, f"{prefix}{key}."))
    elif isinstance(node, list):
        out[prefix[:-1]] = json.dumps(node, ensure_ascii=False)
    else:
        out[prefix[:-1]] = str(node)
    return out


def _hash(text: str) -> str:
    """The same shape the provenance trail uses, so the two files read alike."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


# WHY THIS COUNTS 3512 WHERE `i18n:check` COUNTS 3518, so the six never read as a discrepancy
# nobody explained: one message value is a LIST — `spendPulse.weekdays`, the seven weekday names.
# `i18n:check` counts its elements, this hashes the array whole. Hashing it whole is the stricter
# side: a change to any one weekday moves the hash and is reported, where an element-wise reading
# could pair the wrong index after an insertion.


def _machine_locales() -> list[str]:
    return sorted(
        p.stem
        for p in MESSAGES.glob("*.json")
        if p.stem not in HAND_MAINTAINED and p.stem != SOURCE_LOCALE
    )


def main() -> int:
    with SOURCE.open(encoding="utf-8") as handle:
        today = {k: _hash(v) for k, v in _flatten(json.load(handle)).items()}

    if "--write" in sys.argv:
        payload = {
            "_note": (
                "What en.json SAID when this was taken. Not a claim that any translation was "
                "correct then — see scripts/check_en_source_moved.py. Re-take it in the same "
                "commit as the English change it accompanies."
            ),
            "hashes": dict(sorted(today.items())),
        }
        SNAPSHOT.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"[en-moved] snapshot re-taken over {len(today)} key(s).")
        return 0

    if not SNAPSHOT.exists():
        print(f"[en-moved] FAILED — {SNAPSHOT.relative_to(REPO)} is missing.")
        print("    Take it: python3 scripts/check_en_source_moved.py --write")
        return 1

    with SNAPSHOT.open(encoding="utf-8") as handle:
        recorded = json.load(handle).get("hashes", {})

    moved = sorted(k for k, h in recorded.items() if k in today and today[k] != h)
    gone = sorted(k for k in recorded if k not in today)
    fresh = sorted(k for k in today if k not in recorded)

    print(
        f"[en-moved] {len(recorded)} key(s) in the snapshot, {len(today)} in en.json; "
        f"{len(moved)} moved, {len(fresh)} new since it was taken, {len(gone)} removed."
    )
    print(
        "[en-moved] NOT MEASURED: whether a translation was ever right — only whether the English "
        "under it has changed since this snapshot. A key added since is measured by the provenance "
        f"trail instead, once filled. Hand-maintained locales ({', '.join(sorted(HAND_MAINTAINED))}) "
        "are a person's work and are never counted as evidence here."
    )

    if not moved:
        print("[en-moved] OK")
        return 0

    locales = _machine_locales()
    print(f"[en-moved] FAILED — the English moved under {len(locales)} machine-filled locale(s):")
    for key in moved[:25]:
        print(f"  - {key}")
    if len(moved) > 25:
        print(f"  … and {len(moved) - 25} more")
    print(
        "    Either the translations are stale — null those keys and run "
        "`npm run i18n:translate` — or the change was cosmetic and they still hold. Either way, "
        "re-take the snapshot in the SAME commit: python3 scripts/check_en_source_moved.py --write"
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
