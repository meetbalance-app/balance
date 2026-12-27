"""The categorisation gate measures every cut from a tester's labels file (#1914, #1319).

The file is written the way `/tester/labels.csv` writes it (`tester_labels.LABEL_COLUMNS`, the summary
lines above the table), and the gate (`scripts/measure_categorisation.py --labels`) judges each row
with the engine's own `held_reason` under each of `automatic_filing.CUTS`. Fifteen rows whose figures
can be checked by hand: the tester's bank codes from his round (generic labels), a statement row, the
reader's own alias, a veto, the model, the fallback and an internal transfer, and three rows the
measurement leaves out.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.services import automatic_filing
from app.services.automatic_filing import CUTS, held_reason
from app.services.tester_anonymise import write_csv
from app.services.tester_labels import LABEL_COLUMNS

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import measure_categorisation as gate  # noqa: E402 — the scripts directory is put on the path first

# Per row: the tester's choice, the engine's answer, its stage, why it waited, the reader-taught mark
# and the bank code.
ROWS = [
    ("cat_groceries", "cat_groceries", "dictionary", "", "", ""),  # 1: a statement row, filed by every cut
    ("cat_groceries", "cat_groceries", "dictionary", "outside_cut", "", "BETAALAUTOMAAT"),  # 2: right
    ("cat_dining", "cat_groceries", "dictionary", "outside_cut", "", "BETAALAUTOMAAT"),  # 3: wrong
    ("cat_shopping", "cat_shopping", "dictionary", "outside_cut", "", "IDEAL"),  # 4: the iDEAL family waits
    ("cat_dining", "cat_groceries", "description", "outside_cut", "", "ONLINE BANKIEREN"),  # 5: a transfer waits
    ("cat_dining", "cat_dining", "dictionary", "", "yes", "IDEAL"),  # 6: the reader's own alias
    ("cat_groceries", "cat_groceries", "dictionary", "model_veto", "", ""),  # 7: the model said otherwise
    ("dont_know", "cat_groceries", "dictionary", "", "", ""),  # 8: left out
    ("", "cat_groceries", "dictionary", "", "", ""),  # 9: not labelled, left out
    ("cat_groceries", "", "", "", "", ""),  # 10: no decision, so not filed: in every count
    ("cat_income_other", "cat_income_other", "fallback", "outside_cut", "", ""),  # 11: the fallback waits
    ("cat_groceries", "cat_uncategorized", "fallback", "", "", ""),  # 12: a question
    ("cat_transport", "cat_transport", "ml", "outside_cut", "", "PMNT-RCDT-ESCT"),  # 13: the model waits
    ("cat_groceries", "cat_groceries", "dictionary", "outside_cut", "", "PMNT-RCDT-ESCT"),  # 14: no family
    ("cat_internal", "cat_internal", "internal_transfer", "", "", ""),  # 15: not judged by the cut
]


def _file() -> str:
    names = ("tester_choice", "engine_category_id", "engine_stage", "held_reason", "reader_taught", "bank_code")
    rows = [
        dict.fromkeys(LABEL_COLUMNS, "") | {"row": str(i)} | dict(zip(names, row, strict=True))
        for i, row in enumerate(ROWS, start=1)
    ]
    summary = ["# Balance: labels for a test round", "# The tester chose for 14 of 15 rows. Read it first, please."]
    return "﻿" + write_csv(summary, LABEL_COLUMNS, rows)


def test_each_cut_is_measured_from_the_file_by_the_engines_own_rule() -> None:
    rows = gate.read_labels(_file())
    assert len(rows) == 15
    figures = {cut: gate.labels_figures(rows, held_reason, cut, ml_stage="ml") for cut in CUTS}

    # Thirteen rows measured: 8 and 9 are left out, and counted; 10 has no decision and is not filed.
    for fig in figures.values():
        assert (fig["n"], fig["dont_know"], fig["unlabelled"], fig["no_decision"], fig["vetoed"]) == (13, 1, 1, 1, 1)
    # The allowlist files the statement row, the reader's alias and the transfer between own accounts.
    assert (figures["allowlist"]["filed_n"], figures["allowlist"]["filed_ok"]) == (3, 3)
    # The rule without families files every dictionary or description answer beside an unmeasured code
    # too: rows 2, 3, 4, 5 and 14, of which 3 and 5 are wrong.
    assert (figures["no_code"]["filed_n"], figures["no_code"]["filed_ok"]) == (8, 6)
    # With families the iDEAL and the transfer wait as their family measured: rows 2, 3 and 14 join.
    assert (figures["families"]["filed_n"], figures["families"]["filed_ok"]) == (6, 5)
    assert figures["allowlist"]["coverage_filed"] == round(3 / 13, 4)
    assert figures["no_code"]["coverage_filed"] == round(8 / 13, 4)
    assert figures["families"]["coverage_filed"] == round(6 / 13, 4)
    assert (figures["no_code"]["precision_filed"], figures["families"]["precision_filed"]) == (0.75, round(5 / 6, 4))
    for cut, (ok, filed) in {"allowlist": (3, 3), "no_code": (6, 8), "families": (5, 6)}.items():
        assert figures[cut]["precision_filed_wilson"] == round(gate.wilson_lower(ok, filed), 4)
    # The rows the file held outside the cut that a cut files were never put to the model.
    assert [figures[cut]["never_vetoed"] for cut in CUTS] == [0, 5, 3]


def test_a_file_from_before_the_engine_columns_is_not_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    old = tmp_path / "old.csv"
    old.write_text("# Balance: labels for a test round\nrow,tester_choice,balance_category_id\n1,cat_groceries,cat_groceries\n")
    assert gate.measure_labels([str(old)]) == gate.NOT_RUN_EXIT
    new = tmp_path / "new.csv"
    new.write_text(_file(), encoding="utf-8")
    assert gate.measure_labels([str(new)]) == 1, "measured, and under the line (#1926)"
    printed = capsys.readouterr().out
    assert "measured 13, 1 of them without a decision (not filed)" in printed
    assert "salary pass: not mirrored" in printed
    assert "[labels] families files 6, 5 right; the line: 50 rows, none wrong — under it" in printed


@pytest.mark.parametrize(("right", "status"), [(49, 1), (50, 0)])
def test_the_run_fails_under_the_engines_line_and_passes_at_it(tmp_path: Path, right: int, status: int) -> None:
    """#1926, #1946: the engine's own cut and line. Statement rows (no code) are filed by every cut; 50
    right of 50 is the fewest at the owner's line, and what the start waits for."""
    rows = [dict.fromkeys(LABEL_COLUMNS, "") | {"row": str(i), "tester_choice": "cat_groceries",
            "engine_category_id": "cat_groceries", "engine_stage": "dictionary"} for i in range(right)]
    path = tmp_path / "labels.csv"
    path.write_text(write_csv(["# Balance: labels for a test round"], LABEL_COLUMNS, rows), encoding="utf-8")
    assert gate.measure_labels([str(path)]) == status
    assert automatic_filing.LINE_ROWS == 50
