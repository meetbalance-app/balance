from __future__ import annotations

"""Forbid the constructs that turn a withheld amount back into a number.

WHY THIS GATE EXISTS, AND WHY IT IS NOT AT THE CONVERSION. ``fx.to_eur`` already refuses: a missing
rate yields ``NaN`` rather than a 1:1 fold, and ``NaN`` composes through ``sum()`` so a figure
becomes unanswerable at the place its amounts are added. That part works. What did not work is
everything downstream, because ``NaN`` fails every comparison and Python says nothing about it:

    max(0.0, nan) == 0.0      # `nan > 0.0` is False, so `max` keeps its running maximum
    min(1.0, nan) == 1.0      # absorption to the MAXIMUM
    nan or 0.0                # `nan` is truthy, but `None or 0.0` next to it is not — see below
    x if x > eps else 0.0     # False, so the else runs

Every one of those replaces a refusal with a confident zero, which is the exact figure the refusal
exists to prevent. Measured on the read paths: one ``max(0.0, …)`` in the burn baseline counted an
unconvertible month as a month of no spending, which lowered the burn and therefore reported the
buffer as lasting LONGER than it does. A poort hoort waar iets ontstaat — and what *originates*
here is not the conversion but its destruction, so this is where the gate belongs.

``app/services/money_nan.py`` holds the NaN-safe forms: ``floor_money``, ``clamp_money``,
``money_max``, ``any_unmeasured``.

WHAT IT CATCHES (deliberately narrow, so it never cries wolf):

  1. ``max(<float literal>, …)`` / ``min(<float literal>, …)`` — the absorbing shape.
  2. ``<expr> or 0.0`` — the coercion that turns an absent figure into zero.

Both rules key on the literal being a FLOAT, and that is the whole of the signal-to-noise design.
``max(0, days_total - days_elapsed)`` is a day count and ``float(total or 0)`` is the idiom for a
SQL ``SUM`` over no rows — an integer zero reads as "a count, and none is genuinely none". A money
default is written ``0.0``. Keying on the literal's type drops 26 correct SQL coercions that a
broader rule flagged, and a gate that cries wolf gets ignored (CLAUDE.md).

THE EXACT-MONEY SHAPES (#1957). Since ADR-0045 a withheld amount is ``None`` and a money zero is
spelled ``zero``, ``Decimal(0)``, ``Money(Decimal(0), base)`` or ``from_minor(0, base)``, so the
float literal stopped being the signal on converted code. The same key, a zero that says money:

  3. ``<expr> or <money zero>`` — rule 2 in the exact spelling.
  4. ``max``/``min`` with a money zero as ANY argument. The float rule looks at the first only,
     because ``max(nan, 0.0)`` keeps the NaN; an exact value has no NaN to keep, so the order
     says nothing.
  5. ``max``/``min`` with an integer ``0`` beside an amount — ``to_minor(…)``, ``….amount``, or a
     name or attribute ending in ``_minor``. A minor-unit floor; a day count stays a count.
  6. A conditional expression with a zero in either branch: a float or money zero always; an
     integer ``0`` beside an amount (rule 5's test) or under a NaN test (``0 if isnan(x) else x``).
     ``x if x > eps else 0.0`` runs its else on NaN; ``x if x is not None else zero`` is rule 3.

WHAT IT DOES NOT CATCH, stated so nobody mistakes a pass for a proof: a bare comparison on a value
that might be ``NaN``. That is undecidable without types this codebase does not carry, and the
honest answer is a test per figure rather than a lint. The three trace tests
(``test_net_worth_trace``, ``test_cashflow_trace``, ``test_buffer_trace``) plus
``test_fx_read_path_refusals`` are that half. Nor a zero under another name than ``zero``, a
``Fraction(0)`` (days and ratios in this codebase), or an integer ``or 0``.

ESCAPE HATCH: ``# nan-ok: <reason>``, on the offending line or in the comment block directly above
it. A reason is required — the point is that the exception is written down, not that it is silent
— and since #1957 a marker with nothing after it exempts nothing. Use it for arithmetic that
provably cannot carry money (day fractions, counts, ratios of integers) or for a site a finiteness
guard already covers.

NOT YET TRIAGED (``UNTRIAGED`` below): rules 3 to 6 found 57 sites in fifteen modules that were
already guarded. Each needs the triage the entries of ``GUARDED`` got before it could be enforced,
so for those modules the count of these shapes may only fall, the way ``check_money_float.py``
holds its counts; rules 1 and 2 hold there as before.

Usage:
  uv run python scripts/check_nan_absorbers.py
"""

