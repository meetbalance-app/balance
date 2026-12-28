#!/usr/bin/env python3
"""The base currency is read, not assumed: a count per file that may only fall (#1845, ADR-0045).

WHY THIS EXISTS. ADR-0045 gives every installation a base currency of its own, chosen at the first
start from the country and fixed once the ledger holds data. The code assumed the euro instead: a
`"EUR"` written into a default, a fallback or a comparison, and the `BASE_CURRENCY` constant of
`fx`. Each of those becomes a read of the setting (#1851). This gate counts what is left, per file,
and holds each count to `base_currency_baseline.json`: a place that reads the setting lowers it, a
new `"EUR"` raises it and fails here.

WHAT IT COUNTS:

    eur_literal     backend/app: a string that is exactly "EUR" (the syntax tree, so a docstring
                    or a comment that names the euro is prose, not code);
                    frontend/src: a quoted "EUR", 'EUR' or `EUR` on a line that is not a comment
    base_currency   a use of the name `BASE_CURRENCY`, in either tree
    euro_sign       backend/app: each € inside a string that is not a docstring — a text that
                    writes the euro in front of an amount whatever the base is (#1875)

Not counted: the money core (`MONEY_CORE`), where the base is read and the currencies' decimals
live; the tests; and the places listed in `FIXED`, where the euro stays on purpose, each with its
reason: a function, a class or a constant of a file, never the whole file. The same list is prose in docs/rules/backend-architecture.md, "What stays fixed on purpose".

WHAT IT CANNOT SEE, so a green run is not read as more than it is: the euro spelled another way
(`"eur"`, a `€` in the frontend, a `*_eur` name, `to_eur`), an amount in euros with no currency beside it (a
threshold, a stored snapshot), and a frontend string built from pieces.

REPORT MODE. It fails only when a count rises above the baseline or the baseline is missing; it
prints the counts on every run; a fall passes and says how to lower the baseline (`--lower`).

Runs standalone (stdlib only):
    python3 scripts/check_base_currency_read.py            # the gate
    python3 scripts/check_base_currency_read.py --list     # the count of every file
    python3 scripts/check_base_currency_read.py --lower    # write the counts that fell
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_money_float as money_float  # noqa: E402 — the sibling gate, on the path above

REPO_ROOT = Path(__file__).resolve().parents[1]
BASELINE = Path(__file__).resolve().parent / "base_currency_baseline.json"

BACKEND = "backend/app/"
FRONTEND = "frontend/src/"
FRONTEND_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs")

#: The money core (#1846): the one place the base is read and a currency's decimals are known.
MONEY_CORE = frozenset({"backend/app/core/money.py", "frontend/src/lib/money.ts"})

#: Where the euro stays on purpose, and why: a file and the top-level names in it (a function, a
#: class, a constant) that hold it. A place is fixed, not a file: a new "EUR" elsewhere in the same
#: file counts (#1995). Keep the reason: a place without one is a place nobody can say is needed.
FIXED: dict[str, tuple[frozenset[str], str]] = {
    "backend/app/core/currency_sign.py": (
        frozenset({"_SIGN"}),
        "the sign each currency is written with in an English sentence: a fact about the euro, not "
        "an assumption of the base (#1875)",
    ),
    "backend/app/core/region.py": (
        frozenset({"default_currency"}),
        "the country table's last fallback: a country the table lacks totals in euros, as ADR-0045 "
        "chooses for a country whose currency the ECB does not publish",
    ),
    "backend/app/models/money_minor_triggers.py": (
        frozenset({"ABSENT_BASE"}),
        "the money twins' triggers after a create_all (#1849) read a database without the "
        "base-currency setting as the euro: the rule of migration 4f7a2c9e1b85, whose trigger text "
        "this file holds to the character",
    ),
    "backend/app/schemas/region.py": (
        frozenset({"InstallationRegion", "RegionOptions"}),
        "the OpenAPI examples of the region endpoint, a Dutch installation",
    ),
    "backend/app/services/demo_data.py": (
        frozenset({"_build_dataset"}),
        "the Dutch demo household: its accounts, rows and stories are in euros",
    ),
    "backend/app/services/demo_household_tight.py": (
        frozenset({"build_tight_dataset"}),
        "the recorded demo's Dutch household, in euros as the other one",
    ),
    "backend/app/services/receipt_parser.py": (
        frozenset({"_AMOUNT_TOKEN_RE", "_CURRENCY_RE", "_CURRENCY_MARKS"}),
        "the currency a receipt names by its symbol: € is the euro",
    ),
}

KINDS = ("eur_literal", "base_currency", "euro_sign")
LABELS = {
    "eur_literal": '"EUR" literal(s)',
    "base_currency": "BASE_CURRENCY use(s)",
    "euro_sign": "€ sign(s) in a string",
}

QUOTED_EUR = re.compile(r"""(["'`])EUR\1""")
BASE_NAME = re.compile(r"\bBASE_CURRENCY\b")
COMMENT = re.compile(r"^\s*(?://|/\*|\*)")


def _is_test(path: str) -> bool:
    return (
        re.search(r"\.(?:test|spec)\.[a-z]+$", path) is not None
        or "/__tests__/" in path
        or path.startswith("frontend/src/test/")
        or Path(path).name.startswith("test_")
    )


def _counted(path: str) -> bool:
    return (
        (path.startswith(BACKEND) and path.endswith(".py"))
        or (path.startswith(FRONTEND) and path.endswith(FRONTEND_SUFFIXES))
    ) and not (_is_test(path) or path in MONEY_CORE)


def _docstrings(tree: ast.Module) -> set[int]:
    """The strings that are a module's, a class's or a function's docstring: prose, not output."""
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def count_python(text: str, fixed: frozenset[str] = frozenset()) -> dict[str, int]:
    counts = dict.fromkeys(KINDS, 0)
    tree = money_float.parse(text)
    prose = _docstrings(tree)
    for node in money_float.walk_outside(tree, fixed):
        if isinstance(node, ast.Constant) and node.value == "EUR":
            counts["eur_literal"] += 1
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose:
            counts["euro_sign"] += node.value.count("€")
        elif (isinstance(node, ast.Name) and node.id == "BASE_CURRENCY") or (
            isinstance(node, ast.Attribute) and node.attr == "BASE_CURRENCY"
        ):
            counts["base_currency"] += 1
    return {kind: n for kind, n in counts.items() if n}


def count_script(text: str) -> dict[str, int]:
    counts = dict.fromkeys(KINDS, 0)
    for line in text.splitlines():
        if COMMENT.match(line):
            continue
        counts["eur_literal"] += len(QUOTED_EUR.findall(line))
        counts["base_currency"] += len(BASE_NAME.findall(line))
    return {kind: n for kind, n in counts.items() if n}


def _files() -> list[str]:
    """Tracked and new (untracked, not ignored) files: a literal in a file not yet added counts."""
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "--cached", "--others", "--exclude-standard",
         BACKEND, FRONTEND],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    return sorted(p for p in set(out) if (REPO_ROOT / p).is_file())


