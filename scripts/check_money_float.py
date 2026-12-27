#!/usr/bin/env python3
"""No float on a money path: a count per file that may only fall (#1845, ADR-0045).

WHY THIS EXISTS. ADR-0045 supersedes ADR-0003: an amount becomes a whole number of minor units in
the database and a `Money` with a `Decimal` in Python, rounded once per figure. The money paths
are converted module by module (#1849), and until the contract step (#1852) ADR-0003 still governs
the code that has not been converted. This gate counts what is left of the float, per file and
per kind, and holds each count to `money_float_baseline.json`. A converted module lowers its
count; a new float on a money path raises one and fails here. At the contract step every count is
zero.

WHAT IT COUNTS, by walking the syntax tree of the money modules (`MONEY_MODULES`, the #1811 plan's
list) and of every file under `backend/app/schemas/`:

    annotation   a `float` or `FiniteFloat` annotation — alone, optional, or inside a list, dict
                 or tuple — on a field, a variable, a parameter or a function's return
    float_call   `float(x)`: an amount read into a float
    round2       `round(x, 2)`, or a round to a number of digits that is not a literal: a figure
                 rounded to the cent
    epsilon      a read of `MONEY_EPSILON`, the tolerance a float comparison needs
    unconverted  a use of `to_float_for_unconverted`, the one door from an exact amount back to a
                 float (#1848): counted in every file under `backend/app`, listed or not, because
                 the name says what it carries (#1995)

Each is judged by the name it carries: the field, the parameter, the function, or what is
converted or rounded (`row.amount`, `payload["amount"]`, `total or 0`). A name that says it is not
an amount — a percentage, a ratio, a share, a score, a quantity, a count, a position, a length
of time, a size in megabytes or gigabytes, or an angle (`NOT_MONEY`) — is not counted, because
ADR-0045 lets those stay float; a name that also says it is an amount (`MONEY_WORDS`) is cleared
only by a not-money word after its last money word, outside a `per` (`share_price` and
`cost_per_share` count, `budget_used_pct` does not; #2986). An exchange rate is counted: ADR-0045 keeps the ECB quotation as
exact decimal text. An expression without one name to judge by counts, and so does a function
that returns a tuple holding a float: its name speaks for one value and the tuple hands back
several (`_finalize_amount_sign -> tuple[float, bool]` returns the amount). `float("nan")` and
`float(0)` are sentinels, not amounts. Of the wire serializer's file only the serializer itself
(`WIRE_SERIALIZERS`) is left out; the rest of that file counts like any schema.

ON A LINE OF ITS OWN, not held to the baseline: the uses of the not-money aliases
(`NOT_MONEY_ALIASES`), the types a wire field takes when its number is a ratio, a score, a
quantity, a trace's value, an exchange rate or a mixed value rather than an amount (#1850). A field
typed so is no float annotation, so it leaves the count above; the line keeps it in sight, because
an amount typed as a `Ratio` would leave the count the same way. Counted by name, so the line
reads 0 before the aliases exist.

WHAT IT CANNOT SEE, so a green run is not read as more than it is: a name that does not say what
it holds (an amount called `share` is missed, a percentage called `value` is counted); a cent rounded
as `round(x * 100) / 100` or with `math` or `Decimal`; a module that computes with money and is not
on the list; and the models, whose `Float` columns leave by migration at the contract step.

REPORT MODE. It fails only when a count rises above the baseline, the baseline rose without a
reason (below), a listed module is gone, or the baseline is missing; it prints the counts on every run; a fall passes and says how to lower the
baseline (`--lower`, which writes the lower counts and refuses while any count is above them).

A BASELINE RAISED IN THE SAME CHANGE IS RED (#1995). The counts are held to the baseline, and the
baseline to what it held where this branch left `origin/main`: a count higher there fails unless a
commit on the branch says why, one line per count (`*` for every file of a kind):

    Baseline-raised: backend/app/services/fx.py annotation: the reason, in three words or more

A clone that cannot name that point says NOT RUN (exit 66, the preflight's status for it).

Runs standalone (stdlib only):
    python3 scripts/check_money_float.py            # the gate
    python3 scripts/check_money_float.py --list     # the count of every file
    python3 scripts/check_money_float.py --lower    # write the counts that fell into the baseline
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import warnings
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BASELINE = Path(__file__).resolve().parent / "money_float_baseline.json"
SCHEMAS = "backend/app/schemas"
#: The one schema file that turns a `Money` into a JSON number on purpose (ADR-0045: numbers on the
#: wire for the app), and the functions and the class in it that do: their `float` is that
#: conversion, not an amount kept as a float. The rest of the file counts.
WIRE_SERIALIZER = "backend/app/schemas/money.py"
WIRE_SERIALIZERS = frozenset(
    {"_exact_number", "money_number", "_amount_number", "_rate_number", "_DecimalNumber"}
)
#: Where `to_float_for_unconverted` is defined: its own name there is no use of it.
MONEY_CORE = "backend/app/core/money.py"
BACKEND_APP = "backend/app"
UNCONVERTED = "to_float_for_unconverted"
#: The point a baseline is compared with (#1995), and the status of a clone that cannot name it.
BASE = "origin/main"
NOT_RUN_EXIT = 66
RAISED = re.compile(r"^[ \t]*Baseline-raised:[ \t]*(\S+)[ \t]+(\w+)[ \t]*:[ \t]*(.*?)[ \t]*$", re.I | re.M)

#: The money modules: every backend module that computes with amounts, as counted for the #1811
#: plan (point 1), STOP-listed or not, plus the NaN helpers and the tolerance's home. A module that
#: starts computing with money joins this list; a converted one stays on it, at zero.
MONEY_MODULES: tuple[str, ...] = (
    "backend/app/core/constants.py",
    # The STOP-listed money paths.
    "backend/app/services/account_balances.py",
    "backend/app/services/buffer.py",
    "backend/app/services/card_balance.py",
    "backend/app/services/cashflow.py",
    "backend/app/services/crypto_service.py",
    "backend/app/services/fx.py",
    "backend/app/services/fx_disclosure.py",
    "backend/app/services/money_agg.py",
    "backend/app/services/net_worth.py",
    "backend/app/services/same_booking.py",
    "backend/app/services/sync_extractors.py",
    "backend/app/services/sync_service.py",
    "backend/app/services/transfer_matcher.py",
    "backend/app/api/v1/endpoints/accounts.py",
    "backend/app/api/v1/endpoints/system.py",
    "backend/app/api/v1/endpoints/transactions.py",
    # The money paths the STOP list gained for the build (#1845).
    "backend/app/services/budget_envelopes.py",
    "backend/app/services/budget_rollover.py",
    "backend/app/services/forecast.py",
    "backend/app/services/money_nan.py",
    "backend/app/services/net_worth_history.py",
    "backend/app/services/recurring_expenses.py",
    "backend/app/services/report_planner.py",
    "backend/app/services/safe_to_spend.py",
    "backend/app/api/v1/endpoints/_dashboard_helpers.py",
    "backend/app/api/v1/endpoints/dashboard.py",
    "backend/app/api/v1/endpoints/dashboard_reports.py",
    "backend/app/api/v1/endpoints/dashboard_trends.py",
    # The other services that compute with amounts.
    "backend/app/services/age_of_money.py",
    "backend/app/services/alerts.py",
    "backend/app/services/assistant.py",
    "backend/app/services/assistant_agent.py",
    "backend/app/services/budget_planned.py",
    "backend/app/services/copilot_digest.py",
    "backend/app/services/duplicate_pairs.py",
    "backend/app/services/duplicate_suspects.py",
    "backend/app/services/exact_figures.py",
    "backend/app/services/financial_health.py",
    "backend/app/services/insight_why.py",
    "backend/app/services/insights.py",
    "backend/app/services/insights_page.py",
    "backend/app/services/insights_years.py",
    "backend/app/services/investments_trace.py",
    "backend/app/services/measured_series.py",
    "backend/app/services/observed_months.py",
    "backend/app/services/price_index.py",
    "backend/app/services/questions.py",
    "backend/app/services/reconciliation.py",
    "backend/app/services/recurring_income.py",
    "backend/app/services/report_workbook.py",
    "backend/app/services/salary_cycle.py",
    "backend/app/services/transaction_search.py",
    "backend/app/services/transfer_candidates.py",
    # The readers, where an amount arrives as text.
    "backend/app/services/bank_importers.py",
    "backend/app/services/bank_statement_import.py",
    "backend/app/services/ofx_statement.py",
    "backend/app/services/receipt_ocr.py",
    "backend/app/services/receipt_parser.py",
    "backend/app/services/simplefin.py",
    "backend/app/services/simplefin_sync.py",
    "backend/app/services/source_line.py",
    "backend/app/services/statement_formats.py",
    # The other endpoints that compute with amounts.
    "backend/app/api/v1/endpoints/assets.py",
    "backend/app/api/v1/endpoints/budgets.py",
    "backend/app/api/v1/endpoints/categories.py",
    "backend/app/api/v1/endpoints/counterparties.py",
    "backend/app/api/v1/endpoints/investments.py",
    "backend/app/api/v1/endpoints/milestones.py",
    "backend/app/api/v1/endpoints/reports.py",
)

KINDS = ("annotation", "float_call", "round2", "epsilon", "unconverted")
LABELS = {
    "annotation": "float annotation(s)",
    "float_call": "float() call(s)",
    "round2": "round to the cent",
    "epsilon": "MONEY_EPSILON read(s)",
    "unconverted": "to_float_for_unconverted use(s)",
}

FLOAT_TYPES = frozenset({"float", "FiniteFloat"})

#: The words of a name that say it is not an amount, as ADR-0045 lets it stay float: percentages,
#: ratios, scores, quantities, counts, positions, lengths of time, sizes and angles. Not `rate`: an
#: exchange rate becomes exact decimal text under ADR-0045, and a savings rate is an amount per
#: month. A name is split on `_` and judged by its words, so `share_pct`, `runway_months` and
#: `avg_ms` stay out.
NOT_MONEY = frozenset(
    {
        "pct", "percent", "percentage", "ratio", "share", "fraction", "factor", "multiplier",
        "score", "confidence", "similarity", "precision", "recall", "proxy", "weight", "coverage",
        "progress", "probability", "quantity", "qty", "count", "len", "index",
        "latitude", "longitude", "lat", "lon", "lng", "sign",
        "ms", "seconds", "minutes", "hours", "days", "weeks", "months", "years", "uptime",
        # A size in megabytes: the database a vacuum shrank (`size_before_mb`, Settings -> System).
        "mb",
        # A size in gigabytes, so a disk figure reads the same whichever unit it is given in.
        "gb",
        # An angle in degrees: the receipt reader's deskew (`best_angle`).
        "angle",
    }
)

#: The not-money aliases (#1850, defined in `schemas/money.py`): what a wire number is typed as
#: when it is a ratio, a score, a quantity, a trace's value, an exchange rate or a mixed value.
#: Their uses are reported on a line of their own (the module docstring says why).
NOT_MONEY_ALIASES: tuple[str, ...] = (
    "Ratio", "Score", "Quantity", "TraceValue", "RateNumber", "Mixed",
)


#: The words of a name that say it IS an amount. One not-money word no longer clears a name that
#: also holds one of these (#2986): `share_price` is a price and `cost_per_share` a cost, though
#: `share` is in NOT_MONEY. Such a name is cleared only when a not-money word follows its last money
#: word (`budget_used_pct`, `amount_share`), and what follows `per` is left out, because an amount
#: per something is still an amount.
MONEY_WORDS = frozenset(
    {
        "amount", "amounts", "price", "prices", "cost", "costs", "total", "totals",
        "balance", "balances", "sum", "fee", "fees", "spend", "spent", "income", "expense",
        "expenses", "payment", "payments", "salary", "cash", "money", "debt", "worth", "cents",
    }
)


def not_money(name: str) -> bool:
    words = [word for word in name.lower().split("_") if word]
    if "per" in words[1:]:
        words = words[: words.index("per", 1)]
    last_money = max((i for i, word in enumerate(words) if word in MONEY_WORDS), default=-1)
    return any(word in NOT_MONEY for word in words[last_money + 1 :])


def _names_float(annotation: ast.expr | None) -> bool:
    if annotation is None:
        return False
    for node in ast.walk(annotation):
        if isinstance(node, ast.Name) and node.id in FLOAT_TYPES:
            return True
        if isinstance(node, ast.Attribute) and node.attr in FLOAT_TYPES:
            return True
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search(
            r"\b(?:float|FiniteFloat)\b", node.value
        ):
            return True
    return False


def _subject(node: ast.expr) -> str | None:
    """The name an expression is judged by, or None when it has no one name."""
    while True:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return node.attr
        if isinstance(node, ast.Subscript):
            key = node.slice
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                return key.value
            node = node.value
        elif isinstance(node, ast.BoolOp):
            node = node.values[0]
        elif isinstance(node, ast.UnaryOp):
            node = node.operand
        elif isinstance(node, ast.Call) and node.args:
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "get":
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    return first.value
                return None
            if isinstance(func, ast.Name) and func.id in {"abs", "float", "sum", "str"}:
                node = node.args[0]
            else:
                return None
        else:
            return None


def _counts_as_money(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant):
        return False
    subject = _subject(node)
    return subject is None or not not_money(subject)


def parse(text: str) -> ast.Module:
    """The syntax tree, without the warnings a newer Python prints about the source's escapes."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        return ast.parse(text)