import ast
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

# The money modules. Every read path folds through these, so a NaN can only be absorbed here.
GUARDED = [
    "app/services/fx.py",
    "app/services/money_agg.py",
    "app/services/net_worth.py",
    "app/services/cashflow.py",
    "app/services/buffer.py",
    "app/services/safe_to_spend.py",
    "app/services/forecast.py",
    "app/services/financial_health.py",
    "app/services/money_nan.py",
    "app/services/card_balance.py",
    # Added 2026-08-19 with #412: since #262 this is the ONE walk over account balances that both
    # the dashboard's savings/not-savings split and the net-worth trace's `sum_accounts` step
    # reconcile to. It sat outside this gate AND outside the STOP guard while carrying that —
    # exactly the shape found three times this week.
    "app/services/account_balances.py",
    # Added with #1559: every reader of a past day's net worth reads this one module, so an
    # absorbed NaN here would reach the summary, the history chart, Insights and the reports at once.
    "app/services/net_worth_history.py",
    "app/schemas/figure_trace.py",
    "app/api/v1/endpoints/_dashboard_helpers.py",
    "app/api/v1/endpoints/dashboard.py",
    "app/api/v1/endpoints/dashboard_trends.py",
    # Added 2026-08-29. The copilot answers questions about the SAME amounts every module above
    # computes, and it sat outside — a gate standing on one reader of a figure and not on the
    # other is the "we applied it once" shape at gate level. It cost two absorptions here:
    # `max(0.0, remaining)` printed "Still needed EUR 0,00" for a savings goal on an account in a
    # currency with no rate (a goal reading as REACHED, and `nan <= 0` is False so the early
    # return that says so never fired), and `max(0.0, burn - monthly_recurring)` set discretionary
    # spending to zero when one recurring item could not be converted.
    "app/services/assistant.py",
    # #744 block 1, the two modules that speak to the reader in sentences. `assistant_agent`
    # compared two periods with `float(ans.value or 0.0)` — and `AssistantAnswer.value` is
    # `float | None`, None being what the copilot returns when it could not answer — so a withheld
    # side became EUR 0,00 and the reply carried a delta and a percentage against it. It now hands
    # the model a refusal naming which period could not be measured. The other four findings across
    # these two are unreachable and carry a `nan-ok:` saying why.
    "app/services/assistant_agent.py",
    "app/services/insights.py",
    # #744 block 2, the two the owner named first: what prints (the planner, 17 sites) and what
    # the board's budgets read (the envelopes, 10). Two real absorptions in the planner — a None
    # cell printed as 0.00, a None sort key sorted as zero — and twenty-five annotated reasons.
    "app/services/report_planner.py",
    "app/services/budget_envelopes.py",
    "app/services/recurring_expenses.py",
    "app/api/v1/endpoints/reports.py",
    "app/api/v1/endpoints/accounts.py",
    "app/api/v1/endpoints/assets.py",
    "app/api/v1/endpoints/dashboard_reports.py",
    "app/api/v1/endpoints/transactions.py",
    "app/services/alerts.py",
    "app/services/categorization_governance.py",
    # The last one in (#744, 19 September 2026): its four `… or 0.0` sit on NOT NULL columns —
    # `Account.balance` and `Transaction.amount` — so none can absorb; each is annotated with the
    # column it stands on.
    "app/services/sync_service.py",
    # #1957: four money modules the sentence "every money module is guarded" below had missed —
    # the envelopes' running balance and their planned charges, the age of money and the transfer
    # reconciliation — and the board's endpoint, whose refund segment read a withheld refund as
    # zero (`refunded or zero`). Triaged against every rule, so none of them is in `UNTRIAGED`.
    "app/services/budget_rollover.py",
    "app/services/budget_planned.py",
    "app/services/age_of_money.py",
    "app/services/reconciliation.py",
    "app/api/v1/endpoints/budgets.py",
]

