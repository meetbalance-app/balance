"""The measurement that decides which rules Balance ships file without asking (#1925).

`scripts.measure_shipped_rules` reads a ledger read-only and prints, per shipped rule, the rows it
decides and how often the reader's truth agrees, and whether that is at the line: at least 50 rows,
none wrong (#1946). Here on a small ledger of this test's own, with the columns the script reads.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from scripts import measure_shipped_rules as m


def _ledger(path: Path, rows: list[tuple[str, str, str, float, str, int, int]]) -> Path:
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE categories (id TEXT PRIMARY KEY, kind TEXT)")
        con.executemany("INSERT INTO categories VALUES (?, ?)", [
            ("cat_groceries", "expense"), ("cat_tax", "expense"), ("cat_salary", "income"),
            ("cat_shopping", "expense"), ("cat_uncategorized", "expense"),
        ])
        con.execute("CREATE TABLE transactions (id TEXT PRIMARY KEY, counterparty_name TEXT, description TEXT, "
                    "counterparty_iban TEXT, amount REAL, category_id TEXT, is_manual_override INTEGER, "
                    "is_internal_transfer INTEGER, duplicate_of_id TEXT)")
        con.executemany(
            "INSERT INTO transactions VALUES (?, ?, ?, NULL, ?, ?, ?, ?, NULL)",
            rows,
        )
    return path


@pytest.fixture
def ledger(tmp_path: Path) -> Path:
    rows = [(f"ah{i}", f"Albert Heijn {1000 + i}", "pin", -20.0, "cat_groceries", 1, 0) for i in range(200)]
    rows += [
        ("tax0", "Belastingdienst", "aanslag", -50.0, "cat_tax", 1, 0),
        ("tax1", "Belastingdienst", "aanslag", -50.0, "cat_tax", 1, 0),
        ("tax2", "Belastingdienst", "teruggave", 40.0, "cat_shopping", 1, 0),
        ("plus", "Plus Utrecht", "pin", -8.0, "cat_groceries", 1, 0),
        ("disney", "Disney Plus", "abonnement", -9.0, "cat_uncategorized", 1, 0),
        ("moved", "Albert Heijn 1", "own transfer", -5.0, "cat_groceries", 1, 1),
        ("salary_out", "Werkgever BV", "Salaris terugbetaling", -100.0, "cat_uncategorized", 0, 0),
    ]
    return _ledger(tmp_path / "ledger.db", rows)


def test_each_rule_counts_what_it_decides_and_how_often_the_truth_agrees(ledger: Path, tmp_path: Path) -> None:
    sample = tmp_path / "keuzes.json"
    sample.write_text(json.dumps({"keuzes": {"plus": "geen", "tax0": "onbekend"}}), encoding="utf-8")

    by = {r.rule.category_id: r for r in m.measure(ledger, m.load_sample(sample))}

    groceries, tax, salary = by["cat_groceries"], by["cat_tax"], by["cat_salary"]
    assert groceries.decided == 201, "200 Albert Heijn rows and the Plus shop; not Disney Plus, not the own transfer"
    assert (groceries.hand.labelled, groceries.hand.agreed) == (201, 201)
    assert (groceries.sample.labelled, groceries.sample.agreed) == (1, 0), "the sample says it should have asked"
    assert (groceries.both.labelled, groceries.both.agreed) == (201, 200), "where both label a row, the sample wins"
    assert (tax.hand.labelled, tax.hand.agreed) == (3, 2)
    assert salary.decided == 0, "money out is never income: the engine refuses that answer"


@pytest.mark.parametrize(("right", "wrong", "at"), [(50, 0, True), (49, 0, False), (50, 1, False), (71, 0, True)])
def test_the_line_is_fifty_rows_and_none_wrong(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], right: int, wrong: int, at: bool,
) -> None:
    """#1946, acceptance (a): the owner's line is 100 % right over at least 50 rows. 50 of 50 is at
    it; 49 of 49 is too few, and 50 of 51 has one wrong. The run prints n, right and the verdict."""
    rows = [(f"ah{i}", f"Albert Heijn {1000 + i}", "pin", -20.0, "cat_groceries", 1, 0) for i in range(right)]
    rows += [(f"no{i}", f"Albert Heijn {2000 + i}", "pin", -20.0, "cat_shopping", 1, 0) for i in range(wrong)]
    ledger = _ledger(tmp_path / "ledger.db", rows)

    by = {r.rule.category_id: r for r in m.measure(ledger)}
    groceries = by["cat_groceries"]
    assert (groceries.both.labelled, groceries.both.agreed) == (right + wrong, right)
    assert groceries.at_the_line is at
    assert not by["cat_tax"].at_the_line, "no row is no measurement"

    assert m.main(["--ledger", str(ledger)]) == 0
    out = capsys.readouterr().out
    n = right + wrong
    assert (f"cat_groceries | counterparty_name | {n} | {right} of {n} right | no sample | {right} of {n} right | "
            f"{'AT THE LINE' if at else 'under'}") in out, out
    pasted = out.split("frozenset({", 1)[1]
    assert (f"    ({groceries.rule.pattern!r}, 'counterparty_name'),  # cat_groceries" in pasted) is at
    assert "cat_tax" not in pasted
    assert "Albert" not in out and "-20" not in out, "counts, never a value"


def test_no_ledger_is_not_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert m.main(["--ledger", str(tmp_path / "absent.db")]) == 2
    assert "NOT RUN" in capsys.readouterr().out