def _returns_tuple(returns: ast.expr | None) -> bool:
    """True for a `tuple[...]` return, alone or in a union; a tuple inside a dict's key is not one."""
    if isinstance(returns, ast.BinOp) and isinstance(returns.op, ast.BitOr):
        return _returns_tuple(returns.left) or _returns_tuple(returns.right)
    if not isinstance(returns, ast.Subscript):
        return False
    name = getattr(returns.value, "id", None) or getattr(returns.value, "attr", None)
    if name in {"Optional", "Union"}:
        parts = returns.slice.elts if isinstance(returns.slice, ast.Tuple) else [returns.slice]
        return any(_returns_tuple(part) for part in parts)
    return name in {"tuple", "Tuple"}


def _top_names(top: ast.stmt) -> set[str]:
    """The names a top-level statement defines: a function, a class, or what an assignment binds."""
    if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {top.name}
    targets = top.targets if isinstance(top, ast.Assign) else [top.target] if isinstance(top, ast.AnnAssign) else []
    return {target.id for target in targets if isinstance(target, ast.Name)}


def walk_outside(tree: ast.Module, skip: frozenset[str]) -> list[ast.AST]:
    """Every node of a module but those inside a top-level function, class or assignment named in
    `skip`: an exemption that names a place, not a file (shared with check_base_currency_read.py)."""
    kept: list[ast.AST] = [tree]
    for top in tree.body:
        if not _top_names(top) & skip:
            kept.extend(ast.walk(top))
    return kept


