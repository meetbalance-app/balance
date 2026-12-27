#!/usr/bin/env python3
"""The categorisation gate can fail — and only in the direction that means worse.

Stdlib only; imports the gate's pure halves (the truth loader, the floor comparison, the
ratchet) without a ledger. What it pins:

* "onbekend" leaves the denominator and is counted; "geen" means the fallback is right;
* a figure below an "up" floor or above a "down" floor is named; an equal one passes;
* the ratchet moves a floor in the good direction only, leaves the ask rate, the silent-wrong
  share, the live condition and the old corrections alone, writes the fit ceilings once and never
  moves them, and keeps the note a deliberately lowered floor carries;
* a run against a truth the floors were not made from — or one that measured no row, left a
  floored figure unmeasured, or measured a figure the file does not floor yet (#1591) — is NOT
  RUN: not failed and not passed, in the status the preflight's stage runner lists; and a
  re-baseline against another truth may move a floor down, says which, and is refused without the
  owner's own reason;
* the cut is measured as the engine applies it — what it files, how right, the Wilson lower bound —
  and floored on both sides (#1319): a filed precision of 0.5 under a floor of 0.9 is red (#1591);
* the model's own precision, above its threshold and in the top band, is floored only from ten rows
  each (#1985): nine set no floor and leave one that stands not measured;
* the salary pass is mirrored (#1647): the engine's decision is handed each employer's whole
  incoming history as the main loop left it and the reader's own rows as he filed them, never
  relabels what the reader taught, and what it files is measured as filed — behind the cut and
  behind the veto each;
* a tester's labels file is measured per cut, and the run exits 1 when what the cut the engine files
  by files is under the engine's line, at least 50 rows and none wrong (#1946), naming the figure (#1926);
* the truth is pinned by name and fingerprint — a ratchet reads the backup's from the backup itself
  (#1591) — and the floors file itself is pinned below: an edit to it that is not also an edit
  here fails, and a floor that went down or a fingerprint that changed without a new line of the
  owner's reason is named as unexplained.

Run: python3 scripts/test_measure_categorisation.py
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tempfile
from pathlib import Path
from types import ModuleType, SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import measure_categorisation as gate  # noqa: E402

# THE FLOORS FILE, PINNED (#1319). Nothing but the gate reads scripts/categorisation_floors.json, so
# until this a hand edit — a floor nudged down to let a run through, a fingerprint copied over to make
# another truth comparable — passed every check there is. The pin is exact and two-way, the shape of
# scripts/check_coverage_floor.py: a --ratchet that raised a floor is locked in by copying the new
# value here in the same change, and a floor that went DOWN, or a truth that changed, must also bring
# one more line of `reset_note` — the owner's sentence that --rebaseline writes and refuses without
# (his rule of 22 September 2026: a floor falls only with his word).
PINNED: dict = {
    "truth_sha": "a80d921c33abe5e4",
    "truth_files": ["steekproef-20260922-0456.keuzes.json"],
    "corrections_files": ["balance.db.pre-reset-all.20260922_045414.bak"],
    "corrections_sha": "fbfed7dab6570ce5",
    "reset_note_lines": 6,
    "floors": {
        "fit.fit_rss_mb": 390.0,
        "fit.fit_seconds": 49.0,
        "sample.cold.accuracy": 0.786,
        "sample.cold.coverage_filed": 0.7232,
        "sample.cold.precision_auto": 0.9763,
        "sample.cold.precision_filed": 0.9796,
        "sample.corrections.accuracy": 0.7897,
        "sample.corrections.coverage_filed": 0.7528,
        "sample.corrections.precision_auto": 0.95,
        "sample.corrections.precision_filed": 0.9559,
        "sample.fresh.accuracy": 0.786,
        "sample.fresh.coverage_filed": 0.7232,
        "sample.fresh.precision_auto": 0.9763,
        "sample.fresh.precision_filed": 0.9796,
    },
}


def pin_problems(doc: dict, pinned: dict) -> list[str]:
    """Every way the floors file differs from the pin; an unexplained edit is named as one."""
    problems: list[str] = []
    floors = doc.get("floors", {})
    note_lines = sum(1 for line in str(doc.get("reset_note", "")).splitlines() if line.strip())
    explained = note_lines > pinned["reset_note_lines"]
    lowered = sorted(
        key for key, pin in pinned["floors"].items()
        if key not in floors
        or (floors[key] < pin if gate.DIRECTIONS[key.rsplit(".", 1)[1]] == "up" else floors[key] > pin)
    )
    if lowered and not explained:
        problems.append("a floor went DOWN without the owner's sentence: " + ", ".join(lowered)
                        + " — only --rebaseline \"<reason>\" lowers one, and it writes the reason into reset_note")
    if doc.get("truth_sha") != pinned["truth_sha"] and not explained:
        problems.append(f"the truth's fingerprint changed ({pinned['truth_sha']} -> {doc.get('truth_sha')}) without the "
                        "owner's sentence — another truth is a --rebaseline, never a --ratchet or a hand edit")
    for key in ("floors", "truth_sha", "truth_files", "corrections_files", "corrections_sha"):
        if doc.get(key) != pinned[key]:
            problems.append(f"{key} differs from the pin — lock a --ratchet or --rebaseline in by copying the new "
                            "value into PINNED in scripts/test_measure_categorisation.py, in the same change")
    if note_lines != pinned["reset_note_lines"]:
        problems.append(f"reset_note has {note_lines} line(s) and the pin {pinned['reset_note_lines']} — update the pin with it")
    return problems


def test_truth_loader() -> None:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "keuzes.json"
        p.write_text(json.dumps({"keuzes": {"a": "cat_groceries", "b": "onbekend", "c": "geen"}}))
        truth, unknown = gate.load_sample_truth(p)
    assert truth == {"a": "cat_groceries", "c": "cat_uncategorized"}, truth
    assert unknown == 1


def test_below_floors_both_directions() -> None:
    floors = {"sample.cold.accuracy": 0.74, "sample.cold.silent_wrong_rate": 0.04, "fit.fit_seconds": 49.0}
    assert gate.below_floors({"sample.cold.accuracy": 0.74, "sample.cold.silent_wrong_rate": 0.04, "fit.fit_seconds": 49.0}, floors) == []
    assert gate.below_floors({"sample.cold.accuracy": 0.75}, floors) == []
    worse = gate.below_floors({"sample.cold.accuracy": 0.73, "sample.cold.silent_wrong_rate": 0.05, "fit.fit_seconds": 50.0}, floors)
    assert len(worse) == 3, worse
    assert gate.below_floors({"sample.cold.ask_rate": 0.9}, floors) == [], "an unfloored figure never fails the run"


def test_ratchet_moves_one_way() -> None:
    flat = {
        "sample.cold.accuracy": 0.80,
        "sample.cold.silent_wrong_rate": 0.02,
        "sample.cold.ask_rate": 0.10,
        "sample.live.accuracy": 0.90,
        "old.fresh.accuracy": 0.90,
        "fit.fit_seconds": 3.0,
    }
    floors, moved = gate.ratchet_floors(flat, {"sample.cold.accuracy": 0.85, "sample.cold.precision_auto": 0.90})
    assert floors["sample.cold.accuracy"] == 0.85, "a worse accuracy never lowers the floor"
    assert floors["sample.cold.precision_auto"] == 0.90, "a figure this run did not measure keeps its floor"
    assert "sample.cold.silent_wrong_rate" not in floors, "the silent-wrong share is reported, never floored"
    assert "sample.cold.ask_rate" not in floors, "the ask rate is reported, never floored"
    assert "sample.live.accuracy" not in floors, "live moves with the ledger, not the code — reported only"
    assert "old.fresh.accuracy" not in floors, "the old corrections are a scenario's input, not a floor"
    assert floors["fit.fit_seconds"] == gate.CEILINGS["fit.fit_seconds"], "a ceiling is written once, not the measured value"
    assert moved == 0, moved
    again, moved2 = gate.ratchet_floors({"fit.fit_seconds": 1.0}, floors)
    assert again["fit.fit_seconds"] == gate.CEILINGS["fit.fit_seconds"] and moved2 == 0


def test_a_ratchet_keeps_the_note_a_lowered_floor_carries() -> None:
    previous = {"floors": {"sample.fresh.accuracy": 0.50}, "reset_note": "lowered by one row, 22 September 2026"}
    doc = gate.floors_document(previous, ledger="balance.db", truth_rows={"sample": 269}, truth_sha="abc",
                               measured_at="2026-09-22T11:00:00", floors={"sample.fresh.accuracy": 0.60})
    assert doc["reset_note"] == "lowered by one row, 22 September 2026"
    assert doc["floors"] == {"sample.fresh.accuracy": 0.60}
    assert "reset_note" not in gate.floors_document({}, ledger="balance.db", truth_rows={}, truth_sha="",
                                                    measured_at="", floors={})


def test_a_run_against_another_truth_is_not_run() -> None:
    doc = {"truth_sha": "aaaa", "floors": {"sample.fresh.accuracy": 0.90}}
    assert gate.floors_are_comparable(doc, "aaaa")
    assert not gate.floors_are_comparable(doc, "bbbb"), "the reader labelled more rows; the denominator moved"
    assert gate.floors_are_comparable({"floors": {}}, "bbbb"), "floors without a sha predate the check"
    assert gate.floors_are_comparable(doc, ""), "a run with no truth file has nothing to compare"
    assert not gate.floors_are_comparable({**doc, "corrections_sha": "cccc"}, "aaaa", "dddd"), \
        "another backup moves cold and corrections"
    assert gate.floors_are_comparable(doc, "aaaa", "dddd"), "floors without a corrections sha predate that check"
    status, why = gate.gate_verdict(worse=True, comparable=False, has_floors=True, unmeasured=[], unfloored=[],
                                    measured_rows=271)
    assert status == gate.NOT_RUN_EXIT and why.startswith("NOT RUN"), "another truth is neither red nor green"
    assert gate.gate_verdict(worse=True, comparable=True, has_floors=True, unmeasured=[], unfloored=[],
                             measured_rows=271) == (1, "")
    assert gate.gate_verdict(worse=False, comparable=True, has_floors=True, unmeasured=[], unfloored=[],
                             measured_rows=0)[0] == gate.NOT_RUN_EXIT, "zero rows measured nothing"
    assert gate.gate_verdict(worse=False, comparable=True, has_floors=True, unmeasured=["sample.cold.precision_filed"],
                             unfloored=[], measured_rows=271)[0] == gate.NOT_RUN_EXIT, "a floored figure left unmeasured is not a pass"
    assert gate.gate_verdict(worse=False, comparable=True, has_floors=True, unmeasured=[], unfloored=[],
                             measured_rows=271) == (0, "")
    runner = (Path(__file__).resolve().parent / "lib" / "stage_runner.sh").read_text(encoding="utf-8")
    assert f"STAGE_NOT_RUN_EXIT={gate.NOT_RUN_EXIT}\n" in runner, "the gate's NOT RUN status is the one the stage runner lists"


def test_a_rebaseline_may_lower_and_says_what_fell() -> None:
    flat = {"sample.fresh.accuracy": 0.7860, "sample.fresh.precision_auto": 0.9763, "sample.fresh.ask_rate": 0.22}
    floors, note = gate.rebaselined_floors(flat, {"sample.fresh.accuracy": 0.7881, "sample.fresh.precision_auto": 0.9668})
    assert floors["sample.fresh.accuracy"] == 0.786, "a new truth may move a floor DOWN"
    assert floors["sample.fresh.precision_auto"] == 0.9763
    assert "sample.fresh.ask_rate" not in floors, "an unfloored figure stays unfloored"
    assert note == "sample.fresh.accuracy 0.7881 -> 0.7860", note
    _, none = gate.rebaselined_floors(flat, {"sample.fresh.accuracy": 0.10})
    assert none == "no figure fell"


def test_a_floor_falls_only_with_a_reason_and_only_on_another_truth() -> None:
    assert gate.rebaseline_refusal("", False), "no sentence, no re-baseline"
    assert gate.rebaseline_refusal("   ", False)
    assert gate.rebaseline_refusal("he labelled 30 rows more", True), "same truth: that is a ratchet"
    assert gate.rebaseline_refusal("he labelled 30 rows more", False) is None


def test_the_wilson_bound_is_the_published_one() -> None:
    assert round(gate.wilson_lower(297, 303), 3) == 0.957, "98.0 % on 303 rows: the owner's 95.7 %"
    assert gate.wilson_lower(0, 0) == 0.0
    assert gate.wilson_lower(10, 10) < gate.wilson_lower(100, 100) < 1.0, "more rows, a tighter bound"


def test_the_models_precision_is_floored_only_from_ten_rows() -> None:
    """#1985: the model's precision above its threshold was floored over any number of rows, so two
    rows of three set a floor one row could move; the band-95 figure already asked for ten. The
    owner's of 4 October 2026: it counts only from ten rows, and under that it is not measured."""
    import ast

    def figures(n_above: int, n_band_95: int) -> dict:
        ml = {"n": 40, "precision_above_threshold": 0.6667, "n_above_threshold": n_above,
              "precision_band_95": 0.9, "n_band_95": n_band_95}
        return {"sample": {"corrections": {"n": 271, "accuracy": 0.79, "ml_alone": ml}}}

    above, band = "sample.corrections.ml_precision_above_threshold", "sample.corrections.ml_precision_band_95"
    under = gate.flat_figures(figures(9, 9))
    assert above not in under, "nine rows above the threshold set no floor"
    assert band not in under, "nine rows in the top band set none either"
    assert under == {"sample.corrections.accuracy": 0.79}, "the other figures are measured as before"
    assert above not in gate.ratchet_floors(under, {})[0], "a ratchet never floors it under ten rows"
    assert gate.unfloored_figures(under, {"sample.corrections.accuracy": 0.7}) == [], "and no run waits for its floor"
    at = gate.flat_figures(figures(10, 10))
    assert (at[above], at[band]) == (0.6667, 0.9), at
    assert gate.ratchet_floors(at, {})[0][above] == 0.6667, "from ten rows the ratchet floors it"
    assert gate.flat_figures(figures(10, 9)).keys() == at.keys() - {band}, "each figure counts its own rows"
    assert gate.ML_FLOOR_MIN_ROWS == 10, "the owner's ten rows, one bound for both figures"
    source = (Path(__file__).resolve().parent / "measure_categorisation.py").read_text(encoding="utf-8")
    keys = next({k.value for d in ast.walk(node) if isinstance(d, ast.Dict) for k in d.keys if isinstance(k, ast.Constant)}
                for node in ast.walk(ast.parse(source)) if isinstance(node, ast.FunctionDef) and node.name == "ml_alone")
    assert {"n_above_threshold", "n_band_95"} <= keys, "the summary the floors read carries both counts"


