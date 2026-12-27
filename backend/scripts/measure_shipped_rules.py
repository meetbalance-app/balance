"""Measure each rule Balance ships against the reader's own truth (#1925): counts, never a value.

A shipped rule files without asking only where it measured at the line
(`automatic_filing.SHIPPED_RULES_AT_THE_LINE`): 100 % right over at least 50 rows, one error and it
asks (`automatic_filing.at_the_line`, the owner's decision of 4 October 2026, #1946). This prints, per
shipped rule as it ships now, the rows of a ledger it would decide on a fresh installation — the
engine's own rule stage (`categorization._evaluate_rule_stage`) over the ten rules alone, an answer the
engine refuses for its sign or for a category the ledger lacks left out, an internal transfer and a
hidden duplicate never read — and of those the rows a truth labels: how many, how many it agrees
with, and whether that is at the line.

WHAT IS TRUTH, as `scripts/measure_categorisation.py` reads it: the rows the reader filed by hand
(`is_manual_override`) and, with --truth, a sample the reader labelled (the label page's keuzes.json:
"onbekend" left out, "geen" a row the engine should have asked about). Where both label a row, the
sample wins. A correction is made where the engine was wrong more often than where it was right, so
the hand-filed rows understate a rule; the run prints each truth apart and the two together, and the
verdict reads the two together.

The ledger opens read-only and immutable (`file:…?mode=ro&immutable=1`), so nothing is written beside
it, and the run prints counts and the shipped patterns, which are Balance's own: never a name, a
description or an amount. Run as the service user, from the backend directory of the checkout:

    cd backend && setsid -w runuser -u balance -- .venv/bin/python -m scripts.measure_shipped_rules \\
        --ledger data/balance.db [--truth <the label page's keuzes.json>]

The last lines are `SHIPPED_RULES_AT_THE_LINE` as the run measured it, to paste into
`app/services/automatic_filing.py`.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

# THE CHECKOUT THIS FILE LIVES IN, before anything imports `app`: run as a file, `import app` would
# fall through to the virtualenv's editable install, another checkout.
_BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND))

if TYPE_CHECKING:
    from app.services.shipped_rules import ShippedRule

UNKNOWN, NONE = "onbekend", "geen"


@dataclass
class Figures:
    labelled: int = 0
    agreed: int = 0

    def add(self, right: bool) -> None:
        self.labelled += 1
        self.agreed += int(right)


def load_sample(path: Path) -> dict[str, str]:
    """The label page's file -> `{id: category}`, "geen" as the question, "onbekend" left out."""
    from app.core.constants import CAT_UNCATEGORIZED

    raw = json.loads(path.read_text(encoding="utf-8"))
    choices = raw.get("keuzes", raw) if isinstance(raw, dict) else {}
    return {str(i): CAT_UNCATEGORIZED if c == NONE else str(c) for i, c in choices.items() if c != UNKNOWN}


_ROWS = ("SELECT id, counterparty_name, description, counterparty_iban, amount, category_id, is_manual_override "
         "FROM transactions WHERE is_internal_transfer = 0")
_SHOWN_ROWS = _ROWS + " AND duplicate_of_id IS NULL"


def read_ledger(path: Path) -> tuple[list[sqlite3.Row], set[str], frozenset[str]]:
    """The rows the rule stage would see, the ledger's category ids, and its income category ids."""
    from app.models.category import KIND_INCOME

    con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    try:
        columns = {r[1] for r in con.execute("PRAGMA table_info(transactions)")}
        # A hidden duplicate is no row of its own; a copy older than the column has none.
        rows = con.execute(_SHOWN_ROWS if "duplicate_of_id" in columns else _ROWS).fetchall()
        categories = con.execute("SELECT id, kind FROM categories").fetchall()
    finally:
        con.close()
    return rows, {c["id"] for c in categories}, frozenset(c["id"] for c in categories if c["kind"] == KIND_INCOME)


@dataclass
class Measured:
    rule: ShippedRule
    decided: int = 0
    hand: Figures = field(default_factory=Figures)
    sample: Figures = field(default_factory=Figures)
    both: Figures = field(default_factory=Figures)

    @property
    def at_the_line(self) -> bool:
        from app.services.automatic_filing import at_the_line

        return at_the_line(self.both.labelled, self.both.agreed)


def measure(ledger: Path, sample: Mapping[str, str] | None = None) -> list[Measured]:
    """Per shipped rule as it ships now, in the order of `SHIPPED_RULES`: what it decides, and how right."""
    from app.models.rule import Rule
    from app.services.categorization import _evaluate_rule_stage, _sign_contradicts, compile_rules
    from app.services.shipped_rules import SHIPPED_RULES

    rows, known, income = read_ledger(ledger)
    rules = [Rule(id=i, pattern=s.pattern, match_field=s.match_field, category_id=s.category_id,
                  priority=s.priority, is_active=True) for i, s in enumerate(SHIPPED_RULES)]
    compiled = compile_rules(sorted(rules, key=lambda r: (-r.priority, r.id)))
    hand = {r["id"]: r["category_id"] for r in rows if r["is_manual_override"] and r["category_id"]}
    truths = {"hand": hand, "sample": dict(sample or {}), "both": {**hand, **(sample or {})}}
    out = [Measured(s) for s in SHIPPED_RULES]
    for row in rows:
        tx: Any = SimpleNamespace(**dict(row))  # a row, read as the stage reads a transaction
        answer = _evaluate_rule_stage(tx, compiled)
        if not answer.matched or answer.category_id not in known or \
                _sign_contradicts(answer.category_id, row["amount"], income):
            continue
        measured = out[(answer.detail or {})["rule_id"]]
        measured.decided += 1
        for name, truth in truths.items():
            if row["id"] in truth:
                getattr(measured, name).add(truth[row["id"]] == answer.category_id)
    return out


def _cell(f: Figures) -> str:
    return f"{f.agreed} of {f.labelled} right"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Measure each rule Balance ships against the reader's own truth.")
    ap.add_argument("--ledger", required=True, type=Path, help="the SQLite ledger (opened read-only, immutable)")
    ap.add_argument("--truth", type=Path, help="the label page's keuzes.json, kept outside the repository")
    args = ap.parse_args(argv)
    if not args.ledger.is_file():
        print(f"NOT RUN — no ledger at {args.ledger.name}")
        return 2
    sample = load_sample(args.truth) if args.truth else None
    results = measure(args.ledger, sample)
    from app.services.automatic_filing import LINE_ROWS

    print(f"[shipped rules] the line: at least {LINE_ROWS} rows, none wrong; hand-filed rows and sample together")
    print("category | field | decided | hand-filed | sample | together | verdict")
    for m in results:
        print(f"{m.rule.category_id} | {m.rule.match_field} | {m.decided} | {_cell(m.hand)} | "
              f"{_cell(m.sample) if sample is not None else 'no sample'} | {_cell(m.both)} | "
              f"{'AT THE LINE' if m.at_the_line else 'under'}")
    print("SHIPPED_RULES_AT_THE_LINE: Final[frozenset[tuple[str, str]]] = frozenset({")
    for m in results:
        if m.at_the_line:
            print(f"    ({m.rule.pattern!r}, {m.rule.match_field!r}),  # {m.rule.category_id}")
    print("})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