def count_source(text: str, skip: frozenset[str] = frozenset()) -> dict[str, int]:
    """Kind -> how many, for one module's source; kinds with none are left out."""
    counts = dict.fromkeys(KINDS, 0)
    for node in walk_outside(parse(text), skip):
        if isinstance(node, ast.AnnAssign):
            target = node.target
            name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", "")
            if _names_float(node.annotation) and not not_money(name):
                counts["annotation"] += 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _names_float(node.returns) and (_returns_tuple(node.returns) or not not_money(node.name)):
                counts["annotation"] += 1
            args = node.args
            for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg):
                if arg is not None and _names_float(arg.annotation) and not not_money(arg.arg):
                    counts["annotation"] += 1
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "float" and node.args and _counts_as_money(node.args[0]):
                counts["float_call"] += 1
            elif node.func.id == "round" and node.args:
                digits = node.args[1] if len(node.args) > 1 else next(
                    (kw.value for kw in node.keywords if kw.arg == "ndigits"), None
                )
                to_cent = digits is not None and not (
                    isinstance(digits, ast.Constant) and digits.value != 2
                )
                if to_cent and _counts_as_money(node.args[0]):
                    counts["round2"] += 1
        elif isinstance(node, ast.Name) and node.id == "MONEY_EPSILON":
            if isinstance(node.ctx, ast.Load):
                counts["epsilon"] += 1
        elif isinstance(node, ast.Attribute) and node.attr == "MONEY_EPSILON":
            counts["epsilon"] += 1
        name = node.id if isinstance(node, ast.Name) else getattr(node, "attr", None)
        if name == UNCONVERTED and isinstance(getattr(node, "ctx", None), ast.Load):
            counts["unconverted"] += 1
    return {kind: n for kind, n in counts.items() if n}