# THE EXACT-MONEY SHAPES NOT YET TRIAGED (#1957), per module: how many findings of rules 3 to 6
# each held when they were added, on 5 October 2026. A count may only fall: a rise fails and lists
# every finding of the module, so the new one can be read. A fall passes and says to lower the
# number here. Triaging a module is a fix or a reasoned `nan-ok:` per site and its entry removed.
UNTRIAGED: dict[str, int] = {
    "app/services/assistant.py": 15,
    "app/services/budget_envelopes.py": 6,
    "app/api/v1/endpoints/dashboard.py": 7,
    "app/services/forecast.py": 5,
    "app/services/categorization_governance.py": 5,
    "app/services/recurring_expenses.py": 3,
    "app/api/v1/endpoints/dashboard_trends.py": 2,
    "app/services/insights.py": 2,
    "app/services/report_planner.py": 2,
    "app/api/v1/endpoints/assets.py": 2,
    "app/api/v1/endpoints/dashboard_reports.py": 2,
    "app/services/buffer.py": 1,
    "app/services/safe_to_spend.py": 1,
    "app/api/v1/endpoints/accounts.py": 1,
    "app/services/sync_service.py": 1,
}

# MEASURED, NOT GUESSED, and the number is why this list is not simply "everything".
#
# Running the detector below over every module that reads a money field found THIRTEEN files
# outside this list carrying 60 findings (29 aug 2026, counted after `assistant.py` moved in):
# alerts, assistant_agent, budget_envelopes, categorization_governance, insights,
# recurring_expenses, report_planner, sync_service, and five endpoints. That was a floor on
# CANDIDATES rather than a count of defects — most `… or 0.0` sits on a SQL SUM over no rows,
# which is genuinely zero, and each needs the same triage the entries above got before it could be
# added. Widening the list without that triage would land a red gate, and a gate that is red on
# arrival is one somebody turns off.
#
# RE-MEASURED 7 SEP 2026, and the sentence above had drained: the list then held 28 modules, and
# TWELVE of the thirteen had been triaged in. The thirteenth, `app/services/sync_service.py`, came
# in on 19 September 2026 (#744): its four `… or 0.0` were read as three absorptions writing an
# absent balance into history as zero — and `Account.balance` is NOT NULL with default 0.0, so
# none of the four could absorb anything. Annotated with the column each stands on; no behaviour
# on the sync path moved. Every money module is guarded.
#
# The order to add them in is by what the figure REACHES: `assistant_agent` and `insights` speak
# to the reader, `report_planner` prints, `sync_service` writes. Tracked with the full measurement
# and the per-module order as issue #744.

ESCAPE = "nan-ok:"
NAN_TESTS = {"isnan", "isfinite", "isinf"}
KEEP_ABSENT = "keep the absence (None / NaN) and refuse at the boundary"


def _called(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    return node.func.attr if isinstance(node.func, ast.Attribute) else None


def _literal_zero(node: ast.expr, kind: type) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) is kind and node.value == 0