def test_the_cut_files_what_it_does_not_hold() -> None:
    calls: list[tuple] = []

    def held_reason(stage, detail, code, category_id, answer):  # a stand-in: holds the model, files the rest
        calls.append((stage, code, category_id))
        return "outside_cut" if stage == "ml" else None

    assert gate.held_by_cut(held_reason, "ml_places", None, None, "cat_groceries", None, ml_stage="ml") == "outside_cut"
    assert calls[-1][0] == "ml", "the places model is judged under the engine's ML stage, never the gate's own label"
    assert gate.held_by_cut(held_reason, "fallback", None, None, "cat_uncategorized", None, ml_stage="ml") is None
    assert gate.held_by_cut(held_reason, "internal_transfer", None, None, "cat_internal", None, ml_stage="ml") is None
    assert len(calls) == 1, "a question and an internal transfer are not judged, as in apply_categorization"
    rows = [
        {"final": "cat_groceries", "truth": "cat_groceries", "held": None, "held_veto": "model_veto"},
        {"final": "cat_dining", "truth": "cat_groceries", "held": None, "held_veto": None},
        {"final": "cat_transport", "truth": "cat_transport", "held": "outside_cut", "held_veto": "outside_cut"},
        {"final": "cat_uncategorized", "truth": "cat_uncategorized"},
        {"final": "cat_internal", "truth": "cat_internal"},
    ]
    cut = gate.cut_figures(rows)
    assert (cut["filed_n"], cut["filed_ok"], cut["asks_after_cut"]) == (3, 2, 2), cut
    assert cut["precision_filed"] == 0.6667 and cut["coverage_filed"] == 0.6, cut
    assert cut["precision_filed_wilson"] < cut["precision_filed"], "three rows prove little, and the bound says so"
    assert gate.cut_figures(rows, "held_veto")["filed_n"] == 2, "a certain veto holds a trusted answer back"
    assert gate.cut_figures([])["precision_filed"] is None