def _annotations(tree: ast.Module) -> list[ast.expr]:
    """Every annotation in a module: of a field or a variable, a parameter, a function's return."""
    found: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign):
            found.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            arguments = (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg)
            found.extend(a.annotation for a in arguments if a is not None and a.annotation)
            if node.returns is not None:
                found.append(node.returns)
    return found


def count_aliases(text: str) -> dict[str, int]:
    """Alias -> how many uses, for one module's source: every read of its name, and a string
    annotation that names it. An import is no use."""
    counts = dict.fromkeys(NOT_MONEY_ALIASES, 0)
    tree = parse(text)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            name = node.id if isinstance(node, ast.Name) else node.attr
            if name in counts:
                counts[name] += 1
    for annotation in _annotations(tree):
        for node in ast.walk(annotation):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                for word in re.findall(r"\w+", node.value):
                    if word in counts:
                        counts[word] += 1
    return counts


def _files() -> tuple[list[str], list[str]]:
    """(scanned, missing): the listed modules and every schema file, and the listed ones gone."""
    missing = [path for path in MONEY_MODULES if not (REPO_ROOT / path).is_file()]
    schemas = sorted(path.relative_to(REPO_ROOT).as_posix() for path in (REPO_ROOT / SCHEMAS).rglob("*.py"))
    scanned = sorted({*(p for p in MONEY_MODULES if p not in missing), *schemas})
    return scanned, missing