def _exact_zero(node: ast.expr) -> bool:
    """`zero`, `Decimal(0)`, `Decimal("0")`, `Money(<zero>, …)` or `from_minor(0, …)`."""
    if isinstance(node, ast.Name | ast.Attribute):
        return (node.id if isinstance(node, ast.Name) else node.attr) == "zero"
    if not (isinstance(node, ast.Call) and node.args):
        return False
    first = node.args[0]
    if _called(node) == "Decimal" and isinstance(first, ast.Constant):
        value = first.value
        if isinstance(value, bool) or not isinstance(value, int | float | str):
            return False
        try:
            return Decimal(value) == 0
        except InvalidOperation:
            return False
    if _called(node) in {"Money", "from_minor"}:
        return _literal_zero(first, int) or _exact_zero(first)
    return False


def _money_zero(node: ast.expr) -> bool:
    return _literal_zero(node, float) or _exact_zero(node)


def _beside_an_amount(node: ast.expr) -> bool:
    """`to_minor(…)`, `….amount`, or a name or attribute ending in `_minor`: an integer zero next to
    one of these is a minor-unit zero, not a count."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call) and _called(sub) == "to_minor":
            return True
        if isinstance(sub, ast.Attribute) and (sub.attr == "amount" or sub.attr.endswith("_minor")):
            return True
        if isinstance(sub, ast.Name) and sub.id.endswith("_minor"):
            return True
    return False


def _has_reason(text: str) -> bool:
    return ESCAPE in text and bool(text.split(ESCAPE, 1)[1].strip())


class _Absorbers(ast.NodeVisitor):
    def __init__(self, path: str, source: str) -> None:
        self.path = path
        self.lines = source.splitlines()
        self.findings: list[tuple[int, str, str]] = []
        # The findings of rules 3 to 6, which `UNTRIAGED` may tolerate up to a count.
        self.counted: list[tuple[int, str, str]] = []

    def _escaped(self, lineno: int) -> bool:
        """The annotation may sit on the offending line, or anywhere in the contiguous comment
        block directly above it.

        IT USED TO BE "THE LINE, OR THE ONE ABOVE", and that is a footgun I walked into twice in
        one day — including once in a patch I had written to fix the first occurrence. A reason
        worth giving rarely fits on one line, so the annotation ends up two or three lines up and
        the gate goes red at a site that is correctly documented. The author then shortens a good
        comment to satisfy a tool, which is exactly backwards.

        Scanning the whole comment block cannot widen the exemption to a neighbouring statement:
        the walk stops at the first line that is not a comment, so a block always belongs to the
        code directly beneath it. A marker with no reason after it counts as no marker (#1957)."""
        if 0 < lineno <= len(self.lines) and _has_reason(self.lines[lineno - 1]):
            return True
        candidate = lineno - 1
        while 0 < candidate <= len(self.lines):
            stripped = self.lines[candidate - 1].strip()
            if not stripped.startswith("#"):
                return False
            if ESCAPE in stripped:
                return _has_reason(stripped)
            candidate -= 1
        return False

    def _report(self, node: ast.expr, what: str, fix: str, *, counted: bool = False) -> None:
        if not self._escaped(node.lineno):
            self.findings.append((node.lineno, what, fix))
            if counted:
                self.counted.append((node.lineno, what, fix))

    def visit_Call(self, node: ast.Call) -> None:
        name = node.func.id if isinstance(node.func, ast.Name) else None
        if name in {"max", "min"} and node.args:
            first = node.args[0]
            # A float literal says "money"; an int literal says "count". Only the former absorbs
            # a withheld amount into a plausible figure.
            if isinstance(first, ast.Constant) and isinstance(first.value, float):
                self._report(
                    node,
                    f"{name}({first.value!r}, …) absorbs a withheld amount",
                    "floor_money / clamp_money / money_max from app.services.money_nan",
                )
            elif any(_exact_zero(arg) for arg in node.args) or (
                any(_literal_zero(arg, int) for arg in node.args)
                and any(_beside_an_amount(arg) for arg in node.args)
            ):
                self._report(
                    node,
                    f"{name}(…) with a zero floors an amount",
                    "floor_money / clamp_money from app.services.money_nan, or keep the sign",
                    counted=True,
                )
        self.generic_visit(node)

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        if isinstance(node.op, ast.Or):
            last = node.values[-1]
            if isinstance(last, ast.Constant) and isinstance(last.value, float) and last.value == 0:
                self._report(
                    node, f"`… or {last.value!r}` turns an absent figure into zero", KEEP_ABSENT
                )
            elif _exact_zero(last):
                self._report(
                    node,
                    f"`… or {ast.unparse(last)}` turns an absent figure into zero",
                    KEEP_ABSENT,
                    counted=True,
                )
        self.generic_visit(node)

    def visit_IfExp(self, node: ast.IfExp) -> None:
        nan_test = any(
            isinstance(sub, ast.Call) and _called(sub) in NAN_TESTS for sub in ast.walk(node.test)
        )
        for branch, other in ((node.body, node.orelse), (node.orelse, node.body)):
            if _money_zero(branch) or (
                _literal_zero(branch, int) and (nan_test or _beside_an_amount(other))
            ):
                self._report(
                    node,
                    f"a conditional hands back {ast.unparse(branch)}: absent reads as zero",
                    KEEP_ABSENT,
                    counted=True,
                )
                break
        self.generic_visit(node)


def main() -> int:
    findings: list[str] = []
    missing: list[str] = sorted(set(UNTRIAGED) - set(GUARDED))
    rises: list[str] = []
    falls: list[str] = []
    for rel in GUARDED:
        path = BACKEND / rel
        if not path.exists():
            missing.append(rel)
            continue
        source = path.read_text(encoding="utf-8")
        visitor = _Absorbers(rel, source)
        visitor.visit(ast.parse(source, filename=rel))
        reported = visitor.findings
        recorded = UNTRIAGED.get(rel)
        if recorded is not None and len(visitor.counted) <= recorded:
            reported = [finding for finding in reported if finding not in visitor.counted]
            if len(visitor.counted) < recorded:
                falls.append(f"  {rel}: {len(visitor.counted)}, recorded {recorded}")
        elif recorded is not None:
            rises.append(f"  {rel}: {len(visitor.counted)}, recorded {recorded}")
        for lineno, what, fix in sorted(reported):
            findings.append(f"  {rel}:{lineno}  {what}\n      → {fix}")

    if falls:
        print("check-nan-absorbers: fewer untriaged shapes; lower UNTRIAGED:\n" + "\n".join(falls))
    if rises:
        print(
            "check-nan-absorbers: more exact-money shapes than UNTRIAGED records; every\n"
            "finding of the module is listed below, so the new one can be read:\n"
            + "\n".join(rises),
            file=sys.stderr,
        )

    if missing:
        # A guarded module that moved must fail loudly: a gate silently covering nothing is worse
        # than no gate, because its green reads as a statement about the code.
        print(
            "check-nan-absorbers: guarded module(s) not found, or in UNTRIAGED but not in GUARDED:",
            file=sys.stderr,
        )
        for rel in missing:
            print(f"  {rel}", file=sys.stderr)
        return 1

    if findings:
        print(
            "check-nan-absorbers: a withheld amount would be turned back into a number.\n"
            "A missing exchange rate must reach the reader as an em-dash, never as € 0,00.\n",
            file=sys.stderr,
        )
        print("\n".join(findings), file=sys.stderr)
        print(
            f"\n{len(findings)} finding(s). Use the NaN-safe helpers, or annotate the line\n"
            f"with `# {ESCAPE} <reason>` if it provably cannot carry money.",
            file=sys.stderr,
        )
        return 1

    print(
        f"check-nan-absorbers: OK ({len(GUARDED)} money modules clean; "
        f"{len(UNTRIAGED)} of them hold exact-money shapes not yet triaged)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
