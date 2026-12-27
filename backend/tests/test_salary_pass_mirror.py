"""The categorisation gate runs the salary pass's own decision (#1647).

The pass decides in `salary_candidates` and `salary_held`, apart from the session, and the gate
(`scripts/measure_categorisation.py`) imports the two and hands them rows of its own, never a
`Transaction`: each incoming row of an employer as the main loop left it. These tests run the
engine's decision through the gate's mirror, so a change on either side that splits them fails here.
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.services.categorization import salary_candidates, salary_held

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import measure_categorisation as gate  # noqa: E402 — the scripts directory is put on the path first

EMPLOYER = "NL20INGB0001234567"
# A synced row whose bank code measured under the line for the description stage (a code never
# measured counts as none since #1914).
OUTSIDE_THE_CUT = {"bank_transaction_code": {"description": "SCT INCOMING"}}


def _row(id_: str, amount: float, description: str, payload: dict[str, Any] | None = None) -> SimpleNamespace:
    return SimpleNamespace(id=id_, counterparty_iban=EMPLOYER, counterparty_name="IT BUILDING BV",
                           description=description, amount=amount, raw_payload=payload)


# One employer's whole incoming history: three salary payments (January's says so in its text), a
# small declaration, and a paycheck synced with a bank code outside the cut.
HISTORY = [
    _row("jan", 3000.0, "Salaris januari"),
    _row("feb", 3000.0, "SEPA Overboeking"),
    _row("mar", 3000.0, "SEPA Overboeking"),
    _row("decl", 220.0, "SEPA Overboeking"),
    _row("apr", 3000.0, "SEPA Overboeking", OUTSIDE_THE_CUT),
]


def _rec(id_: str, final: str, stage: str, held: str | None, truth: str | None = "cat_salary") -> dict[str, Any]:
    return {"id": id_, "truth": truth, "final": final, "final_stage": stage, "final_conf": 0.0,
            "held": held, "stages": {}}


def _measured() -> list[dict[str, Any]]:
    """The rows under measure as the main loop answered them: a guess the cut held for a question."""
    return [_rec(id_, "cat_income_other", "fallback", "outside_cut") for id_ in ("feb", "mar", "apr")]


def _walked(january: str = "cat_salary") -> dict[str, dict[str, Any]]:
    """The rest of the history, walked under the same condition: January filed by its keyword."""
    return {"jan": _rec("jan", january, "description", None, truth=None),
            "decl": _rec("decl", "cat_income_other", "fallback", "outside_cut", truth=None)}


def _filings(recs: dict[str, dict[str, Any]], manual: dict[str, str] | None = None, answer: Any = None) -> set[str]:
    return gate.salary_filings(HISTORY, recs, manual or {}, candidates=salary_candidates, held=salary_held,
                               answer=answer or (lambda _row: None))


def test_the_gate_sees_the_pass_file_an_employer_with_three_salary_payments() -> None:
    measured = _measured()
    before = gate.cut_figures(measured)
    filed = _filings({**_walked(), **{r["id"]: r for r in measured}})
    assert filed == {"feb", "mar"}, "the declaration is under half the median; April's code is outside the cut"
    assert gate.apply_salary_pass(measured, filed, None, 0.9) == 2
    after = gate.cut_figures(measured)
    assert (before["filed_n"], after["filed_n"], after["filed_ok"]) == (0, 2, 2)
    assert [r["final_stage"] for r in measured] == [gate.SALARY_STAGE, gate.SALARY_STAGE, "fallback"]


def test_the_employer_is_confirmed_by_its_history_or_the_readers_correction() -> None:
    measured = {r["id"]: r for r in _measured()}
    assert _filings(measured) == set(), "the rows under measure hold no Salary row: the rest of the history confirms"
    missed = {**_walked(january="cat_income_other"), **measured}
    assert _filings(missed) == set(), "no row filed as Salary, no confirmed employer"
    corrected = {id_: rec for id_, rec in missed.items() if id_ != "jan"}
    assert _filings(corrected, manual={"jan": "cat_salary"}) == {"feb", "mar"}, (
        "the reader filed January as Salary himself: his correction confirms the employer"
    )


def test_the_pass_hears_the_veto_and_leaves_what_the_reader_taught() -> None:
    measured = {r["id"]: r for r in _measured()}
    certain = {"category_id": "cat_income_other", "certainty": "certain"}
    assert _filings({**_walked(), **measured}, answer=lambda row: certain if row.id == "feb" else None) == {"mar"}
    measured["mar"].update(held=None, final_stage="rule", taught=True)
    assert _filings({**_walked(), **measured}) == {"feb"}, "a rule of the reader's filed March: that answer stays"