def test_the_cut_is_floored_on_both_sides() -> None:
    flat = {"sample.fresh.precision_filed": 0.984, "sample.fresh.coverage_filed": 0.717,
            "sample.fresh.precision_filed_veto": 0.995, "sample.fresh.coverage_filed_veto": 0.71}
    floors, _ = gate.ratchet_floors(flat, {})
    assert floors["sample.fresh.precision_filed"] == 0.984 and floors["sample.fresh.coverage_filed"] == 0.717
    assert "sample.fresh.precision_filed_veto" not in floors, "the veto reads an outside model's cache: reported, never floored"
    stricter = gate.below_floors({"sample.fresh.precision_filed": 0.99, "sample.fresh.coverage_filed": 0.60}, floors)
    assert stricter == ["sample.fresh.coverage_filed: 0.6 is worse than the floor 0.717"], "a cut made stricter in silence is red"


def test_a_filed_precision_below_its_floor_is_red() -> None:
    # #1591: a precision of 50 % on what the cut files went green, because no floor stood under it
    flat = {"sample.fresh.precision_filed": 0.5, "sample.fresh.coverage_filed": 0.72}
    floors = {"sample.fresh.precision_filed": 0.9, "sample.fresh.coverage_filed": 0.7}
    worse = gate.below_floors(flat, floors)
    assert worse == ["sample.fresh.precision_filed: 0.5 is worse than the floor 0.9"], worse
    assert gate.gate_verdict(worse=bool(worse), comparable=True, has_floors=True, unmeasured=[],
                             unfloored=gate.unfloored_figures(flat, floors), measured_rows=271) == (1, ""), \
        "a filed precision under its floor turns the gate red"


