#!/usr/bin/env python3
"""The capability gate can fail, and does not cry wolf on the shapes `docs/help` actually uses.

HALF THESE CASES ARE ABOUT NOT FIRING, and that half exists because the reading this gate performs
was WRONG before the gate was written. On 10 September 2026 a hand-rolled version of it reported
"seven capabilities absent from the help" and every one of the seven was a false positive: the
search was for a paraphrase rather than for the label the app shows, and where it did use the real
label, `docs/help` had wrapped it across a line break with markdown emphasis around it — the corpus
holds `**What went\\nout last month**` and the search asked for `What went out last month`.

A gate that names correct documentation is worse than no gate: it manufactures work, and its reader
learns to skip it. So the wrapped-label case and the case-difference case are both here, and both
demand SILENCE.

Run: python3 scripts/test_help_capabilities.py
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from check_help_capabilities import findings, flatten  # noqa: E402

FAILED: list[str] = []


def case(name: str, corpus: str, labels: dict, *, expect: int) -> None:
    """One reading over a throwaway corpus; `expect` is how many findings it must produce."""
    got = findings(flatten(corpus), "kind", sorted(labels), labels)
    if len(got) != expect:
        FAILED.append(f"{name}: expected {expect} finding(s), got {len(got)} — {got}")
        print(f"  FAIL  {name}")
    else:
        print(f"  ok    {name}")


case(
    "a label written plainly in a sentence is found",
    "Set a **weekly** target and the envelope asks for it every week.",
    {"weekly": "weekly"},
    expect=0,
)

case(
    "a label WRAPPED across a line break is still found — the defect this gate nearly shipped",
    "The menu offers **To their target** and **What went\nout last month**, each with its figure.",
    {"spentLastMonth": "What went out last month"},
    expect=0,
)

case(
    "emphasis inside the label does not hide it",
    "Press **Take back what is over target** to undo the overfunding.",
    {"reduceOverfunding": "Take back what is over target"},
    expect=0,
)

case(
    "the corpus may differ in case — help prose sentence-cases what the button shouts",
    "Choosing average spent looks at what actually went out.",
    {"averageSpent": "Average spent"},
    expect=0,
)

case(
    "a definition in the glossary counts, because the glossary is part of the help",
    "### Yearly set aside {#g-yearly-set-aside}\n\nPut an amount away every year.",
    {"yearlySetAside": "yearly set aside"},
    expect=0,
)

case(
    "a capability the help never names IS reported",
    "The board has envelopes, targets and a pool. Nothing else is said here.",
    {"weeklyRefill": "weekly top up"},
    expect=1,
)

case(
    "a capability with no label at all is reported too — the other half of the same question",
    "Everything about envelopes is on this page.",
    {"mysteryKind": ""},
    expect=1,
)

case(
    "two absent capabilities are two findings, not one",
    "A page that explains nothing in particular.",
    {"weeklyRefill": "weekly top up", "yearlySetAside": "yearly set aside"},
    expect=2,
)

if FAILED:
    print(f"\n[test-help-capabilities] {len(FAILED)} case(s) failed:")
    for line in FAILED:
        print(f"  {line}")
    sys.exit(1)

print("\n[test-help-capabilities] OK — the gate fires on an undocumented capability and stays")
print("[test-help-capabilities] quiet on a wrapped, emphasised or sentence-cased label.")