def measure() -> dict[str, dict[str, int]]:
    """File -> kind -> count, for every scanned file with anything to count, and for every other
    file under `backend/app` that uses `to_float_for_unconverted`."""
    scanned = set(_files()[0])
    others = {p.relative_to(REPO_ROOT).as_posix() for p in (REPO_ROOT / BACKEND_APP).rglob("*.py")}
    counts: dict[str, dict[str, int]] = {}
    for path in sorted((scanned | others) - {MONEY_CORE}):
        text = (REPO_ROOT / path).read_text(encoding="utf-8")
        found = count_source(text, WIRE_SERIALIZERS if path == WIRE_SERIALIZER else frozenset())
        if path not in scanned:
            found = {kind: n for kind, n in found.items() if kind == "unconverted"}
        if found:
            counts[path] = found
    return counts


def measure_aliases() -> dict[str, int]:
    """Alias -> how many uses, over every scanned file."""
    counts = dict.fromkeys(NOT_MONEY_ALIASES, 0)
    for path in _files()[0]:
        for name, n in count_aliases((REPO_ROOT / path).read_text(encoding="utf-8")).items():
            counts[name] += n
    return counts


# -- The ratchet: shared with check_base_currency_read.py ------------------------------------------


def read_baseline(path: Path) -> dict[str, dict[str, int]] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError):
        return None


def write_baseline(path: Path, counts: dict[str, dict[str, int]]) -> None:
    try:
        note = json.loads(path.read_text(encoding="utf-8")).get("_", "")
    except (OSError, ValueError):
        note = ""
    data = {"_": note, "files": {f: dict(sorted(k.items())) for f, k in sorted(counts.items())}}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def changes(
    current: dict[str, dict[str, int]], baseline: dict[str, dict[str, int]]
) -> list[tuple[str, str, int, int]]:
    """(file, kind, was, now) for every count that differs."""
    found: list[tuple[str, str, int, int]] = []
    for path in sorted({*current, *baseline}):
        now_kinds = current.get(path, {})
        was_kinds = baseline.get(path, {})
        for kind in sorted({*now_kinds, *was_kinds}):
            now, was = now_kinds.get(kind, 0), was_kinds.get(kind, 0)
            if now != was:
                found.append((path, kind, was, now))
    return found


def compare(
    current: dict[str, dict[str, int]], baseline: dict[str, dict[str, int]]
) -> tuple[list[str], list[str]]:
    """(rises, falls) as `file · kind: was → now` lines."""
    lines = [(f"{path} · {kind}: {was} → {now}", now > was) for path, kind, was, now in changes(current, baseline)]
    return [line for line, up in lines if up], [line for line, up in lines if not up]