def test_a_figure_the_gate_floors_without_a_floor_is_not_run() -> None:
    # the same run against the file as #1319 left it: no floor under what the cut files (#1591)
    flat = {"sample.fresh.precision_filed": 0.5, "sample.cold.coverage_filed": 0.7, "sample.fresh.accuracy": 0.8,
            "sample.live.precision_filed": 0.5, "old.cold.precision_filed": 0.5, "sample.fresh.ask_rate": 0.3,
            "sample.fresh.precision_filed_veto": 0.4, "fit.fit_seconds": 30.0}
    floors = {"sample.fresh.accuracy": 0.786, **gate.CEILINGS}
    unfloored = gate.unfloored_figures(flat, floors)
    assert unfloored == ["sample.cold.coverage_filed", "sample.fresh.precision_filed"], \
        "live, the old corrections, the ask rate and the veto are reported and never floored, so never missing"
    status, why = gate.gate_verdict(worse=False, comparable=True, has_floors=True, unmeasured=[], unfloored=unfloored,
                                    measured_rows=271)
    assert status == gate.NOT_RUN_EXIT and why.startswith("NOT RUN") and "sample.fresh.precision_filed" in why, \
        "a figure compared with nothing is not green"
    assert gate.gate_verdict(worse=True, comparable=True, has_floors=True, unmeasured=[], unfloored=unfloored,
                             measured_rows=271) == (1, ""), "a figure below its floor is red, whatever else lacks one"
    ratcheted, _ = gate.ratchet_floors(flat, floors)
    assert gate.unfloored_figures(flat, ratcheted) == [], "the ratchet floors every one, so its own run is not NOT RUN"


