#!/usr/bin/env python3
"""Two files holding the same set, and something that compares them (#597, #608).

WHAT WENT WRONG. `card_balance.COUNTABLE_BALANCE_SOURCES` and `measuredBalance` in
`frontend/src/lib/utils.ts` each say in their own comment that they hold the same set as the other.
#594 added `transfers` to the server's set; the client's did not move. It fails CLOSED, which is the
right direction — an unknown source must not be counted — so every hand-kept savings account the
transfer pass had ever topped up would have rendered as an em-dash, on the accounts panel, the
accounts bar, safe-to-spend, the phone dashboard and two card surfaces. Six readers, one missing
line.

It was caught by reading the helper before committing. The suite stayed green: no test called
`measuredBalance` with the new value, and nothing compared the two lists.

DECLARED PAIRS, NEVER A SIMILARITY SEARCH. A sweep over the whole tree found 53 Python sets against
240 TypeScript ones and called six pairs "the same" — one of which was `_EXPECTED_RESTORE_TABLES`
against a list of query keys that happened to share three words. A gate that goes looking for
agreement finds coincidences; a gate that is told which two lists must agree finds disagreements.

AND THE NAIVE FORM MISSES ITS OWN TRIGGER, which is the measurement that shaped this file. The
balance-sources pair is NOT among those six, because the Python side holds a `None` and a reference
to the constant `TRANSFERS` rather than a literal. A gate demanding "every member is a string
constant" would skip the one pair the whole question came from and then report that all pairs agree
— the green run this house has a rule about. So each pair declares three things:

    where both sides live · how a named member resolves · what is policy rather than a member

WHAT AN EXTRACTOR THAT FINDS NOTHING DOES: it fails. An empty set on either side is reported as a
broken extractor, never as agreement — a renamed symbol would otherwise turn this gate green and
silent on the day it is needed.

Runs standalone (stdlib only): python3 scripts/check_paired_sets.py
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


# ── The two sides ─────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PySet:
    """An ALL-CAPS (or _private) set literal in a Python module."""

    file: str
    symbol: str


@dataclass(frozen=True)
class PySuffixSweep:
    """Every string literal in a Python module whose name ends in a suffix.

    NOT a symbol, because the server has no list to point at: the columns that are percentages are
    percentages by their NAME, and the rule lives in the naming rather than in a set. Sweeping the
    module is the only side that can be read, and it is the side that grows — a new `*_pct` column
    is added where the query is written, not where a list is kept.
    """

    file: str
    suffix: str


@dataclass(frozen=True)
class TsUnion:
    """`export type Name = "a" | "b" | …`, possibly across lines."""

    file: str
    name: str


@dataclass(frozen=True)
class TsList:
    """`const Name … = [ "a", "b" ]` or `new Set([ … ])` — the members between the brackets."""

    file: str
    name: str


@dataclass(frozen=True)
class TsChain:
    """`x === "a" || x === "b" || …` inside one function — the shape a hand-written guard takes."""

    file: str
    function: str
    variable: str


@dataclass(frozen=True)
class Pair:
    name: str
    why: str
    py: PySet | PySuffixSweep
    ts: PySet | TsUnion | TsList | TsChain
    #: Members of the Python side that are NOT members: a policy the set encodes about itself.
    policy: dict[str, str] = field(default_factory=dict)
    #: Members the TypeScript side carries deliberately and the backend does not know.
    ts_only: dict[str, str] = field(default_factory=dict)


# ── The pairs, declared ───────────────────────────────────────────────────────────────────────

PAIRS: list[Pair] = [
    Pair(
        name="countable balance sources",
        why="#594 added `transfers` server-side and the client's copy did not move; fail-closed "
        "then rendered every transfer-topped savings account as an em-dash in six places.",
        py=PySet("backend/app/services/card_balance.py", "COUNTABLE_BALANCE_SOURCES"),
        ts=TsChain("frontend/src/lib/utils.ts", "measuredBalance", "source"),
        policy={
            "None": "not a source: a row from before the column exists still counts, which the "
            "client expresses as an early return on null rather than as a member."
        },
    ),
    Pair(
        name="report widget types",
        why="The backend refuses a template whose widget type it does not know; the client offers "
        "the types. A type on one side only is either an unbuildable option or a silent 422.",
        py=PySet("backend/app/services/report_templates.py", "_ALLOWED_WIDGET_TYPES"),
        ts=TsUnion("frontend/src/lib/types.ts", "ReportWidgetType"),
    ),
    Pair(
        name="API key scopes",
        why="The client offers the scopes a key can be created with; the schema validates them.",
        py=PySet("backend/app/schemas/api_key.py", "VALID_SCOPES"),
        ts=TsList("frontend/src/components/settings/sections/api-keys.tsx", "ALL_SCOPES"),
    ),
    Pair(
        name="subscription billing cycles",
        why="The detector writes one of these; the client renders it.",
        py=PySet("backend/app/services/recurring_expenses.py", "_BILLING_CYCLES"),
        ts=TsUnion("frontend/src/lib/types.ts", "SubscriptionBillingCycle"),
        ts_only={
            "unknown": "the client's own value for a profile the detector could not classify; it "
            "is never written by the backend and must not be."
        },
    ),
    Pair(
        name="subscription tabs",
        why="The endpoint accepts a tab override; the card is the only thing that sends one.",
        py=PySet("backend/app/api/v1/endpoints/dashboard.py", "_VALID_TABS"),
        ts=TsUnion("frontend/src/components/dashboard/subscriptions-card.tsx", "TabId"),
    ),
    Pair(
        name="integer report metrics",
        why="A printed report gives money a currency and two decimals and a count neither, and "
        "money is the DEFAULT — so the only list that has to be right is the list of columns that "
        "are NOT money. A new integer metric on the server would print as `€ 12,00`: a price on a "
        "count, on a page a customer receives.",
        py=PySet("backend/app/services/report_planner.py", "_INTEGER_METRICS"),
        ts=TsList(
            "frontend/src/components/reports/builder/report-column-kinds.ts",
            "BACKEND_INTEGER_METRICS",
        ),
    ),
    Pair(
        name="stock report metrics",
        why="A balance is a reading at a moment, so it may be carried but never summed. The "
        "client already refused to sum them and the server's totals stamp did not: a net-worth "
        "table then named a remainder of every daily snapshot in the window (#726, finding E).",
        py=PySet("backend/app/services/report_planner.py", "_STOCK_METRICS"),
        ts=TsList(
            "frontend/src/components/reports/builder/report-column-kinds.ts",
            "STOCK_METRIC_KEYS",
        ),
    ),
    Pair(
        name="ratio report columns",
        why="Money is the DEFAULT notation in a printed report, so a column that is already a "
        "percentage has to be listed or it gets a euro sign. `utilization_pct` was not listed and "
        "a budget's utilisation printed as `€ 87,40`. The server has no list to compare against — "
        "the rule is the NAME — so this side sweeps the planner for the suffix.",
        py=PySuffixSweep("backend/app/services/report_planner.py", "_pct"),
        ts=TsList(
            "frontend/src/components/reports/builder/report-column-kinds.ts",
            "RATIO_COLUMNS",
        ),
    ),
    Pair(
        name="assistant period labels",
        why="The agent answers with one of these labels; the panel decides from the same set "
        "whether to render the period phrase at all.",
        py=PySet("backend/app/services/assistant_agent.py", "_PERIOD_LABELS"),
        ts=TsList("frontend/src/components/dashboard/assistant-chat-panel.tsx", "PERIOD_KEYS"),
    ),
]

# DECLARED AND NOT COMPARED, with the reason, because an unstated omission is how a gate comes to
# read as more coverage than it has.
NOT_COMPARED: dict[str, str] = {
    "ML/merchant skip categories": "the two backend sets agree with each other "
    "(`categorization_ml._SKIP_CATEGORIES`, `merchant_lookup._SKIP_CATEGORIES`), but the client "
    "side is not a list: it is one `new Set([…])` in categories-section.tsx and two inline "
    "`!==` comparisons elsewhere. Comparing against three scattered expressions needs a different "
    "instrument than this one, and pretending otherwise would be the coincidence-matching this "
    "file exists to avoid.",
}


# ── Extraction ────────────────────────────────────────────────────────────────────────────────


class ExtractError(RuntimeError):
    """The extractor could not read its side. Never an empty set — always this."""


def _read(rel: str) -> str:
    path = REPO / rel
    if not path.is_file():
        raise ExtractError(f"{rel} does not exist")
    return path.read_text(encoding="utf-8")


def _py_named_value(tree: ast.Module, name: str) -> str | None:
    """The literal a module-level `NAME = "value"` holds, for resolving a member by reference."""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Name)
                    and target.id == name
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                ):
                    return node.value.value
    return None


def extract_py(spec: PySet, policy: dict[str, str]) -> set[str]:
    tree = ast.parse(_read(spec.file))
    node = None
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == spec.symbol for t in stmt.targets
        ):
            node = stmt.value
    if node is None:
        raise ExtractError(f"{spec.file}: no module-level `{spec.symbol} = …`")

    # `frozenset({…})` and `set([…])` wrap the literal; a bare `{…}` is the literal.
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id not in {"frozenset", "set"}:
            raise ExtractError(f"{spec.file}: `{spec.symbol}` is a call to {node.func.id}(), and "
                               "this extractor only understands frozenset()/set() and a literal")
        node = node.args[0] if node.args else node
    elements = getattr(node, "elts", None)
    if elements is None:
        raise ExtractError(f"{spec.file}: `{spec.symbol}` is not a set/list literal")

    members: set[str] = set()
    for element in elements:
        if isinstance(element, ast.Constant) and isinstance(element.value, str):
            members.add(element.value)
        elif isinstance(element, ast.Constant) and element.value is None:
            if "None" not in policy:
                raise ExtractError(
                    f"{spec.file}: `{spec.symbol}` holds None and the pair does not declare what it "
                    "means. A None in a set of names is a policy, not a member — say which."
                )
        elif isinstance(element, ast.Name):
            value = _py_named_value(tree, element.id)
            if value is None:
                raise ExtractError(
                    f"{spec.file}: `{spec.symbol}` holds the name {element.id}, which is not a "
                    "module-level string constant in the same file — this extractor cannot resolve "
                    "it, and guessing is how a pair gets skipped silently."
                )
            members.add(value)
        else:
            raise ExtractError(
                f"{spec.file}: `{spec.symbol}` holds a {type(element).__name__} this extractor "
                "cannot classify. Read it before widening this rule."
            )
    if not members:
        raise ExtractError(f"{spec.file}: `{spec.symbol}` came out empty")
    return members


def extract_py_suffix(spec: PySuffixSweep) -> set[str]:
    """Every `"…<suffix>"` literal in the module, however it is used.

    Deliberately blunt: it reads the whole file rather than a list, so a column named in a
    `case()` expression counts the same as one named in a metric list. A sweep that found nothing
    fails, like every other extractor here — a renamed suffix must not read as agreement.
    """
    source = _read(spec.file)
    members = {m for m in _QUOTED.findall(source) if m.endswith(spec.suffix)}
    if not members:
        raise ExtractError(
            f"{spec.file}: no string literal ends in `{spec.suffix}` — either the columns were "
            "renamed or this sweep is aimed at the wrong file. Both are findings, not agreement."
        )
    return members


_QUOTED = re.compile(r'"([^"\n]+)"')


def extract_ts(spec: TsUnion | TsList | TsChain) -> set[str]:
    source = _read(spec.file)

    if isinstance(spec, TsUnion):
        match = re.search(
            rf"\btype\s+{re.escape(spec.name)}\s*=\s*((?:[^;]|\n)*?);", source
        )
        if not match:
            raise ExtractError(f"{spec.file}: no `type {spec.name} = …;`")
        body = match.group(1)
        if "|" not in body and body.count('"') < 2:
            raise ExtractError(f"{spec.file}: `{spec.name}` is not a union of string literals")
        members = set(_QUOTED.findall(body))

    elif isinstance(spec, TsList):
        match = re.search(
            rf"\b(?:const|let|var)\s+{re.escape(spec.name)}\b[^=]*=\s*(?:new\s+Set\s*\(\s*)?\[(.*?)\]",
            source,
            re.DOTALL,
        )
        if not match:
            raise ExtractError(f"{spec.file}: no `const {spec.name} … = [ … ]`")
        members = set(_QUOTED.findall(match.group(1)))

    else:
        start = source.find(f"function {spec.function}")
        if start == -1:
            raise ExtractError(f"{spec.file}: no `function {spec.function}`")

        # THE BODY, NOT THE PARAMETER LIST. Matching braces from the first `{` after the name lands
        # Matching braces from the first `{` after the name lands inside `(account: { … })` — an
        # inline parameter type — and the scan then ends before the body begins. Caught by this
        # file's own rule that an extractor finding nothing must FAIL: the first run reported "the
        # TsChain extractor found no members" rather than agreement.
        open_paren = source.index("(", start)
        depth = 0
        params_end = open_paren
        for index in range(open_paren, len(source)):
            if source[index] == "(":
                depth += 1
            elif source[index] == ")":
                depth -= 1
                if depth == 0:
                    params_end = index
                    break
        body_start = source.index("{", params_end)
        depth = 0
        end = body_start
        for index in range(body_start, len(source)):
            if source[index] == "{":
                depth += 1
            elif source[index] == "}":
                depth -= 1
                if depth == 0:
                    end = index
                    break
        body = source[body_start:end]
        members = set(
            re.findall(rf"{re.escape(spec.variable)}\s*===\s*\"([^\"\n]+)\"", body)
        )

    if not members:
        raise ExtractError(f"{spec.file}: the {type(spec).__name__} extractor found no members")
    return members


# ── The comparison ────────────────────────────────────────────────────────────────────────────


def main() -> int:
    failures: list[str] = []
    lines: list[str] = []

    for pair in PAIRS:
        try:
            py = (
                extract_py_suffix(pair.py)
                if isinstance(pair.py, PySuffixSweep)
                else extract_py(pair.py, pair.policy)
            )
            ts = extract_ts(pair.ts)
        except ExtractError as err:
            failures.append(f"{pair.name}: the extractor broke — {err}")
            continue

        allowed_extra = set(pair.ts_only)
        missing_in_ts = py - ts
        extra_in_ts = ts - py - allowed_extra
        stale_allowance = allowed_extra - ts

        if missing_in_ts:
            failures.append(
                f"{pair.name}: {sorted(missing_in_ts)} is in {pair.py.file} and not on the client "
                f"side ({pair.ts.file}). {pair.why}"
            )
        if extra_in_ts:
            failures.append(
                f"{pair.name}: {sorted(extra_in_ts)} is on the client side and the backend does not "
                f"know it. Either the backend gained it, or the pair needs a declared reason."
            )
        if stale_allowance:
            failures.append(
                f"{pair.name}: {sorted(stale_allowance)} is declared as a client-only value and is "
                "no longer there — delete the entry rather than leaving a stale exemption."
            )
        if not (missing_in_ts or extra_in_ts or stale_allowance):
            note = f" (+{sorted(allowed_extra)} client-only)" if allowed_extra else ""
            lines.append(f"  · {pair.name}: {len(py)} member(s) agree{note}")

    print(f"[paired-sets] {len(PAIRS)} declared pair(s):")
    for line in lines:
        print(line)
    for name, reason in NOT_COMPARED.items():
        print(f"  · NOT COMPARED — {name}: {reason}")

    if failures:
        print("\n[paired-sets] two files disagree about one set:")
        for failure in failures:
            print(f"      • {failure}")
        print(
            "\n    Both sides hold the same set by hand. Fix the one that moved, or — if the "
            "difference is deliberate — declare it in PAIRS with the reason."
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