def _git(cwd: Path, *args: str) -> str | None:
    """Git's output, or None when it fails or is not there."""
    try:
        done = subprocess.run(  # list-form, no shell; args are constants and git refs
            ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def base_and_reasons(
    baseline_path: Path,
) -> tuple[dict[str, dict[str, int]], dict[tuple[str, str], str]]:
    """The baseline as it stood where this branch left `origin/main`, and the reasons the commits
    since give for a rise, keyed by (file or `*`, kind). LookupError when that point has no name."""
    here = baseline_path.parent
    base = (_git(here, "merge-base", BASE, "HEAD") or "").strip()
    if not base:
        raise LookupError(f"{BASE} does not resolve in this clone, or shares no commit with HEAD")
    shown = _git(here, "show", f"{base}:./{baseline_path.name}")
    try:
        was = json.loads(shown)["files"] if shown is not None else {}
    except (ValueError, KeyError, TypeError) as exc:
        raise LookupError(f"{baseline_path.name} at {base[:9]} cannot be read ({exc})") from exc
    reasons: dict[tuple[str, str], str] = {}
    for path, kind, why in RAISED.findall(_git(here, "log", "--format=%B", f"{base}..HEAD") or ""):
        if len(why.split()) >= 3:
            reasons[(path, kind)] = why
    return was, reasons


def totals(counts: dict[str, dict[str, int]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for kinds in counts.values():
        for kind, n in kinds.items():
            out[kind] = out.get(kind, 0) + n
    return out


def ratchet(
    tag: str,
    script: str,
    current: dict[str, dict[str, int]],
    baseline_path: Path,
    argv: list[str],
    rise_advice: str,
) -> int:
    """Compare, report and (with --lower) write; the exit code of the gate."""
    baseline = read_baseline(baseline_path)
    if baseline is None:
        print(
            f"[{tag}] no baseline at {baseline_path.name}: a count compared against nothing would "
            "pass by default"
        )
        return 1
    rises, falls = compare(current, baseline)
    if "--list" in argv:
        for path, kinds in sorted(current.items()):
            print(f"  {path}: " + ", ".join(f"{kind} {n}" for kind, n in sorted(kinds.items())))
    if rises:
        print(f"[{tag}] {len(rises)} count(s) rose above the baseline:")
        for line in rises:
            print(f"  {line}")
        print(rise_advice)
        if "--lower" in argv:
            print(f"[{tag}] --lower writes only lower counts; nothing was written")
        return 1
    if falls:
        if "--lower" in argv:
            write_baseline(baseline_path, current)
            print(f"[{tag}] {len(falls)} count(s) fell; {baseline_path.name} now holds them:")
            for line in falls:
                print(f"  {line}")
        else:
            print(f"[{tag}] {len(falls)} count(s) fell below the baseline — lower it, it only comes down:")
            for line in falls:
                print(f"  {line}")
            print(f"  python3 {script} --lower")
    try:
        was, reasons = base_and_reasons(baseline_path)
    except LookupError as why:
        print(f"NOT RUN — {why}, so whether {baseline_path.name} rose cannot be told: git fetch origin main")
        return NOT_RUN_EXIT
    unexplained: list[str] = []
    for path, kind, before, after in changes(baseline, was):
        if after < before:
            continue
        line = f"{path} · {kind}: {before} → {after}"
        why = reasons.get((path, kind)) or reasons.get(("*", kind))
        if why:
            print(f"[{tag}] the baseline rose with a reason: {line} — {why}")
        else:
            unexplained.append(line)
    if unexplained:
        print(f"[{tag}] {baseline_path.name} rose above what {BASE} holds, and no commit says why:")
        for line in unexplained:
            print(f"  {line}")
        print(
            "A baseline only comes down. If a count must rise, say why in the commit that raises it,\n"
            "one line per count (`*` for every file of a kind), the reason three words or more:\n"
            "  Baseline-raised: <file> <kind>: <the reason>"
        )
        return 1
    return 0


def main(argv: list[str]) -> int:
    missing = _files()[1]
    if missing:
        print("[money-float] listed money module(s) not in the tree — take them off MONEY_MODULES:")
        for path in missing:
            print(f"  {path}")
        return 1
    current = measure()
    summed = totals(current)
    print(
        f"[money-float] {len(current)} file(s) on a money path hold "
        + ", ".join(f"{summed.get(kind, 0)} {LABELS[kind]}" for kind in KINDS)
        + f" — {sum(summed.values())} in all; ADR-0045 brings it to 0 at #1852"
    )
    aliases = measure_aliases()
    print(
        f"[money-float] {sum(aliases.values())} use(s) of a not-money alias, typed so on purpose "
        "and not counted above: " + ", ".join(f"{name} {n}" for name, n in aliases.items())
    )
    code = ratchet(
        "money-float",
        "scripts/check_money_float.py",
        current,
        BASELINE,
        argv,
        "An amount is `Money` (a Decimal with its currency) under ADR-0045, and a module not yet\n"
        "converted keeps what it has without adding to it (ADR-0003). If the name is not an amount\n"
        "(a percentage, a ratio, a quantity), say so in the name, or add its word to NOT_MONEY\n"
        "with a reason.",
    )
    print(
        "  NOT COVERED: a name that does not say what it holds, a cent rounded without round(),\n"
        "  a money module off the list, and the models' Float columns (#1852)."
    )
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