def test_a_ratchet_fills_the_corrections_fingerprint() -> None:
    # #1319 added corrections_sha by hand, empty, and an empty one compares a run against any backup (#1591)
    with tempfile.TemporaryDirectory() as d:
        truth, backup = Path(d) / "s.keuzes.json", Path(d) / "balance.db.pre-reset-all.x.bak"
        truth.write_bytes(b'{"keuzes": {}}')
        backup.write_bytes(b"a ledger as a backup keeps it")
        pins = gate.floors_pins([str(truth)], [str(backup)])
    sha = hashlib.sha256(b"a ledger as a backup keeps it").hexdigest()[:16]
    previous = {"truth_sha": "abc", "corrections_files": [backup.name], "corrections_sha": "", "floors": {}}
    assert gate.floors_are_comparable(previous, "abc", "0" * 16), "the empty one compared any backup"
    floors, _ = gate.ratchet_floors({"sample.fresh.precision_filed": 0.97, "sample.fresh.coverage_filed": 0.7}, {})
    doc = gate.floors_document(previous, ledger="balance.db", truth_rows={}, truth_sha="abc", measured_at="",
                               floors=floors, **pins)
    assert doc["corrections_sha"] == sha, "read from the backup itself, never the empty one the file carried"
    assert (doc["truth_files"], doc["corrections_files"]) == (["s.keuzes.json"], ["balance.db.pre-reset-all.x.bak"])
    assert {"sample.fresh.precision_filed", "sample.fresh.coverage_filed"} <= doc["floors"].keys()
    assert not gate.floors_are_comparable(doc, "abc", "0" * 16), "once written, another backup ends NOT RUN"
    assert gate.floors_are_comparable(doc, "abc", sha)
    assert gate.floors_pins([], [])["corrections_sha"] == "", "a run without a backup pins none"


def test_the_truth_is_pinned_by_name_and_fingerprint() -> None:
    with tempfile.TemporaryDirectory() as d:
        a, b = Path(d) / "a.keuzes.json", Path(d) / "b.bak"
        a.write_bytes(b'{"keuzes": {}}')
        b.write_bytes(b"x" * 3_000_000)
        assert gate.fingerprint([str(a)]) == hashlib.sha256(a.read_bytes()).hexdigest()[:16], "sha256sum of one file agrees"
        assert gate.fingerprint([str(a), str(b)]) == hashlib.sha256(a.read_bytes() + b.read_bytes()).hexdigest()[:16]
    assert gate.fingerprint([]) == ""
    doc = gate.floors_document({}, ledger="balance.db", truth_rows={}, truth_sha="abc", measured_at="", floors={},
                               truth_files=["a.keuzes.json"], corrections_files=["b.bak"], corrections_sha="def")
    assert (doc["truth_files"], doc["corrections_files"], doc["corrections_sha"]) == (["a.keuzes.json"], ["b.bak"], "def")
    assert gate.pinned_paths(doc, Path("/t"), Path("/c")) == (["/t/a.keuzes.json"], ["/c/b.bak"]), \
        "the named files, from the given directories, and no others"
    assert gate.pinned_paths({}, Path("/t"), Path("/c")) == ([], []), "a floors file that names nothing pins nothing"


def test_the_floors_file_is_pinned() -> None:
    doc = json.loads(gate.FLOORS_DEFAULT.read_text(encoding="utf-8"))
    problems = pin_problems(doc, PINNED)
    assert not problems, "scripts/categorisation_floors.json:\n  " + "\n  ".join(problems)


