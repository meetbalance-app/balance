#!/usr/bin/env python3
"""Every frontend file that COMPUTES on a money field is named in the STOP guard.

WHY THIS EXISTS. Every rule of `guard_protected_paths.py` but the one this script feeds points at
the backend or at deploy. That is deliberate: the heavy arithmetic lives in the backend and is
guarded there. But the frontend turned out not to be pure presentation: files do arithmetic on
`amount`, `total`, `monthly_equivalent`, `safe_to_spend`, `current_value` and the other money
fields below, in lines that sum, divide and filter. How many files and lines, every run prints;
a number written here is the first thing to go stale (#1995).

Those lines sat outside all three mechanisms at once. Outside the guard, which was
backend-only. Outside the design gates, which check how a number LOOKS — its sign, its digit
widths, its typeface — and never which number it is. And outside the backend's own traced-figure
reconciliation, which ends at the API boundary. A sum that changes there changes silently.

The guard names those files in a generated block. This script is what stops that list from
ageing: a list maintained by hand goes stale the first time someone adds one more, and a stale
guard is worse than none, because it reads as coverage.

WHAT IT DOES. Recomputes the set from source and compares it with the guard's own list, in both
directions:

  - a file that computes and is NOT guarded  -> the list has aged, add it
  - a file guarded that no longer computes   -> the list has aged the other way, and saying so is
    what keeps it from growing into a list nobody trusts

THE `.ts` MODULES TOO (#2986). The scan read `*.tsx` only, so a sum split out of a component into
a module of its own (`spend-pulse-window.ts`) left the scan, and the guard held it only because it
was listed by hand. A computing `.ts` file now must be named in the guard as well: in the
generated block, or in the hand-kept part of the same rule after it, which this reads too. The
hand-kept part is for files the scan cannot see, so only the generated block is held to "no longer
computes".

WHAT IT CANNOT SEE, so a green run is not read as more than it is:
  - arithmetic on a money value held in a variable whose name is not a money field
    (`const t = row.amount; ... t * 2` reads as arithmetic on `t`)
  - a computation in a module the scan reads as no money: it reads every `*.tsx` and `*.ts` under
    `frontend/src` but the tests and the `.d.ts` declarations, so a sum moved into a hook or a
    `lib/` module stays in sight only while it still names a money field
  - the backend, which has its own guard rules and its own traces
  - whether the arithmetic is CORRECT. This is about which files are watched, not about what
    they compute — no static check can tell a right sum from a wrong one.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GUARD = REPO_ROOT / ".claude/hooks/guard_protected_paths.py"
FRONTEND_SRC = REPO_ROOT / "frontend/src"

# A line that does arithmetic AND touches a money field. Both halves are required: `reduce(` on
# its own is any list, and `.amount` on its own is a render.
ARITH = re.compile(
    r"(?:reduce\(|\.map\([^)]*[-+*/]|[-+*/]=\s*\w+\.(?:amount|total|balance|value)"
    r"|\)\s*[-+*/]\s*\w+\.(?:amount|total)"
    # `sumToEur(` IS the arithmetic. It was missing, and the miss was not visible: this check
    # reported "all guarded" while four files that add money together sat outside the guard —
    # including the accounts panel's own totals. A named aggregation helper has to be as visible
    # here as the `reduce(` it replaced, or moving a sum into a helper silently removes the file
    # from the list. Same shape as the `measuredBalance(` miss one field over.
    r"|sumToEur\("
    # The money core's own arithmetic (#1850): a sum in minor units is still a sum of money, and a
    # file that moved its `reduce(` onto it must stay on the list it was on.
    r"|\b(?:addMinor|subMinor|sumMinor|sumAmounts|allocateMinor|divideMinor)\()"
)
MINOR = re.compile(r"\b(?:addMinor|subMinor|sumMinor|sumAmounts|allocateMinor|divideMinor)\(")
FIELDS = re.compile(
    r"\.(?:amount|total|balance|monthly_equivalent|safe_to_spend|net_worth|current_value)\b"
    # `measuredBalance(account)` IS a money-field read — it exists to return the balance as a
    # figure, or NaN when nobody measured it (#412). Routing a sum through it removed the literal
    # `.balance` from the line and quietly took the file out of this guard, which is the opposite
    # of what the helper is for. A named accessor has to be as visible here as the field it wraps.
    r"|\bmeasuredBalance\("
    # `toNumber(row[key])` IS a money-field read, and it was the single largest hole in this
    # check. The report builder reads every figure by BRACKET — `row[metricKey]` — so the file
    # holding nearly all of the printed report's money arithmetic (the named remainder, the KPI
    # sums, the sankey hub, the omitted-rows totals) was structurally invisible here: there is no
    # `.amount` on any of those lines and there never will be. A guard that can only see a literal
    # field name does not watch the money it is aimed at.
    r"|\btoNumber\("
    # THE ENVELOPE BOARD'S OWN FIELDS (#1255, 20 September 2026). The Budgets card was rewritten to
    # sum the board's rows — `spent_amount`, `available_amount`, `opening_balance + budgeted_amount`
    # — and this check reported it as a file that "no longer computes" and asked for it to be taken
    # OUT of the guard, while it added money on five lines. The same blindness had hidden the
    # board's own totals all along: the budgets list folds budgeted/spent/available per group and
    # the budgets screen sums the opening balances, and neither was in the list. The row's money
    # fields have to be as visible here as the breakdown's `.amount` and `.total`.
    r"|\.(?:spent_amount|available_amount|budgeted_amount|opening_balance|refunded_amount"
    r"|own_spent_gross|spent_gross|total_spent|total_available|total_budgeted|ready_to_assign)\b"
    # The server's totals the screens read since #1850 (`/assets/summary`, `/investments/summary`,
    # `SafeToSpend`, an item's `value_base`): a sum over them is money arithmetic too.
    r"|\.(?:total_assets|total_liabilities|priced_value|cost|value_base|buffer|upcoming_bills"
    r"|investments_total|total_base)\b"
)

# The marker the guard puts around its generated list, so this script reads exactly what the
# guard enforces rather than a second copy of the same idea.
BEGIN = "# BEGIN frontend-money (generated — scripts/check_frontend_money_guard.py)"
END = "# END frontend-money"


# How many consecutive lines are read as one expression. ONE LINE WAS NOT ENOUGH, and the way
# that surfaced is worth keeping: a money sum was rewritten to fold through a helper, the line grew
# past prettier's width, prettier split it — and the arithmetic (`reduce(`) landed on one line
# while the money field landed on another. The file still computed money; this check simply
# stopped seeing it, and reported it as a file to REMOVE from the guard. A formatter must not be
# able to take a file out of a money guard.
#
# Three lines covers prettier's usual split (call, argument, closer) without widening to the whole
# file, which would match a `.amount` in a comment against a `reduce(` fifty lines away.
_WINDOW = 3


def computing_files(only: re.Pattern[str] | None = None) -> dict[str, int]:
    """Repo-relative POSIX path -> how many expressions in it compute on a money field.

    Counted over a sliding window (see ``_WINDOW``) and anchored on the line carrying the
    arithmetic, so one expression split across lines counts once rather than three times.
    ``only`` counts just the lines it also matches (``MINOR``: the sums in minor units).
    """
    found: dict[str, int] = {}
    for path in sorted([*FRONTEND_SRC.rglob("*.tsx"), *FRONTEND_SRC.rglob("*.ts")]):
        if ".test." in path.name or path.name.endswith(".d.ts"):
            continue
        lines = path.read_text(encoding="utf-8").split("\n")
        n = 0
        for i, line in enumerate(lines):
            if not ARITH.search(line) or (only is not None and not only.search(line)):
                continue
            window = "\n".join(lines[i : i + _WINDOW])
            if FIELDS.search(window):
                n += 1
        if n:
            found[path.relative_to(REPO_ROOT).as_posix()] = n
    return found


# Where the frontend-money rule's list closes, after the hand-kept entries that follow END.
RULE_END = ']) + ")$")),'


def _rule(text: str) -> tuple[str, str]:
    """(the generated block, the hand-kept part of the same rule after it)."""
    if BEGIN not in text or END not in text:
        raise SystemExit(
            f"[frontend-money-guard] {GUARD.name} has no generated block.\n"
            "  The guard and this check are two halves of one mechanism; without the markers\n"
            "  this script would be comparing against nothing and would pass by default."
        )
    block, rest = text.split(BEGIN, 1)[1].split(END, 1)
    if RULE_END not in rest:
        raise SystemExit(
            f"[frontend-money-guard] {GUARD.name}: the frontend-money rule does not close after "
            "its generated block.\n  Without its end this script cannot tell the hand-kept "
            "entries from the next rule's."
        )
    return block, rest.split(RULE_END, 1)[0]


def guarded_files() -> list[str]:
    """The generated block: what the scan put there and must still find computing."""
    return re.findall(r'"(frontend/[^"]+)"', _rule(GUARD.read_text(encoding="utf-8"))[0])


def listed_files() -> list[str]:
    """Every file the frontend-money rule names: the generated block and the hand-kept part."""
    block, by_hand = _rule(GUARD.read_text(encoding="utf-8"))
    return re.findall(r'"(frontend/[^"]+)"', block + by_hand)


def main() -> int:
    computes = computing_files()
    guarded = set(guarded_files())

    # A computing file listed by hand is guarded; only the generated block can go stale.
    missing = sorted(set(computes) - set(listed_files()))
    stale = sorted(guarded - set(computes))

    if missing:
        print(f"[frontend-money-guard] {len(missing)} file(s) compute on money and are NOT guarded:")
        for path in missing:
            print(f"  - {path}  ({computes[path]} line(s))")
        print(
            "\nAdd them to the generated block in .claude/hooks/guard_protected_paths.py.\n"
            "These lines sit outside the guard, outside the design gates (which check how a\n"
            "number looks, never which number it is) and outside the backend traces (which end\n"
            "at the API boundary). A sum that changes there changes silently."
        )
    if stale:
        print(f"\n[frontend-money-guard] {len(stale)} guarded file(s) no longer compute:")
        for path in stale:
            print(f"  - {path}")
        print(
            "\nRemove them. A guard list that only grows becomes a list nobody trusts, and then\n"
            "the entries that matter are read as noise along with the rest."
        )
    if missing or stale:
        return 1

    total = sum(computes.values())
    minor = sum(computing_files(MINOR).values())
    print(
        f"[frontend-money-guard] {len(computes)} frontend file(s) compute on a money field "
        f"({total} line(s), {minor} of them in minor units); all are guarded"
    )
    print(
        "  what this protects: the design gates check how a number LOOKS — its sign, its digit\n"
        "  widths, its typeface — and never which number it is. The backend's traces stop at the\n"
        "  API boundary. These lines were outside all three."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
