#!/usr/bin/env python3
"""The one-sided-window gate can actually fail, and does not cry wolf on the shapes this tree uses.

A gate that has only ever been seen green is a gate nobody has tested — and this one was WRONG
TWICE before it was right, both times in the direction that matters most. A ten-line window called
`recurring_expenses.py` unbounded when its bound sat ten lines below behind a comment; a per-call
reading called four conditional query builders unbounded when the pattern they use is the dominant
one in this tree and is correct. A gate that names correct code is a gate its reader learns to skip,
so half these cases are about NOT firing.

Each case writes one throwaway module, runs the real sweep's `_findings` against it, and demands
the exact verdict. Run: python3 scripts/test_unbounded_time_windows.py
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import check_unbounded_time_windows as gate  # noqa: E402 — imported once scripts/ is on the path
from check_unbounded_time_windows import _findings  # noqa: E402 — the same, by name

FAILED: list[str] = []


def case(name: str, source: str, *, expect: list[str]) -> None:
    found = sorted(column for _line, column, _scope in _findings(Path("probe.py"), source))
    if found != sorted(expect):
        FAILED.append(f"{name}: expected {sorted(expect)}, got {found}")


case(
    "a floor with no ceiling is reported",
    """
async def spend(db, start):
    return await db.execute(
        select(Transaction.amount).where(Transaction.booking_date >= start)
    )
""",
    expect=["booking_date"],
)

case(
    "a ceiling in the same call clears it",
    """
async def spend(db, start, end):
    return await db.execute(
        select(Transaction.amount).where(
            Transaction.booking_date >= start,
            Transaction.booking_date <= end,
        )
    )
""",
    expect=[],
)

case(
    "THE FIRST WOLF: a ceiling far below, behind a long comment, still clears it",
    """
async def spend(db, start, today):
    return await db.execute(
        select(Transaction.amount).where(
            Transaction.booking_date >= start,
            # one
            # two
            # three
            # four
            # five
            # six
            # seven
            # eight
            # nine
            # ten
            # eleven
            Transaction.booking_date <= today,
        )
    )
""",
    expect=[],
)

case(
    "THE SECOND WOLF: a query built with conditional where() calls is bounded",
    """
async def listing(db, params):
    q = select(Transaction)
    if params.get("from_date"):
        q = q.where(Transaction.booking_date >= params["from_date"])
    if params.get("to_date"):
        q = q.where(Transaction.booking_date <= params["to_date"])
    return await db.execute(q)
""",
    expect=[],
)

case(
    "a ceiling in a DIFFERENT function does not clear it",
    """
async def bounded(db, start, end):
    return await db.execute(select(A).where(A.booking_date <= end))


async def unbounded(db, start):
    return await db.execute(select(A).where(A.booking_date >= start))
""",
    expect=["booking_date"],
)

case(
    "the marker clears it, because a deliberate one carries its reason",
    """
async def walk(db, on):
    return await db.execute(
        select(Transaction.amount).where(
            Transaction.booking_date > on,  # balance:allow-unbounded-window: undoing forward
        )
    )
""",
    expect=[],
)

case(
    "a reversed comparison is read for what it bounds",
    """
async def spend(db, start):
    return await db.execute(select(A).where(start <= Transaction.booking_date))
""",
    expect=["booking_date"],
)

case(
    "created_at is not scanned, because a database default cannot be in the future",
    """
async def audit(db, since):
    return await db.execute(select(A).where(Feedback.created_at >= since))
""",
    expect=[],
)

case(
    "a column that is not a date is none of this gate's business",
    """
async def big(db, floor):
    return await db.execute(select(A).where(Transaction.amount >= floor))
""",
    expect=[],
)

# ONE KEY PER FUNCTION (#2986): a parked window keyed by file and column covered every window on
# that column in the file, so a second unbounded function beside it left the verdict unchanged.
PARKED_ONE = """
async def walk(db, start):
    return await db.execute(select(A).where(Transaction.booking_date >= start))
"""
SECOND = """

class Report:
    async def spend(self, db, start):
        return await db.execute(select(A).where(Transaction.booking_date >= start))
"""

found = [scope for _line, _column, scope in _findings(Path("probe.py"), PARKED_ONE + SECOND)]
if found != ["walk", "Report.spend"]:
    FAILED.append(f"each function is its own finding, qualified by its class: got {found}")


def sweep(source: str) -> tuple[int, str]:
    """The real `main()` over one module `app/probe.py`, with `walk`'s window parked."""
    with tempfile.TemporaryDirectory() as root:
        (Path(root) / "app").mkdir()
        (Path(root) / "app" / "probe.py").write_text(source, encoding="utf-8")
        saved = gate.BACKEND, gate.PARKED
        gate.BACKEND, gate.PARKED = Path(root), {"app/probe.py:walk:booking_date": "a test"}
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = gate.main()
        finally:
            gate.BACKEND, gate.PARKED = saved
        return code, out.getvalue()


code, out = sweep(PARKED_ONE)
if code != 0:
    FAILED.append(f"the parked window alone passes: exit {code}\n{out}")
code, out = sweep(PARKED_ONE + SECOND)
if code != 1 or "app/probe.py:Report.spend:booking_date" not in out:
    FAILED.append(f"a second function beside a parked one fails: exit {code}\n{out}")


if FAILED:
    print("[time-windows-selftest] FAILED")
    for line in FAILED:
        print(f"    {line}")
    raise SystemExit(1)
print(
    f"[time-windows-selftest] OK — {9} case(s), and four of them prove it stays quiet; "
    "a parked window covers its own function only"
)