def test_the_pin_names_an_unexplained_edit() -> None:
    doc = {key: PINNED[key] for key in ("truth_sha", "truth_files", "corrections_files", "corrections_sha", "floors")}
    doc["reset_note"] = "\n".join(f"line {i}" for i in range(PINNED["reset_note_lines"]))
    assert pin_problems(doc, PINNED) == [], "the pin's own shape passes"
    lowered = {**doc, "floors": {**doc["floors"], "sample.fresh.accuracy": 0.70}}
    assert any("without the owner's sentence" in p for p in pin_problems(lowered, PINNED)), "a floor nudged down by hand is named"
    reasoned = {**lowered, "reset_note": lowered["reset_note"] + "\nOwner: he labelled thirty rows more"}
    found = pin_problems(reasoned, PINNED)
    assert found and not any("without the owner's sentence" in p for p in found), \
        "with his sentence the fall is explained, and the pin still has to follow"
    raised = pin_problems({**doc, "floors": {**doc["floors"], "sample.fresh.accuracy": 0.90}}, PINNED)
    assert raised and not any("DOWN" in p for p in raised), "a ratchet is locked in by the pin, never called a fall"
    moved = pin_problems({**doc, "truth_sha": "ffffffffffffffff"}, PINNED)
    assert any("fingerprint changed" in p for p in moved), "another truth without a re-baseline is named"


def test_the_salary_pass_reads_each_employer_as_the_main_loop_left_it() -> None:
    """#1647: the pass decides on an employer's whole incoming history AFTER the main loop, so the gate
    hands the engine's decision every such row as the loop left it and never relabels an answer the
    reader taught. The decision is a stand-in here; the engine's own runs through this mirror in
    backend/tests/test_salary_pass_mirror.py."""

    def row(id_: str, payload: object = None) -> SimpleNamespace:
        return SimpleNamespace(id=id_, counterparty_iban="NL00TEST0000000001", counterparty_name="Employer",
                               description="Transfer", amount=3000.0, raw_payload=payload)

    rows = [row("keyword"), row("held"), row("filed"), row("taught"), row("coded", {"code": "x"}), row("measured"),
            row("corrected"), row("unwalked")]
    recs = {
        "keyword": {"final": "cat_salary", "held": None},
        "held": {"final": "cat_income_other", "held": "outside_cut"},
        "filed": {"final": "cat_income_other", "held": None, "held_veto": "model_veto"},
        "taught": {"final": "cat_income_other", "held": None, "taught": True},
        "coded": {"final": "cat_income_other", "held": None},
        "measured": {"final": "cat_income_other", "held": None},
    }
    manual = {"corrected": "cat_salary", "measured": "cat_groceries"}
    seen: dict[str, SimpleNamespace] = {}
    asked: dict[str, object] = {}

    def candidates(view: list) -> list:  # a stand-in: every row not yet Salary that the reader did not file
        seen.update((v.id, v) for v in view)
        return [v for v in view if v.category_id != "cat_salary" and not v.is_manual_override]

    def held(v: SimpleNamespace, answer: object) -> str | None:  # a stand-in: holds a row with a bank code
        asked[v.id] = answer
        return "outside_cut" if v.raw_payload else None

    certain = {"category_id": "cat_income_other", "certainty": "certain"}
    filed = gate.salary_filings(rows, recs, manual, candidates=candidates, held=held,
                                answer=lambda v: certain if v.id == "filed" else None)
    assert {k: (v.category_id, v.is_manual_override) for k, v in seen.items()} == {
        "keyword": ("cat_salary", False),
        "held": ("cat_uncategorized", False),  # what the loop WROTE: a held answer waits in Uncategorized
        "filed": ("cat_income_other", False),
        "taught": ("cat_income_other", False),
        "coded": ("cat_income_other", False),
        "measured": ("cat_income_other", False),  # a row under measure is the engine's, whatever a correction said
        "corrected": ("cat_salary", True),  # a correction is the reader's own row, and it confirms the employer
    }, "the whole history as the loop left it; a row neither walked nor filed by the reader is not read"
    assert filed == {"held", "filed", "measured"}, filed
    assert "taught" not in asked, "an answer the reader taught is never relabelled, and the cut is not asked"
    assert asked["filed"] is certain, "the external model's answer reaches the pass's cut"
    seen.clear()
    gate.salary_filings(rows, recs, manual, candidates=candidates, held=held, answer=lambda _v: None, held_key="held_veto")
    assert seen["filed"].category_id == "cat_uncategorized", "behind the veto the loop left that row waiting"
    assert seen["held"].category_id == "cat_income_other", "and the cut alone's verdict is not read there"