def measure() -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    for path in _files():
        if not _counted(path):
            continue
        text = (REPO_ROOT / path).read_text(encoding="utf-8", errors="replace")
        fixed = FIXED[path][0] if path in FIXED else frozenset()
        found = count_python(text, fixed) if path.endswith(".py") else count_script(text)
        if found:
            counts[path] = found
    return counts


def main(argv: list[str]) -> int:
    current = measure()
    summed = money_float.totals(current)
    print(
        f"[base-currency] {len(current)} file(s) assume the base: "
        + ", ".join(f"{summed.get(kind, 0)} {LABELS[kind]}" for kind in KINDS)
        + f" — {sum(len(names) for names, _ in FIXED.values())} place(s) fixed on purpose; ADR-0045 reads the base instead (#1851)"
    )
    code = money_float.ratchet(
        "base-currency",
        "scripts/check_base_currency_read.py",
        current,
        BASELINE,
        argv,
        "The base currency is the installation's (ADR-0045): read it from the setting rather than\n"
        "writing the euro in. If the euro stays here on purpose, add the place to FIXED with its\n"
        "reason and to docs/rules/backend-architecture.md, 'What stays fixed on purpose'.",
    )
    print(
        "  NOT COVERED: the euro spelled another way ('eur', a '€' in the frontend, a *_eur name,\n"
        "  to_eur), an amount stored in euros without a currency beside it, and a string built\n"
        "  from pieces."
    )
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
