#!/usr/bin/env python3
"""A query window bounded at one end only counts time that has not passed (#911).

WHY THIS EXISTS. A booking date can lie in the future — a bank sends forward value dates, a
standing order arrives dated ahead, a pending entry borrows its value date for a missing booking
date, and a row can be typed with any date at all. A filter written ``booking_date >= start`` with
no upper bound therefore sums the future into a figure about the past, and the result looks exactly
as confident as a correct one.

MEASURED, TWICE, AND BOTH TIMES THE NUMBER WAS ABSURD RATHER THAN SLIGHTLY OFF. One seeded booking
dated 18 November made a category's year total 1,235,682.86 where the elapsed year held 1,114.97,
and it produced an entire "+53,944%" headline (#904). The copilot's "what changed most" answered
``cat_holiday +1,234,307`` where the honest figure was −260.87 — a sign flip and a factor of 4,731,
and the whole ranking reordered (#911).

WHAT IT READS, and the scope took three tries to get right. Every ``.where(...)`` / ``.filter(...)``
call in the backend, through the syntax tree: a comparison that puts a LOWER bound on a date column
with no comparison anywhere in the SAME FUNCTION putting an UPPER bound on that column.

Both of the narrower scopes were measured and both cried wolf. A ten-line window reported
``recurring_expenses.py`` as unbounded when its bound was there with a ten-line comment between the
two. Per-CALL reported four endpoints that build their query conditionally — ``if from_date: q =
q.where(… >= …)`` then ``if to_date: q = q.where(… <= …)`` — which is the dominant shape in this
tree and is correct.

The function is therefore the unit, and the cost of that is stated rather than hidden: a function
that bounds a column in one query and leaves another unbounded reads as bounded. That is a real
blind spot, and it is the price of an instrument that does not have to be ignored.

WHAT IT CANNOT SEE, and an unstated blind spot is how a gate comes to read as more coverage than it
has:

  * **Conditions built in a variable** and splatted in (``*filters``, ``*scope_conditions``). Half
    the callers in this tree do that, and the bound may be in the list or may not — this sweep sees
    ``*filters`` and nothing more.
  * **Bounds applied after the query**, in Python, over the rows it returned.
  * **Whether a bound is the RIGHT one.** ``<= today`` and ``<= period_end`` are both bounds; only
    a reader knows which the figure needed.
  * **The frontend**, which has its own sites (#911 names five on the phone's report screen).

WHY ``created_at`` IS NOT IN THE LIST. It is a database default stamped at insert, so a row cannot
carry one in the future: a window on it is bounded by the clock whether or not anybody wrote it
down. Listing it would report every audit query in the tree and teach the reader to skip the output.

THE FLOOR ONLY SHRINKS, like every other parked list in this repo (ADR-0008's shape). A site that is
deliberately unbounded carries the reason on its own line and leaves the list.

ONE KEY PER FUNCTION (#2986). The floor was keyed by file and column, so one parked window covered
every window on that column in that file: a second unbounded function beside a parked one added a
finding and left the key set, and the verdict, unchanged. A key is `file:function:column` now, the
function qualified by its class or its enclosing function (`<module>` outside any), so a new
function with a one-sided window is a new key and fails. Within one function the unit is unchanged:
a second window on a column the function already leaves open reads as the same finding.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"
SCAN_ROOTS = ("app",)

#: Columns whose value can be in the future because something outside this app decides it.
#:
#: `booking_date` and `value_date` come from the bank or from a person. `snapshot_date` is written
#: by this app for today, and is here because the manual-account screens let a reader state a
#: balance on a date they choose.
DATE_COLUMNS = frozenset({"booking_date", "value_date", "snapshot_date"})

LOWER = (ast.GtE, ast.Gt)
UPPER = (ast.LtE, ast.Lt)

#: The marker a deliberately unbounded window carries, on the line of the comparison itself.
WAIVER = "balance:allow-unbounded-window"

#: What was standing on 10 September 2026, each with what it is — read, not counted.
#:
#: This list may only get SHORTER. A site leaves it by being bounded, or by carrying the marker on
#: its own line with a reason; a site that is not on it is a defect and fails the gate. Parking
#: without reading is what makes a floor a place to hide, so each of these says which of three
#: things it is: a walk that means to look forward, a window where the future is harmless, or a
#: figure that needs a decision nobody has taken.
PARKED: dict[str, str] = {
    # A BACKWARDS WALK, AND IT ASKS FOR EVERYTHING AFTER A DATE ON PURPOSE. The daily balance
    # history rebuilds each day backwards from today: today's balance minus what was booked since a
    # day is the balance as it stood on it. Whether a FUTURE-dated row belongs in that subtraction
    # is a real question — it turns on whether the bank counted it in the balance it sent — and it
    # is money logic, so it is a decision rather than a sweep's business. Named here so the next
    # reader finds the question rather than the pattern. The budget's walk left this list with
    # #1743: a past month's pool now reads `net_worth_history`'s, whose windows carry the marker.
    "app/services/sync_service.py:backfill_account_balance_snapshots:booking_date": (
        "backwards walk — needs a decision"
    ),
    # A RANKING OF COUNTERPARTIES, not a figure: the settlement-account candidates for a card. A
    # forward-dated row can add one to a count and cannot change a euro on a screen.
    "app/api/v1/endpoints/accounts.py:settlement_candidates:booking_date": (
        "candidate list, not a figure"
    ),
    # THE ROWS THAT MOVED A POT since its stated balance (#1196), a list beside the pot. Hidden
    # until the floor was keyed by function (#2986): the candidate list above held the file's
    # `booking_date` key for both. It takes the same one-sided window as the pass that moves the
    # pot (`transfer_matcher.moves_count_from`, a comparison in Python this sweep cannot see), so a
    # ceiling here alone would leave out a row the pot's balance already counts.
    "app/api/v1/endpoints/accounts.py:list_movements:booking_date": (
        "the rows the pot's pass counted, by the pass's own window"
    ),
    # Duplicate-charge detection over 45 days. Two forward-dated rows could pair, which would put a
    # notice on the dashboard about a charge that has not happened — small, real, and worth doing
    # when somebody is in this file.
    "app/services/insights.py:_duplicate_charge:booking_date": (
        "would notice a pair that has not happened yet"
    ),
    # Internal-transfer reconciliation. A forward-dated leg is a leg: the pairing is about two rows
    # matching each other, not about a period being over.
    "app/services/reconciliation.py:reconciliation_in_base:booking_date": "matching, not measuring",
    # Balance snapshots the app writes for a day. A reader may state a manual balance on a date
    # they choose, so the column can be ahead — but these two read snapshots to FIND the latest,
    # which a future one legitimately is.
    "app/api/v1/endpoints/accounts.py:balance_trend:snapshot_date": (
        "reads the latest, and a future one is latest"
    ),
    "app/services/sync_service.py:backfill_account_balance_snapshots:snapshot_date": (
        "reads the latest, and a future one is latest"
    ),
}


def _column(node: ast.expr) -> str | None:
    """The date column a comparison is about, or None when it is not about one."""
    if isinstance(node, ast.Attribute) and node.attr in DATE_COLUMNS:
        return node.attr
    return None


def _bounds(call: ast.Call) -> tuple[set[str], set[str]]:
    """(columns given a lower bound in this call, columns given an upper bound in it)."""
    lower: set[str] = set()
    upper: set[str] = set()
    for arg in call.args:
        for node in ast.walk(arg):
            if not isinstance(node, ast.Compare) or len(node.ops) != 1:
                continue
            op = node.ops[0]
            left = _column(node.left)
            right = _column(node.comparators[0])
            if left is not None:
                (lower if isinstance(op, LOWER) else upper if isinstance(op, UPPER) else set()).add(
                    left
                )
            if right is not None:
                # `start <= Transaction.booking_date` is a LOWER bound on the column.
                (upper if isinstance(op, LOWER) else lower if isinstance(op, UPPER) else set()).add(
                    right
                )
    return lower, upper


def _query_calls(scope: ast.AST) -> list[ast.Call]:
    """The `.where(...)` / `.filter(...)` calls in this scope, its nested functions included."""
    return [
        node
        for node in ast.walk(scope)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"where", "filter"}
    ]


def _scope_names(tree: ast.Module) -> dict[ast.AST, str]:
    """Every function's qualified name (`Class.method`, `outer.inner`), and `<module>` for the tree."""
    names: dict[ast.AST, str] = {tree: "<module>"}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}{child.name}"
                if not isinstance(child, ast.ClassDef):
                    names[child] = name
                visit(child, f"{name}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    return names


def _findings(path: Path, source: str) -> list[tuple[int, str, str]]:
    """One entry (line, column, function) per (function, column) given a floor and never a ceiling.

    THE FUNCTION IS THE UNIT because a query is built across several statements here: a filter list
    assembled first and splatted in, or a chain of conditional `.where()` calls. A per-call reading
    calls all of those unbounded, which is how a gate teaches its reader to skip its output.
    """
    lines = source.splitlines()
    tree = ast.parse(source)
    scopes: list[ast.AST] = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    # Module level too, for the handful of queries built outside any function.
    scopes.append(tree)
    names = _scope_names(tree)

    out: list[tuple[int, str, str]] = []
    seen: set[tuple[int, str]] = set()
    for scope in scopes:
        calls = _query_calls(scope)
        if not calls:
            continue
        lower: dict[str, int] = {}
        upper: set[str] = set()
        for call in calls:
            call_lower, call_upper = _bounds(call)
            upper |= call_upper
            for column in call_lower:
                lower.setdefault(column, call.lineno)
        for column, lineno in sorted(lower.items()):
            if column in upper:
                continue
            span = lines[
                (scope.lineno - 1 if hasattr(scope, "lineno") else 0) : (
                    getattr(scope, "end_lineno", None) or len(lines)
                )
            ]
            if any(WAIVER in line for line in span):
                continue
            if (lineno, column) in seen:
                continue
            seen.add((lineno, column))
            out.append((lineno, column, names[scope]))
    return out


def _key(rel: str, column: str, scope: str) -> str:
    return f"{rel}:{scope}:{column}"


def main() -> int:
    found: dict[str, list[tuple[int, str, str]]] = {}
    for root in SCAN_ROOTS:
        for path in sorted((BACKEND / root).rglob("*.py")):
            rel = str(path.relative_to(BACKEND))
            hits = _findings(path, path.read_text(encoding="utf-8"))
            if hits:
                found[rel] = hits

    keys = {_key(rel, column, scope) for rel, hits in found.items() for _line, column, scope in hits}
    new = sorted(keys - PARKED.keys())
    gone = sorted(PARKED.keys() - keys)

    total = sum(len(h) for h in found.values())
    print(
        f"[time-windows] {total} one-sided date window(s) in {len(found)} file(s); "
        f"parked floor is {len(PARKED)}"
    )
    for rel, hits in sorted(found.items()):
        for line, column, scope in hits:
            key = _key(rel, column, scope)
            mark = "NEW" if key not in PARKED else "   "
            why = PARKED.get(key, "not read yet")
            print(f"  {mark} {rel}:{line}  {scope}  {column} — {why}")

    print(
        "\n  what this cannot see: conditions built in a variable and splatted in (`*filters`),\n"
        "  bounds applied in Python after the query, whether a bound is the RIGHT one, and the\n"
        "  frontend, which has sites of its own. `created_at` is deliberately not scanned: a\n"
        "  database default cannot be in the future."
    )

    if new:
        print("\n[time-windows] FAILED — a window that counts time that has not passed:")
        for key in new:
            print(f"    {key}")
        print(
            "\n  Give it an upper bound (`<= today_local()`, `core.month_bounds.elapsed_year_end`,\n"
            f"  or the period's own end), or write `{WAIVER}: <reason>` on the line and say why the\n"
            "  period it covers cannot contain the future."
        )
        return 1
    if gone:
        print("\n[time-windows] the floor moved down — take these out of PARKED:")
        for key in gone:
            print(f"    {key}")
        return 1
    print("[time-windows] OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