def test_what_the_salary_pass_files_is_measured_as_filed() -> None:
    """#1647: a row the pass files becomes Salary under the gate's own stage label and counts as filed.
    Behind the veto the pass is decided again, and where the two disagree each set of figures reads
    its own answer."""

    def rec(id_: str, final: str, stage: str, held: str | None) -> dict:
        return {"id": id_, "truth": "cat_salary", "final": final, "final_stage": stage, "final_conf": 0.0,
                "held": held, "held_veto": held, "stages": {}}

    recs = [rec("feb", "cat_income_other", "fallback", "outside_cut"),
            rec("mar", "cat_income_other", "fallback", "outside_cut"),
            rec("apr", "cat_income_other", "dictionary", None)]
    before = gate.cut_figures(recs)
    assert (before["filed_n"], before["filed_ok"]) == (1, 0), before
    assert gate.apply_salary_pass(recs, {"feb", "mar"}, {"feb"}, 0.9) == 2
    feb, mar, _apr = recs
    assert (feb["final"], feb["final_stage"], feb["final_conf"], feb["held"]) == ("cat_salary", gate.SALARY_STAGE, 0.9, None)
    assert feb["stages"] == {gate.SALARY_STAGE: ("cat_salary", 0.9)}, "the step shows in the per-stage tables"
    cut = gate.cut_figures(recs)
    assert (cut["filed_n"], cut["filed_ok"], cut["asks_after_cut"]) == (3, 2, 0), cut
    behind_veto = gate.cut_figures(recs, "held_veto")
    assert (behind_veto["filed_n"], behind_veto["filed_ok"]) == (2, 1), "behind the veto the pass files feb, not mar"
    assert mar["final_veto"] == "cat_income_other" and "final_veto" not in feb
    alone = [rec("may", "cat_income_other", "fallback", "outside_cut")]
    assert gate.apply_salary_pass(alone, set(), {"may"}, 0.9) == 0, "filed behind the veto only"
    assert (alone[0]["final"], alone[0]["final_veto"], alone[0]["held"]) == ("cat_income_other", "cat_salary", "outside_cut")
    assert gate.cut_figures(alone)["filed_n"] == 0 and gate.cut_figures(alone, "held_veto")["filed_ok"] == 1


def test_a_labels_file_is_read_and_measured_per_cut() -> None:
    """#1914: a tester's labels file is the second ledger's truth (#1319). It is read with its summary
    lines, its byte-order mark and a spreadsheet's ';', and per cut the engine's own held_reason (a
    stand-in here: "strict" holds every code, "loose" none) decides what is filed; the figures are
    measurement 2's, by hand."""
    def held_reason(stage, detail, code, category_id, answer, *, cut):
        if (detail or {}).get("alias_source") == "user":
            return None
        if cut == "strict" and code:
            return "outside_cut"
        if answer and answer.get("certainty") == "certain" and answer.get("category_id") != category_id:
            return "model_veto"
        return None

    header = ["row", "tester_choice", "engine_category_id", "engine_stage", "held_reason", "reader_taught", "bank_code"]
    body = [
        ["1", "cat_groceries", "cat_groceries", "dictionary", "", "", ""],  # filed by both, right
        ["2", "cat_groceries", "cat_groceries", "dictionary", "outside_cut", "", "IDEAL"],  # loose files it, right
        ["3", "cat_dining", "cat_groceries", "dictionary", "outside_cut", "", "IDEAL"],  # loose files it, wrong
        ["4", "dont_know", "cat_groceries", "dictionary", "", "", ""],  # left out
        ["5", "", "cat_groceries", "dictionary", "", "", ""],  # not labelled
        ["6", "cat_groceries", "", "", "", "", ""],  # no decision: labelled, so counted, and not filed
        ["7", "cat_groceries", "cat_groceries", "dictionary", "model_veto", "", ""],  # the veto holds it in both
        ["8", "cat_dining", "cat_dining", "dictionary", "", "yes", "IDEAL"],  # the reader's alias: filed by both
    ]
    for sep in (",", ";"):
        text = "﻿" + "\n".join(['"# Balance: labels for a test round, read it first"', "# Rows: 8",
                                     *(sep.join(r) for r in [header, *body])]) + "\n"
        rows = gate.read_labels(text)
        assert [r["row"] for r in rows] == [str(i) for i in range(1, 9)], sep
        strict = gate.labels_figures(rows, held_reason, "strict", ml_stage="ml")
        loose = gate.labels_figures(rows, held_reason, "loose", ml_stage="ml")
        for fig in (strict, loose):
            assert (fig["n"], fig["dont_know"], fig["unlabelled"], fig["no_decision"], fig["vetoed"]) == (6, 1, 1, 1, 1), fig
        # coverage over the six rows labelled with a category: 2 / 6 and 4 / 6
        assert (strict["filed_n"], strict["filed_ok"], strict["coverage_filed"], strict["precision_filed"]) == (2, 2, 0.3333, 1.0)
        assert (loose["filed_n"], loose["filed_ok"], loose["coverage_filed"], loose["precision_filed"]) == (4, 3, 0.6667, 0.75)
        assert loose["precision_filed_wilson"] == round(gate.wilson_lower(3, 4), 4)
        assert (strict["never_vetoed"], loose["never_vetoed"]) == (0, 2), "held outside the cut: never put to the model"


