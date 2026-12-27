#!/usr/bin/env python3
"""The consent-expiry warning threshold is ONE number, stated in two languages.

WHY THIS EXISTS. The frontend said `days < 14` and the backend said `days <= 14`, so on the
fourteenth day out a bank connection showed a GREEN pill in the interface while the backend had
already classified the same consent as expiring. One character apart, one day wide, and nothing
could see it: each side was internally consistent and no test read both.

The threshold is now 35 on both sides, and the number itself is a judgement worth stating here
because it is the reason the check matters. Renewing a PSD2 consent means logging in at your bank
and walking a sequence of screens — not a click. Fourteen days is short if someone is away or
misses the message, and when the consent lapses the sync stops and every figure in the app quietly
stops being current. The warning is cheap; missing it is not.

WHAT IT READS. The named constant on each side:

  frontend/src/lib/consent.ts               CONSENT_WARNING_DAYS
  backend/app/services/sync_extractors.py   _CONSENT_WARNING_DAYS

Both are named rather than inline precisely so this check has something to find. A literal in a
comparison would have to be located by parsing the comparison, which breaks the moment someone
writes it the other way round.

THE FRONTEND SITE MOVED OUT OF A COMPONENT (#473), and the reason is the second half of the same
defect this file was written for. The constant lived in `bank-connections.tsx` as the frontend's
one statement of the number — which was true until a SECOND screen wrote the same fact as a bare
literal. The accounts panel compared against 30, so it started warning five days later than the
settings screen and the backend for the same consent. Both screens were internally consistent, and
this check could not see it: it reads the named constant, and a literal in another file is exactly
what it says below it cannot find. A shared module does not make a third copy impossible; it
removes the reason to write one.

WHAT IT CANNOT SEE, so a green run is not read as more than it is:
  - a THIRD place that also decides when to warn. The notification path in `sync_service.py` uses
    its own `days_left <= 3` for a push message, which is a different question (tell them NOW)
    and deliberately not folded in here.
  - whether the comparison OPERATOR matches. Both sides use `<=` today; this checks the number.
    An operator that drifts back to `<` would put the boundary one day apart again, which is the
    original defect — it is caught by the boundary test in the frontend suite, not by this.
  - whether 35 is the right number. That is a product judgement, and it is recorded above so the
    next person changing it knows what it was weighed against.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

SITES = [
    (
        "frontend",
        REPO_ROOT / "frontend/src/lib/consent.ts",
        re.compile(r"\bexport\s+const\s+CONSENT_WARNING_DAYS\s*=\s*(\d+)\s*;"),
    ),
    (
        "backend",
        REPO_ROOT / "backend/app/services/sync_extractors.py",
        re.compile(r"^_CONSENT_WARNING_DAYS\s*=\s*(\d+)\s*$", re.MULTILINE),
    ),
]


def main() -> int:
    found: dict[str, int] = {}
    for side, path, pattern in SITES:
        if not path.exists():
            print(f"[consent-threshold] {side}: {path.relative_to(REPO_ROOT)} is missing")
            return 1
        match = pattern.search(path.read_text(encoding="utf-8"))
        if not match:
            print(
                f"[consent-threshold] {side}: no named threshold in "
                f"{path.relative_to(REPO_ROOT)}.\n"
                "  It has to stay NAMED — an inline literal cannot be found without parsing the\n"
                "  comparison it sits in, and that breaks the moment someone flips the operands."
            )
            return 1
        found[side] = int(match.group(1))

    if len(set(found.values())) != 1:
        print("[consent-threshold] the two sides disagree about when a consent is expiring:")
        for side, value in found.items():
            print(f"  {side}: {value} days")
        print(
            "\nOne number, two languages. When they drift, the interface and the backend say\n"
            "different things about the same bank connection on the days between them — which is\n"
            "exactly what `< 14` against `<= 14` did, one day wide and invisible to both sides."
        )
        return 1

    days = next(iter(found.values()))
    print(f"[consent-threshold] frontend and backend agree: a consent warns at {days} days")
    print(
        "  why 35: renewing a PSD2 consent means logging in at your bank and walking a sequence\n"
        "  of screens. Fourteen was short for someone away or missing the message, and a lapsed\n"
        "  consent stops the sync — after which every figure in the app is quietly stale."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
