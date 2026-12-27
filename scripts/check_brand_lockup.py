#!/usr/bin/env python3
"""The two apps proportion the brand lockup the same way, and every caller passes only a size.

WHAT A LOCKUP IS HERE: the mark on the left and the word "balance" on the right, as one object.
Seven of them were measured on the running instances on 11 September 2026 and no two agreed:

    surface                 word   mark ink   gap    mark/word   gap/word
    landing header            23       19,6     9        0,853      0,391
    landing footer            20       17,2     8        0,859      0,400
    landing thanks            22       26,2    10        1,190      0,455
    landing share card        30       34,3    12        1,145      0,400
    app chrome row            30       27,8     7        0,927      0,233
    app phone header          23       26,0    10        1,130      0,435
    app report paper          16       13,0     6        0,813      0,375

HOW THAT HAPPENED, and it is the reason this gate exists rather than a note in a doc. Each site
spelled three numbers of its own, on three separate lines. The chrome row is the clearest case:
its wordmark went from 20 to 30 and its gap stayed at 7 — at 20 that was 0,35 and in the pack, at
30 it is the tightest in the tree. One of two numbers on two lines was changed, which is what
happens to every pair of numbers that has no third thing comparing them.

The owner ruled the landing's header and footer the standard: **mark ink 0.85 of the wordmark's
size, gap 0.45 of it.** Both apps now derive those from one size in a shared component.

THE GAP READ 0.39 FOR A DAY, and the correction is the reason this gate's second half exists at
all. The table above was measured BOX to BOX, and the mark's box was 60 wide around 49 units of
ink, so 5,5 units of nothing rode along on each side of every lockup. The landing header has
therefore always SHOWN 0,4496 of its wordmark and never 0,39 — a number describing a thing nobody
could see. The mark's box is now tight on both axes, so the constant means what it says, and it
was re-based rather than obeyed: tightening the box while keeping 0.39 would have pulled all eight
lockups 0,0596 x the wordmark closer, and the ruling is that the landing does not move.

WHAT THIS CHECKS, AND IT IS TWO THINGS:

  1. `frontend/src/components/ui/brand-lockup.tsx` and `landing/src/Brand.tsx` declare the same two
     ratios. They cannot import from one another — the landing builds separately, with its own
     theme module and no Tailwind — so the numbers are duplicated on purpose, and a duplicated
     number with nothing comparing it is the exact fault above.
  2. No file outside those two puts a mark and a wordmark together by hand. A caller passes a size;
     anything that reaches for the mark AND the word in one place has gone around the component.

WHAT IT CANNOT SEE:

  * **Whether the ratio is the RIGHT one.** It compares two declarations; it has no opinion about
    0.85. That was the owner's call and it is recorded in both docstrings.
  * **A lockup drawn as an image, an SVG of its own, or in the PDF renderer's own markup.** Those
    are outside the two components and outside this reading.
  * **The landing's standalone marks** — a mark with no word beside it is not a lockup, and four
    of them (two buttons, a closing band) legitimately carry their own size.

Run: python3 scripts/check_brand_lockup.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "frontend" / "src" / "components" / "ui" / "brand-lockup.tsx"
LANDING = REPO / "landing" / "src" / "Brand.tsx"

#: The two names both files must declare, and which must agree to the digit.
RATIOS = ("LOCKUP_MARK_RATIO", "LOCKUP_GAP_RATIO")

#: Where a hand-rolled lockup would live. The two components themselves are the exception.
SCAN_ROOTS = (REPO / "frontend" / "src", REPO / "landing" / "src")
EXEMPT = {APP, LANDING}


def declared(source: str, path: Path) -> dict[str, float]:
    out: dict[str, float] = {}
    for name in RATIOS:
        match = re.search(rf"{name}\s*=\s*([0-9]*\.?[0-9]+)", source)
        if not match:
            msg = f"{path.relative_to(REPO)} does not declare {name}"
            raise SystemExit(f"[brand-lockup] {msg}")
        out[name] = float(match.group(1))
    return out


def hand_rolled(path: Path, source: str) -> bool:
    """True when a file draws the mark AND the word itself instead of asking for a lockup.

    The word is matched on the wordmark's own utility/face rather than on the string "balance",
    which appears in prose, in URLs and in a hundred comments.
    """
    draws_mark = bool(re.search(r"<(BrandMark|Mark)\b", source))
    draws_word = ("font-logo" in source) or ("<Wordmark" in source)
    return draws_mark and draws_word


def main() -> int:
    app = declared(APP.read_text(encoding="utf-8"), APP)
    landing = declared(LANDING.read_text(encoding="utf-8"), LANDING)

    findings: list[str] = []
    for name in RATIOS:
        if app[name] != landing[name]:
            findings.append(
                f"  {name}: the app says {app[name]}, the landing says {landing[name]} — "
                f"they are two copies of one decision and have to agree"
            )

    scanned = 0
    for root in SCAN_ROOTS:
        for path in sorted(root.rglob("*.tsx")):
            if path in EXEMPT or path.name.endswith(".test.tsx"):
                continue
            scanned += 1
            if hand_rolled(path, path.read_text(encoding="utf-8")):
                findings.append(
                    f"  {path.relative_to(REPO).as_posix()} draws the mark and the word itself — "
                    f"use the lockup component so the two numbers cannot drift"
                )

    print(
        f"[brand-lockup] mark {app['LOCKUP_MARK_RATIO']} · gap {app['LOCKUP_GAP_RATIO']} "
        f"of the wordmark size, declared in both apps · {scanned} file(s) scanned"
    )
    print("[brand-lockup] NOT MEASURED: whether the ratio is right, a lockup drawn as an image,")
    print("[brand-lockup] or one built in the PDF renderer's own markup. See the docstring.")
    if findings:
        print(f"[brand-lockup] {len(findings)} finding(s):")
        for line in findings:
            print(line)
        return 1
    print("[brand-lockup] OK — one rule, two declarations that agree, and no lockup built by hand.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