def test_a_rule_balance_ships_keeps_the_engines_verdict_under_every_cut() -> None:
    """#1925: a rule exactly as Balance ships it is no answer of the reader's, and no cut reads a bank code
    for it: the labels file's own verdict stands, held or filed. The reader's own rule is filed."""
    def held_reason(stage, detail, code, category_id, answer, *, cut):
        return None if stage == "rule" else "outside_cut"

    header = ["row", "tester_choice", "engine_category_id", "engine_stage", "held_reason", "reader_taught", "bank_code"]
    body = [
        ["1", "cat_tax", "cat_tax", "rule", "outside_cut", "", "IDEAL"],  # Balance's rule, under the line: held
        ["2", "cat_tax", "cat_tax", "rule", "", "", ""],  # Balance's rule at the line: filed
        ["3", "cat_dining", "cat_dining", "rule", "", "yes", ""],  # the reader's own rule: filed
    ]
    rows = gate.read_labels("\n".join(",".join(r) for r in [header, *body]) + "\n")
    for cut in ("strict", "loose"):
        fig = gate.labels_figures(rows, held_reason, cut, ml_stage="ml")
        assert (fig["n"], fig["filed_n"], fig["filed_ok"]) == (3, 2, 2), fig


@contextlib.contextmanager
def _engine(filing: SimpleNamespace):
    """The engine's two modules `measure_labels` imports, as stand-ins: this file runs on the stdlib."""
    names = ("app", "app.services", "app.services.automatic_filing", "app.services.categorization_governance")
    saved = {name: sys.modules.get(name) for name in names}
    package, services = ModuleType("app"), ModuleType("app.services")
    automatic_filing = ModuleType("app.services.automatic_filing")
    automatic_filing.__dict__.update(vars(filing))
    governance = ModuleType("app.services.categorization_governance")
    governance.STAGE_ML = "ml"
    package.services, services.automatic_filing, services.categorization_governance = services, automatic_filing, governance
    sys.modules.update(dict(zip(names, (package, services, automatic_filing, governance), strict=True)))
    try:
        yield
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


def test_a_labels_file_under_the_line_fails_and_names_the_figure() -> None:
    """#1926, #1946: the start files what the cut now files only once a tester's labels measured it at
    the engine's line, so the run that measures them must say when they do not. The line is the
    owner's of 4 October 2026: at least 50 rows the cut files, none wrong. 50 of 50 is at it; 49 of 49,
    49 of 50 and 50 of 51 are not, and a file where the cut files nothing measured nothing."""
    def held_reason(stage, detail, code, category_id, answer, *, cut):
        return "outside_cut" if cut == "strict" else None  # "strict" files nothing, "loose" everything

    filing = SimpleNamespace(CUTS=("strict", "loose"), CUT="loose", LINE_ROWS=50, held_reason=held_reason)
    header = "row,tester_choice,engine_category_id,engine_stage,held_reason,reader_taught,bank_code"

    def labels(right: int, wrong: int) -> str:
        body = [f"{i},cat_groceries,cat_groceries,dictionary,,,IDEAL" for i in range(right)]
        body += [f"w{i},cat_dining,cat_groceries,dictionary,,,IDEAL" for i in range(wrong)]
        return "\n".join(["# Balance: labels for a test round", header, *body]) + "\n"

    def run(*files: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp, _engine(filing):
            paths = []
            for i, text in enumerate(files):
                path = Path(tmp) / f"labels-{i}.csv"
                path.write_text(text, encoding="utf-8")
                paths.append(str(path))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                status = gate.measure_labels(paths)
        return status, out.getvalue()

    status, said = run(labels(50, 0))
    assert status == 0, said
    assert "loose files 50, 50 right; the line: 50 rows, none wrong — at it" in said, said
    for (right, wrong) in ((49, 0), (49, 1), (50, 1)):
        status, said = run(labels(right, wrong))
        assert status == 1, (right, wrong, said)
        assert f"loose files {right + wrong}, {right} right; the line: 50 rows, none wrong — under it" in said, said
    status, said = run(labels(50, 0), labels(49, 0))
    assert status == 1, "one file under the line fails the run"
    filing.CUT = "strict"
    status, said = run(labels(50, 0))
    assert status == 1 and "files none of the 50 rows" in said, said


def test_the_gates_copy_of_the_phrase_lookup_takes_what_the_engine_passes() -> None:
    """The gate swaps `merchant_lookup._lookup_by_phrases` for a copy that reads its own aliases. The
    engine began to pass `holding=` in #1881 and the copy did not take it, so the run died on the first
    payment-channel row (3 October 2026). Every parameter of the engine's function is one the copy takes."""
    import ast

    root = Path(__file__).resolve().parents[1]

    def params(source: str, name: str) -> set[str]:
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.AsyncFunctionDef) and node.name == name:
                a = node.args
                return {p.arg for p in (*a.posonlyargs, *a.args, *a.kwonlyargs)}
        raise AssertionError(f"{name} not found")

    engine = params((root / "backend/app/services/merchant_lookup.py").read_text(encoding="utf-8"), "_lookup_by_phrases")
    copy = params((root / "scripts/measure_categorisation.py").read_text(encoding="utf-8"), "_lookup_patched")
    assert engine <= copy, f"the gate's copy does not take {sorted(engine - copy)}"


def main() -> int:
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
