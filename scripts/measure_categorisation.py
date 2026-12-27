#!/usr/bin/env python3
"""Measure the categorisation engine against the reader's own truth. Read-only.

THE CATEGORISATION GATE (#1302, 21 September 2026). Every change to categorisation — a keyword, an
alias rule, a threshold, a model — is measured here before it lands, and a change that makes any
floored figure worse does not land. Without a number every one of those changes is an opinion;
with one, the trade a change makes (fewer silent mistakes, more questions) is written down.

WHAT IS TRUTH. Only what the reader chose, never what the engine wrote:

* a sample the reader labelled by hand — the ``keuzes.json`` a label page writes:
  ``{"keuzes": {<transaction id>: <category id> | "geen" | "onbekend"}}``. "onbekend" (the
  reader could not say) is dropped from the denominator and counted; "geen" (no category
  applies) means the engine should ASK — the fallback is the right answer there;
* the rows filed by hand (``is_manual_override``) in a ledger — the live one, or a backup taken
  before a reset wiped the flags, which is how the reader's 470 corrections survive a level-2
  reset as truth.

THE SAMPLE IS A MEASURING STICK, NEVER TRAINING DATA (owner, 22 September 2026). Nothing here
learns from it: the fold models, the simulated memory and the simulated user aliases are built
from the corrections alone — the rows that ARE training data in production, because a correction
is what `retrain_model` and `remember_override` see. The sample is only measured, and its error
patterns are read for rules that hold in general, never for one row.

Truth files live OUTSIDE the repository (``private/…``): they carry transaction ids of one
person's ledger. This script prints and writes counts and category ids only — never a name,
never an amount.

FOUR CONDITIONS, because "how good is it" has four honest answers (owner, 22 September 2026:
measure a new user without corrections and a user with them, separately):

* **live** — the engine exactly as this ledger has it: its memory, its user aliases, the model
  file beside the database if there is one. What the reader sees today.
* **fresh** — a new install: memory empty, user aliases hidden, no model. The shipped lists and
  the rules of the engine, and nothing the reader ever taught it.
* **cold** — a reader WITH corrections meets a counterparty the corrections never touched:
  memory empty, user aliases hidden, the model trained on the corrections of OTHER
  counterparties (five group folds keyed on the normalised name). The measure of what the model
  generalises.
* **corrections** — a reader with corrections meets a counterparty they corrected before: memory
  and user aliases rebuilt from the corrections outside the fold (the way ``remember_override``
  and ``learn_merchant_alias`` would have built them), the model trained on those rows too
  (five row folds). What the memory must never lose.

The corrections are the reader's OLD choices, from before the reset, and the reader says they
hold mistakes — that is why the reset happened. So they are the training pool of the "with
corrections" scenarios and a truth set that is REPORTED, never floored; the floors stand on the
fresh sample alone. Where the two sets touch the same counterparty the run prints how often they
disagree, so the old set's reliability is a number rather than a feeling.

The deterministic stages run through the engine's own ``_collect_deterministic_evidence``, with
the seeded merchant aliases rebuilt in memory from the shipped lists by the current code (the
ledger's table is that seed's history, not the tree under test — ``--aliases-from ledger`` reads
it anyway); the model is the app's own pipeline fitted in memory and never written — the model
path derives from ``DATABASE_URL``, so a real retrain against this ledger would replace the LIVE
model. The ledger is opened ``mode=ro&immutable=1`` and nothing is written beside it either (no
``-wal``, no ``-shm``), which is what lets this run as any user next to the running service.

THE FIGURES, per condition and per truth set:

* accuracy — final answer equals the truth; a row the engine asks about counts as wrong here,
  so putting everything on "ask" is not a way to pass;
* precision@auto — of the rows the engine answered without the fallback, the share it got right
  (before the cut; what the cut files is precision_filed). The owner's rule of 22 September 2026:
  automatic filing only where the filed precision is >= 98 %; the per-stage
  and per-band tables below are what a threshold is read from;
* silent-wrong rate — filed without asking, and wrong: the mistake nobody sees;
* ask rate — the share handed to the reader BEFORE the cut (the fallback), also measured over the
  whole ledger under the live condition;
* what is FILED (#1319) — the cut of #1310 applied as ``apply_categorization`` applies it at the
  write (``automatic_filing.held_reason``, imported: an answer outside the trusted (stage, bank
  code) pairs waits as a proposal, a reader-taught one never does, a question or an internal
  transfer is not judged): the precision of what is filed with its Wilson lower bound, the
  coverage, and the rows left to ask about, here and over the whole ledger. The external model's
  certain veto is measured beside it only when ``--veto`` names a file of its answers (the
  engine's ``model_proposals.json``); without one the cut + veto figures are NOT RUN, so a
  cut-alone number is never read as the cut + veto one. The salary pass of ``recategorize_all``,
  which files after the main loop of ``apply_categorization``, is mirrored since #1647: its
  decision is the engine's own (``categorization.salary_candidates`` and ``salary_held``,
  imported), run under each condition over the whole incoming history of every employer a
  measured row belongs to — the rows under measure as the condition answered them, the reader's
  own rows as he filed them (the ledger's under live, none under fresh, the corrections outside
  the fold under cold and corrections, the drawn ones on the curve), every other row as the loop
  left it — and what it files replaces the row's answer, behind the cut and behind the cut + veto
  each, and over the whole ledger. NOT mirrored: the other writers of #1354 that file outside
  that loop;
* the model alone: top-1, coverage and precision above its threshold, precision per band — a
  precision over fewer than ten rows is reported, never floored, and a floor on it is not measured (#1985);
* one fit of the model on every truth row: seconds and resident memory, on the CPU set this runs
  under (the box has two cores for everything).

FLOORS RATCHET (ADR-0008's shape): ``scripts/categorisation_floors.json`` holds the best value
measured so far per figure on the sample under fresh, cold and corrections; ``--ratchet`` moves a
floor only in the good direction; a run below a floor exits 1 and names the figure. A run with
nothing to compare against — no truth file, a truth whose fingerprint moved, zero of its rows in
the ledger, a floored figure left unmeasured, a figure it floors measured with no floor in the file
(#1591) — says NOT RUN on its last such line and exits
``NOT_RUN_EXIT``, which the preflight's stage runner lists beside the other checks it did not
measure: never red for it, and never falsely green either (#1319; until then it exited 0 and read
as a passing stage). The floors file names the truth and corrections files it was made from, and
``--pinned`` reads exactly those; the pin on the floors file itself is in
``scripts/test_measure_categorisation.py``.

A TESTER'S LABELS FILE (#1914, the second ledger #1319 waits for). ``--labels`` reads the file a test
round writes (``/tester/labels.csv``) instead of walking a ledger: the tester's choice is the truth,
and the engine's answer, its stage, why it waited, whether the reader taught it and the bank's code
are in the file. Per cut the engine knows (``automatic_filing.CUTS``: the allowlist of 23 September
2026, and the rule of #1914 without and with the payment families) it prints measurement 2 of #1314
unchanged, through the engine's own ``held_reason`` and the figures above: coverage (filed / the rows
labelled with a category, "I don't know" and unlabelled rows left out and counted; a labelled row
whose decision the retention prune dropped counts as not filed, and the run says how many), precision
(filed and the tester's choice / filed) and the Wilson lower bound. A row the model vetoed stays held
wherever a cut lets its pair through; a row held outside the cut when it was decided was never put to
the model, so a cut that files it files it without the veto, and the run says how many. The salary
pass is not mirrored: fifty sampled rows hold no employer's history. Counts only; nothing is written.

THE LINE ON THE LABELS (#1926). The start files what the cut the engine files by (``automatic_filing.CUT``)
now files only once a tester's labels measured that cut at the engine's line, recorded in
``automatic_filing.CUTS_ON_THE_LABELS`` as the filed and right counts this prints. The line is the
owner's of 4 October 2026 (#1946): 100 % right over at least ``automatic_filing.LINE_ROWS`` (50) rows the
cut files; one error and it asks. So the run compares what that cut files and how many are right with
the line, prints the figure it compared, and exits 1 when a file is under it. A cut that files none of
the rows is under it.

Usage:
    backend/.venv/bin/python scripts/measure_categorisation.py \\
        --ledger backend/data/balance.db \\
        --truth <the label page's keuzes.json, kept outside the repo> \\
        --corrections backend/data/backups/manual/balance.db.pre-reset-all.<stamp>.bak \\
        --out <a JSON path outside the repo> [--ratchet] [--skip-ledger] [--label <text>] \\
        [--veto <the engine's model_proposals.json>]

    backend/.venv/bin/python scripts/measure_categorisation.py --ledger backend/data/balance.db \\
        --pinned <truth directory> <backup directory> --skip-ledger      # what the preflight runs

    backend/.venv/bin/python scripts/measure_categorisation.py --labels <the tester's labels file>

    taskset -c 0,1 in front of it pins the fit to two cores, which is the deployment's ceiling.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import hashlib
import inspect
import io
import json
import os
import random
import re
import resource
import sqlite3
import sys
import time
from collections import Counter, defaultdict, namedtuple
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

# Two cores is the deployment; a fit that spreads over twenty here measures nothing about the box
# it will run on. Set before numpy is imported anywhere.
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")

REPO = Path(__file__).resolve().parents[1]
# `BALANCE_GATE_BACKEND` points the gate at another checkout's backend — a worktree at an older commit —
# so one gate measures every step of a block against the same frozen truth.
BACKEND = Path(os.environ.get("BALANCE_GATE_BACKEND") or REPO / "backend").resolve()
FLOORS_DEFAULT = REPO / "scripts" / "categorisation_floors.json"
FOLDS = 5
# Confidence bands, highest first. The engine's own constants sit at 0.98 (memory), 0.97 (user
# alias), 0.95 (rule), 0.90 (specific dictionary hit, MCC, code), 0.80 (single-token dictionary
# hit), 0.65 (ML threshold), 0.55 (description keyword) — the edges below separate exactly those.
BANDS = ((0.95, ">=0.95"), (0.90, "0.90-0.95"), (0.80, "0.80-0.90"), (0.65, "0.65-0.80"), (0.0, "<0.65"))
UNKNOWN = "onbekend"
NONE = "geen"
CAT_UNCATEGORIZED = "cat_uncategorized"
CAT_INTERNAL = "cat_internal"
CAT_SALARY = "cat_salary"
# The gate's own label for what the salary pass files (#1647); the engine files it under its description stage.
SALARY_STAGE = "salary_pass"

# figure key -> "up" (higher is better) | "down" (lower is better). The keys are
# "<truth set>.<condition>.<figure>" plus the two resource figures.
DIRECTIONS = {
    "accuracy": "up",
    "precision_auto": "up",
    "silent_wrong_rate": "down",
    "ask_rate": "down",
    "precision_filed": "up",
    "coverage_filed": "up",
    "precision_filed_veto": "up",
    "coverage_filed_veto": "up",
    "ask_rate_after_cut": "down",
    "ml_precision_above_threshold": "up",
    "ml_precision_band_95": "up",
    "fit_seconds": "down",
    "fit_rss_mb": "down",
}
# WHAT RATCHETS. Accuracy and the precision of what was answered without the fallback, the model's
# own precision — and, since #1319, the precision AND the coverage of what the cut actually files.
# The ask rate before the cut is reported and never floored: accuracy already counts a question as a
# wrong answer, so moving a CORRECT row onto "ask" lowers accuracy and is refused, while moving a
# WRONG row onto "ask" leaves accuracy alone and raises precision — the one trade the owner's 98 %
# rule asks for. What is filed is floored on BOTH sides because that trade needs a limit: a
# precision floor alone passes a cut that holds everything back, a coverage floor alone passes one
# that files everything, and only the two together hold the cut where the owner put it — which
# #1319 asks him to keep or tighten on a second ledger, never to find moved without a run saying so.
# The cut + veto figures are reported, not floored: the veto reads a cache of an outside model's
# answers that its nightly job rewrites, so they move with that model, not with this code.
# The silent-wrong COUNT is reported and not floored either: as a share of all rows
# it refuses any growth in coverage at constant precision (twenty more rows filed right and one
# wrong reads as worse), and precision@auto already is the silent-wrong share of what was filed.
RATCHETED = {"accuracy", "precision_auto", "precision_filed", "coverage_filed",
             "ml_precision_above_threshold", "ml_precision_band_95"}
# The model's own precision counts only over this many rows, above its threshold or in the top band:
# two right of three set a floor one row could move (#1985). Under it the figure is reported and
# not measured — the owner's of 4 October 2026, the bound the band figure already had.
ML_FLOOR_MIN_ROWS = 10
# The sample only: the old corrections are a scenario's input and a reported set, not a floor
# (the reader distrusts them). Live is reported too: it moves with the ledger, not with the code.
RATCHETED_SETS = {"sample"}
RATCHETED_CONDITIONS = {"fresh", "cold", "corrections"}
# The fit's cost is a CEILING, not a ratchet: §6 of the report — two cores, 3 GB for everything,
# a retrain of 8.6k rows measured at 27-49 s and +390 MB. Written once, never moved by --ratchet.
CEILINGS = {"fit.fit_seconds": 49.0, "fit.fit_rss_mb": 390.0}
# THE STAGE RUNNER'S NOT RUN STATUS (STAGE_NOT_RUN_EXIT in scripts/lib/stage_runner.sh, #1319):
# sysexits' EX_NOINPUT. A run with nothing to compare against exits this, its reason on the last
# line that starts "NOT RUN", and the preflight lists it — rather than 0, which it showed as green.
NOT_RUN_EXIT = 66


def rss_mb() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def below_floors(flat: dict[str, float], floors: dict[str, float]) -> list[str]:
    """Every measured figure that is worse than its floor, named. Empty when the run may pass."""
    worse: list[str] = []
    for key, value in flat.items():
        floor = floors.get(key)
        if floor is None:
            continue
        direction = DIRECTIONS[key.rsplit(".", 1)[1]]
        if (direction == "up" and value < floor - 1e-9) or (direction == "down" and value > floor + 1e-9):
            worse.append(f"{key}: {value} is worse than the floor {floor}")
    return worse


def wilson_lower(ok: int, n: int, z: float = 1.96) -> float:
    """The Wilson score lower bound of ``ok`` right out of ``n``, at 95 %: how low the precision may be.

    98.0 % on 303 rows is six mistakes, and its lower bound is 95.7 % — the owner's own reading of it
    was "reached, not proven" (#1319). A precision printed without its bound reads as a certainty.
    """
    if n <= 0:
        return 0.0
    p = ok / n
    centre = p + z * z / (2 * n)
    margin = z * ((p * (1 - p) + z * z / (4 * n)) / n) ** 0.5
    return (centre - margin) / (1 + z * z / n)


def held_by_cut(held_reason: Any, final_stage: str, detail: Any, code: str | None, final: str,
                answer: Any, *, ml_stage: str) -> str | None:
    """Why the cut keeps this answer as a proposal, or None — the engine's rule over the gate's labels.

    ``apply_categorization`` judges every answer but a question (``cat_uncategorized``) and an
    internal transfer, so neither is judged here. Both models — the reader's own and the places
    model this script labels ``ml_places`` — are filed by the engine under its ML stage, so that is
    the stage ``held_reason`` gets, never a label of this script's that could drift out of step with
    the trusted pairs.
    """
    if final == CAT_UNCATEGORIZED or final_stage == "internal_transfer":
        return None
    stage = ml_stage if final_stage in ("ml", "ml_places") else final_stage
    return held_reason(stage, detail, code, final, answer)


def final_of(rec: dict[str, Any], held_key: str = "held") -> str:
    """The row's answer beside this cut. Behind the veto the salary pass may file what it does not
    file behind the cut alone, or the other way round, and the row then carries that answer apart
    (``final_veto``, #1647)."""
    return rec.get("final" + held_key.removeprefix("held"), rec["final"])


def is_filed(rec: dict[str, Any], held_key: str = "held") -> bool:
    """Whether the engine WRITES this row's answer: a category other than the question, not held."""
    return final_of(rec, held_key) != CAT_UNCATEGORIZED and not rec.get(held_key)


def cut_figures(rows: list[dict[str, Any]], held_key: str = "held") -> dict[str, Any]:
    """What the cut leaves filed, over rows that carry a truth: how many, how right, how surely."""
    n = len(rows)
    filed = [r for r in rows if is_filed(r, held_key)]
    ok = sum(final_of(r, held_key) == r["truth"] for r in filed)
    return {
        "filed_n": len(filed), "filed_ok": ok,
        "precision_filed": round(ok / len(filed), 4) if filed else None,
        "precision_filed_wilson": round(wilson_lower(ok, len(filed)), 4) if filed else None,
        "coverage_filed": round(len(filed) / n, 4) if n else None,
        # every row the cut does not file waits for the reader: the questions AFTER the cut
        "asks_after_cut": n - len(filed),
    }


# ── a tester's labels file (#1914) ──
# The columns `/tester/labels.csv` writes for this (`app/services/tester_labels.py`), and the tester's
# answer that a row cannot be told, which leaves it out as "onbekend" does above.
LABEL_ENGINE_COLUMNS = ("engine_category_id", "engine_stage", "held_reason", "reader_taught", "bank_code")
LABEL_DONT_KNOW = "dont_know"
# A certain answer of the external model that names another category: what a row the file says the
# model vetoed is handed to the cut, so each cut judges the veto where it lets the pair through.
VETOED = {"certainty": "certain", "category_id": "(the model's other answer)"}


def read_labels(text: str) -> list[dict[str, str]]:
    """The rows of a labels file: the lines above the header start with '#' (each one cell, so a
    sentence may come quoted), and a spreadsheet that saved the file again may have used ';'."""
    text = text.lstrip("﻿")
    header = next((line for line in text.splitlines() if line.strip() and not line.lstrip('"').startswith("#")), "")
    delimiter = ";" if header.count(";") > header.count(",") else ","
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if r and not r[0].startswith("#")]
    if not rows:
        return []
    columns, *body = rows
    return [dict(zip(columns, r, strict=False)) for r in body]


def labels_figures(rows: list[dict[str, str]], held_reason: Any, cut: str, *, ml_stage: str) -> dict[str, Any]:
    """Measurement 2 of #1314, unchanged, over one labels file under one cut: what the cut files of the
    rows the tester labelled — how many, how right, how surely (``cut_figures``).

    The engine's answer, its stage and its bank code are the row's; ``held_reason`` is the engine's
    own, asked under ``cut``. A row the reader taught carries that (the stage alone cannot say it of a
    dictionary answer), and a row the model vetoed is handed a certain other answer, so each cut holds
    it where it lets the pair through. A row held outside the cut when it was decided was never put to
    the model: a cut that files it, files it without the veto (``never_vetoed`` counts them). Left out
    and counted: rows not labelled and "I don't know". A labelled row with no decision — the retention
    prune drops a decision after ninety days — is measured as not filed (``no_decision``): left out,
    it overstated the coverage.
    """
    recs: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for r in rows:
        truth = r.get("tester_choice", "")
        if not truth or truth == LABEL_DONT_KNOW:
            counts["dont_know" if truth else "unlabelled"] += 1
            continue
        answer = r.get("engine_category_id", "")
        if not answer:
            counts["no_decision"] += 1
            recs.append({"final": CAT_UNCATEGORIZED, "truth": truth, "held": None})
            continue
        detail = {"alias_source": "user"} if r.get("reader_taught") == "yes" else None
        vetoed = r.get("held_reason") == "model_veto"
        if r.get("engine_stage") == "rule" and detail is None:
            held = r.get("held_reason") or None  # a rule Balance ships: no cut reads a bank code for it (#1925)
        else:
            held = held_by_cut(lambda *a: held_reason(*a, cut=cut), r.get("engine_stage", ""), detail,
                               r.get("bank_code") or None, answer, VETOED if vetoed else None, ml_stage=ml_stage)
        counts["vetoed"] += int(held == "model_veto")
        counts["never_vetoed"] += int(r.get("held_reason") == "outside_cut" and held is None)
        recs.append({"final": answer, "truth": truth, "held": held})
    return {"n": len(recs), **cut_figures(recs),
            **{k: counts[k] for k in ("unlabelled", "dont_know", "no_decision", "vetoed", "never_vetoed")}}


def measure_labels(paths: list[str]) -> int:
    """Read each labels file and print, per cut the engine knows, what it files of the tester's rows:
    coverage, precision and the Wilson lower bound. 1 when the cut the engine files by is under the
    line on a file (#1926, #1946: 50 rows, none wrong), 0 when every measured file is at it. Nothing is written."""
    sys.path.insert(0, str(BACKEND))
    from app.services import automatic_filing as filing
    from app.services.categorization_governance import STAGE_ML

    cuts = getattr(filing, "CUTS", None)
    if cuts is None:
        print("NOT RUN — this engine predates the cuts of #1914; nothing to measure a labels file with.")
        return NOT_RUN_EXIT
    rows_needed = getattr(filing, "LINE_ROWS", 50)  # an engine from before #1946 names none; the owner's is 50
    status = NOT_RUN_EXIT
    for path in paths:
        rows = read_labels(Path(path).read_text(encoding="utf-8-sig"))
        missing = [c for c in ("tester_choice", *LABEL_ENGINE_COLUMNS) if rows and c not in rows[0]]
        if not rows or missing:
            print(f"NOT RUN — {Path(path).name}: " + ("no rows" if not rows else
                  "no " + ", ".join(missing) + " column (a file written before #1914)"))
            continue
        figures = {cut: labels_figures(rows, filing.held_reason, cut, ml_stage=STAGE_ML) for cut in cuts}
        first = figures[cuts[0]]
        print(f"[labels] {Path(path).name}: {len(rows)} rows; measured {first['n']}, {first['no_decision']} of them "
              f"without a decision (not filed); left out: {first['dont_know']} \"I don't know\", "
              f"{first['unlabelled']} not labelled")
        print(f"{'cut':12} {'n':>4} {'filed':>6} {'right':>6} {'coverage':>9} {'precision':>10} {'Wilson lo':>10}"
              f"   (the engine files by {filing.CUT})")
        for cut, fig in figures.items():
            prec, low, cov = fig["precision_filed"], fig["precision_filed_wilson"], fig["coverage_filed"]
            print(f"{cut:12} {fig['n']:>4} {fig['filed_n']:>6} {fig['filed_ok']:>6} "
                  f"{(cov if cov is not None else float('nan')):>9.4f} {(prec if prec is not None else float('nan')):>10.4f} "
                  f"{(low if low is not None else float('nan')):>10.4f}")
        print("[labels] the model's veto: " + "; ".join(
            f"{cut} holds {fig['vetoed']} by it, and files {fig['never_vetoed']} it was never asked about"
            for cut, fig in figures.items()))
        # The pass decides over an employer's whole incoming history, which fifty sampled rows are not.
        print("[labels] salary pass: not mirrored — the file holds no employer's history")
        if first["n"]:
            ours = figures[filing.CUT]
            under = ours["filed_n"] < rows_needed or ours["filed_ok"] != ours["filed_n"]
            filed = (f"files {ours['filed_n']}, {ours['filed_ok']} right" if ours["filed_n"]
                     else f"files none of the {ours['n']} rows")
            print(f"[labels] {filing.CUT} {filed}; the line: {rows_needed} rows, none wrong — "
                  f"{'under' if under else 'at'} it")
            status = 1 if under or status == 1 else 0
    return status


def salary_filings(rows: list[Any], recs: dict[str, dict[str, Any]], manual: dict[str, Any], *, candidates: Any,
                   held: Any, answer: Any, held_key: str = "held") -> set[str]:
    """The ids the engine's salary pass files as Salary, by its own decision, over these rows (#1647).

    ``rows`` are every incoming row of the employers under measure. The pass runs AFTER the main loop,
    so each row is handed to it as the loop left it: a row the reader filed himself (``manual``: id ->
    the category he chose) keeps that category and is never relabelled; any other carries what the
    loop WROTE (``recs``) — its answer, or "Uncategorized" where the cut (``held_key``) held it. A row
    in neither was not walked and is not read. ``candidates`` and ``held`` are the engine's
    ``salary_candidates`` and ``salary_held``, imported; ``answer`` gives the external model's answer
    for a row, or None. A row whose answer the reader taught (a rule, the memory, his own alias) is
    never relabelled either: the engine asks the row's latest decision for that, and here that
    decision is the one this walk just made.
    """
    view = []
    for tx in rows:
        rec = recs.get(tx.id)
        if rec is None and tx.id not in manual:
            continue
        view.append(SimpleNamespace(
            id=tx.id, counterparty_iban=tx.counterparty_iban, counterparty_name=tx.counterparty_name,
            description=tx.description, amount=tx.amount, raw_payload=tx.raw_payload,
            category_id=manual[tx.id] if rec is None else (CAT_UNCATEGORIZED if rec.get(held_key) else rec["final"]),
            is_manual_override=rec is None, is_locked_by_user=False, taught=rec is not None and bool(rec.get("taught"))))
    return {v.id for v in candidates(view) if not v.taught and held(v, answer(v)) is None}


def apply_salary_pass(recs: list[dict[str, Any]], filed: set[str], filed_veto: set[str] | None, confidence: float) -> int:
    """Write what the salary pass files into the measured rows, as its write does in the engine (#1647):
    the row's answer becomes Salary under this gate's own stage label, and it is filed. Behind the veto
    the pass is decided again (``filed_veto``); where the two disagree the row carries the veto's
    answer apart, so each set of figures reads its own. Returns how many rows the pass filed."""
    n = 0
    for r in recs:
        cut, behind_veto = r["id"] in filed, filed_veto is not None and r["id"] in filed_veto
        if filed_veto is not None and cut != behind_veto:
            r["final_veto"] = CAT_SALARY if behind_veto else r["final"]
        if behind_veto:
            r["held_veto"] = None
        if cut:
            r.update(final=CAT_SALARY, final_stage=SALARY_STAGE, final_conf=confidence, held=None)
            r["stages"][SALARY_STAGE] = (CAT_SALARY, confidence)
            n += 1
    return n


def flat_figures(figures: dict[str, Any]) -> dict[str, float]:
    """The figures a floor is compared with, per truth set and condition, keyed
    "<truth set>.<condition>.<figure>"; the ledger walk and the fit add theirs beside them. The
    model's two precisions only from ``ML_FLOOR_MIN_ROWS`` rows each: under that, not measured."""
    flat: dict[str, float] = {}
    for set_name, conds in figures.items():
        for cond, fig in conds.items():
            if not fig.get("n"):
                continue
            for key in ("accuracy", "precision_auto", "silent_wrong_rate", "ask_rate",
                        "precision_filed", "coverage_filed", "precision_filed_veto", "coverage_filed_veto"):
                if fig.get(key) is not None:
                    flat[f"{set_name}.{cond}.{key}"] = fig[key]
            ml = fig.get("ml_alone") or {}
            for figure, n in (("precision_above_threshold", "n_above_threshold"), ("precision_band_95", "n_band_95")):
                if ml.get(figure) is not None and ml.get(n, 0) >= ML_FLOOR_MIN_ROWS:
                    flat[f"{set_name}.{cond}.ml_{figure}"] = ml[figure]
    return flat


def ratchet_floors(flat: dict[str, float], floors: dict[str, float]) -> tuple[dict[str, float], int]:
    """The floors after this run: every ratcheted figure moved to the measured value where that is
    better, never where it is worse; the ceilings written once and left alone. Returns the new
    floors and how many moved."""
    out = dict(floors)
    moved = 0
    for key, value in flat.items():
        parts = key.split(".", 2)
        if len(parts) != 3 or parts[2] not in RATCHETED or parts[0] not in RATCHETED_SETS or parts[1] not in RATCHETED_CONDITIONS:
            continue
        direction = DIRECTIONS[parts[2]]
        floor = out.get(key)
        if floor is None or (direction == "up" and value > floor) or (direction == "down" and value < floor):
            out[key] = value
            moved += 1
    for key, ceiling in CEILINGS.items():
        out.setdefault(key, ceiling)
    return out, moved


def unfloored_figures(flat: dict[str, float], floors: dict[str, float]) -> list[str]:
    """Every figure this run measured that the ratchet floors and the floors file does not.

    A FIGURE WITH NO FLOOR WAS COMPARED WITH NOTHING (#1591). #1319 floored what the cut files, but the
    file was not ratcheted after it: no floor stood under the filed precision or coverage, and a filed
    precision of 50 % read as green. What counts as floored is the ratchet's own rule, so the two
    cannot drift apart.
    """
    wanted, _ = ratchet_floors(flat, {})
    return sorted(k for k in wanted if k in flat and k not in floors)


def floors_are_comparable(floors_doc: dict[str, Any], truth_sha: str, corrections_sha: str = "") -> bool:
    """Whether this run may be FAILED against these floors.

    A floor is a figure measured against one truth file. The reader keeps labelling — every new row
    is a new sha and a different denominator — and eight rows he added mid-block read as a 4-point
    regression of code that had not changed (22 September 2026). A run against another truth still
    prints every figure and still says which ones sit below; it does not turn the tree red, because
    the comparison it would fail on is not the one the floors were made from — and it does not turn
    it green either: it ends NOT RUN (#1319). Re-baseline with ``--rebaseline`` and the floors carry
    the new sha again.

    The corrections backup is a truth as well — the training pool of cold and corrections, so another
    backup moves those figures — and carries its own fingerprint since #1319. A file of floors
    without one of the two fingerprints predates that check and compares on the other.
    """
    for key, sha in (("truth_sha", truth_sha), ("corrections_sha", corrections_sha)):
        if floors_doc.get(key) and sha and floors_doc[key] != sha:
            return False
    return True


def gate_verdict(*, worse: bool, comparable: bool, has_floors: bool, unmeasured: list[str],
                 unfloored: list[str], measured_rows: int) -> tuple[int, str]:
    """The run's exit status and, for a run that is NOT RUN, the line that says why.

    NOT RUN IS NOT GREEN (#1319). A run against a moved truth, a run that found none of the truth's
    rows in the ledger and a run that left a floored figure unmeasured all exited 0 until then, and
    the preflight showed each as a passing stage: a gate that compared nothing, reading as one that
    compared and was satisfied. A figure below its floor on the SAME truth is still the one red. A
    figure the ratchet floors, measured with no floor in the file to compare it to, is the same case
    (#1591).
    """
    if has_floors and not comparable:
        return NOT_RUN_EXIT, ("NOT RUN — the truth moved since the floors were set, so nothing was compared; "
                              "re-baseline with --rebaseline and the owner's sentence once the labelling is done")
    if worse:
        return 1, ""
    if not measured_rows:
        return NOT_RUN_EXIT, "NOT RUN — zero rows measured: none of the truth's rows is in this ledger"
    if unmeasured:
        return NOT_RUN_EXIT, f"NOT RUN — {len(unmeasured)} floored figure(s) not measured this run: {', '.join(unmeasured)}"
    if unfloored:
        return NOT_RUN_EXIT, (f"NOT RUN — {len(unfloored)} measured figure(s) with no floor to compare to: "
                              f"{', '.join(unfloored)}; --ratchet writes their floors")
    return 0, ""


@contextlib.contextmanager
def opened_copy(path: str) -> Iterator[str]:
    """A file as it reads: a backup copy, encrypted since #2081 (the pre-reset backups in
    `backups/manual` are), opened with the installation's key into a file beside it and removed
    after; any other file as it is. The bytes are those the copy was made of, so a fingerprint taken
    before the copy was encrypted still matches."""
    with open(path, "rb") as fh:
        encrypted = fh.read(16) == b"Balance copy v1\x00"
    if not encrypted:
        yield path
        return
    sys.path.insert(0, str(BACKEND))
    from scripts.backup_copy import installation_secret_key

    from app.services import backup_cipher

    with backup_cipher.opened(Path(path), secret_key=installation_secret_key()) as plain:
        yield str(plain)


def fingerprint(paths: list[str]) -> str:
    """The first 16 hex of one sha256 over the files' bytes, in order — for a single file what
    ``sha256sum`` prints — or "" for none. Read in chunks: a pre-reset backup is a whole ledger."""
    if not paths:
        return ""
    digest = hashlib.sha256()
    for p in paths:
        with opened_copy(p) as readable, open(readable, "rb") as fh:
            while chunk := fh.read(1 << 20):
                digest.update(chunk)
    return digest.hexdigest()[:16]


def pinned_paths(floors_doc: dict[str, Any], truth_dir: Path, corrections_dir: Path) -> tuple[list[str], list[str]]:
    """The truth and corrections files the floors were made from, where this box keeps them.

    PINNED BY NAME (#1319). The preflight used to take the newest label file and the newest pre-reset
    backup by modification time, so a second backup or a copy of the label file became the truth
    without a word. The floors file names its files now, and ``--pinned`` reads those or nothing.
    """
    return ([str(truth_dir / name) for name in floors_doc.get("truth_files", [])],
            [str(corrections_dir / name) for name in floors_doc.get("corrections_files", [])])


def floors_pins(truth: list[str], corrections: list[str]) -> dict[str, Any]:
    """What a --ratchet or --rebaseline writes beside the floors: the files by name, which the preflight's
    --pinned reads and no others (#1319), and the backup's fingerprint, read from the backup itself.

    The fingerprint #1319 added to the file by hand was empty, and an empty one compares a run against
    any backup; once a ratchet has written it, another backup ends NOT RUN (#1591).
    """
    return {"truth_files": [Path(p).name for p in truth], "corrections_files": [Path(p).name for p in corrections],
            "corrections_sha": fingerprint(corrections)}


def rebaseline_refusal(reason: str, comparable: bool) -> str | None:
    """Why this re-baseline may not happen, or None when it may.

    A FLOOR GOES DOWN ONLY WITH THE OWNER'S WORD (his decision of 22 September 2026), so the flag
    takes his sentence and the file records it; and a re-baseline against the truth the floors were
    already made from is a ratchet, not a re-baseline.
    """
    if not reason.strip():
        return "--rebaseline needs the owner's reason in one sentence; it is what the file records."
    if comparable:
        return "--rebaseline is for a truth the floors were NOT made from; this run reads the same one. Use --ratchet."
    return None


def rebaselined_floors(flat: dict[str, float], previous: dict[str, float]) -> tuple[dict[str, float], str]:
    """The floors as THIS run measured them — what a new truth needs, where a ratchet only climbs.

    Every ratcheted figure is set to what was measured, up or DOWN, and the ceilings stay what they
    are. Only the truth's fingerprint may earn this; the sentence it writes into ``reset_note`` is
    the record that a floor moved down because the measuring stick changed, never to make a run pass.
    """
    fresh, moved = ratchet_floors(flat, {})
    lowered = sorted(k for k, v in fresh.items() if k in previous and v < previous[k])
    note = (", ".join(f"{k} {previous[k]:.4f} -> {fresh[k]:.4f}" for k in lowered) if lowered
            else "no figure fell")
    return fresh, note


def floors_document(previous: dict[str, Any], *, ledger: str, truth_rows: dict[str, int], truth_sha: str,
                    measured_at: str, floors: dict[str, float], truth_files: list[str] | None = None,
                    corrections_files: list[str] | None = None, corrections_sha: str = "") -> dict[str, Any]:
    """The floors file as the ratchet writes it. A floor that was deliberately LOWERED carries its
    reason in ``reset_note``; the rewrite keeps it, because that note is the only record that the
    move was a measurement correction and not a run being made to pass."""
    doc: dict[str, Any] = {
        "_": "Categorisation floors — the best figure measured so far on the reader's fresh sample per condition and figure "
             "(scripts/measure_categorisation.py). Percentages and seconds only; the truth files stay outside the repo. "
             "A floor moves in the good direction only (--ratchet), never back.",
        "ledger": ledger, "truth_rows": truth_rows, "truth_sha": truth_sha,
        # the files by name and the backup's own fingerprint: what the preflight's --pinned reads (#1319)
        "truth_files": truth_files or [], "corrections_files": corrections_files or [],
        "corrections_sha": corrections_sha,
        "ratcheted_at": measured_at,
        "floors": dict(sorted(floors.items())),
    }
    if previous.get("reset_note"):
        doc["reset_note"] = previous["reset_note"]
    return doc


# ── truth ──────────────────────────────────────────────────────────────────────────────────────

def load_sample_truth(path: Path) -> tuple[dict[str, str], int]:
    """The label page's file → ``{id: category}``, and how many rows were "onbekend"."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    choices = raw.get("keuzes", raw) if isinstance(raw, dict) else {}
    truth: dict[str, str] = {}
    unknown = 0
    for tx_id, choice in choices.items():
        if choice == UNKNOWN:
            unknown += 1
            continue
        truth[str(tx_id)] = CAT_UNCATEGORIZED if choice == NONE else str(choice)
    return truth, unknown


def load_corrections_truth(db_path: Path) -> dict[str, str]:
    """The hand-filed rows of a ledger (or a backup of one, `opened_copy`) → ``{id: category}``."""
    with opened_copy(str(db_path)) as readable:
        con = sqlite3.connect(f"file:{readable}?mode=ro&immutable=1", uri=True)
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(transactions)")}
            dup = "AND duplicate_of_id IS NULL" if "duplicate_of_id" in cols else ""   # a copy older than the column
            rows = con.execute(
                f"SELECT id, category_id FROM transactions WHERE is_manual_override = 1 AND category_id IS NOT NULL {dup}"  # noqa: S608 — the clause is this script's own constant
            ).fetchall()
        finally:
            con.close()
    return {str(i): str(c) for i, c in rows}


# ── the engine, read-only ─────────────────────────────────────────────────────────────────────

def fold_of(key: str) -> int:
    return int(hashlib.sha256(key.encode()).hexdigest(), 16) % FOLDS  # a bucket, and the key is a counterparty name


async def run(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(BACKEND))
    ledger = Path(args.ledger).resolve()
    # The model path derives from DATABASE_URL: pointing it at the ledger is what makes "live"
    # read the model file beside THIS database. Nothing here ever writes that file.
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{ledger}"

    import numpy as np
    from sqlalchemy import select, text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.orm import lazyload, noload

    from app.models.category import Category
    from app.models.merchant import MerchantAlias
    from app.models.rule import Rule
    from app.models.transaction import Transaction
    from app.services import categorization, categorization_ml, category_memory, merchant_lookup
    from app.services.categorization import (
        _category_absent,
        _collect_deterministic_evidence,
        _deterministic_priority,
        _evaluate_default_fallback,
        _sign_contradicts,
        load_category_ids,
        load_income_category_ids,
    )
    from app.services.categorization_governance import (
        STAGE_ML,
        normalize_stage_order,
        normalize_thresholds,
    )
    from app.services.categorization_ml import (
        _SKIP_CATEGORIES,
        _build_feature_row,
        suggest_from_text,
    )
    from app.services.category_memory import _is_shared_iban, derive_keys, preload_memory_index

    t0 = time.time()
    engine = create_async_engine(f"sqlite+aiosqlite:///file:{ledger}?mode=ro&immutable=1&uri=true")
    Session = async_sessionmaker(engine, expire_on_commit=False)

    # ── truth sets ──
    truth_sets: dict[str, dict[str, str]] = {}
    unknown_total = 0
    for p in args.truth or []:
        t, unknown = load_sample_truth(Path(p))
        truth_sets.setdefault("sample", {}).update(t)
        unknown_total += unknown
    # THE TRUTH IS A FILE THAT CAN MOVE: the label page writes every choice at once, and on
    # 22 September 2026 the reader labelled five more rows between two runs of this gate, which read
    # as a regression of the code. The floors carry the truth's fingerprint; a run against another
    # truth says so before it compares anything.
    truth_sha = fingerprint(args.truth or [])
    for p in args.corrections or []:
        truth_sets.setdefault("old", {}).update(load_corrections_truth(Path(p)))
    # The backup is a truth too — the training pool of cold and corrections — and another backup
    # moves those figures as surely as another label file moves the sample's (#1319). Its
    # fingerprint, read here, is what a --ratchet or --rebaseline pins beside the floors (#1591).
    pins = floors_pins(args.truth or [], args.corrections or [])
    corrections_sha = pins["corrections_sha"]
    if not truth_sets:
        print("NOT RUN — no truth file given (--truth / --corrections); nothing to measure against.")
        return NOT_RUN_EXIT
    # Every row either set says something about; the sample's label wins where both do.
    union: dict[str, str] = dict(truth_sets.get("old", {}))
    union.update(truth_sets.get("sample", {}))

    # ── the dictionary stage under a condition ──
    # One monkeypatch serves both non-live conditions: hide the ledger's own user aliases (cold and
    # corrections alike — that condition rebuilds them from the fold's training rows instead) and
    # answer first from the simulated user aliases when there are any.
    _orig_lookup = merchant_lookup._lookup_by_phrases
    state: dict[str, Any] = {"hide_user": False, "sim_aliases": None}
    # THE SEEDED ALIASES ARE THE CODE'S, NOT THE LEDGER'S. A ledger's merchant table is the shipped
    # lists as they were seeded — with the normaliser of that day, the countries of that day — and
    # measuring it measures the ledger's seed history rather than the tree under test (22 September
    # 2026: the ledger held "&"-aliases in a form the normaliser no longer produces, dead and so
    # never wrong, and read 0.4 pt better than a fresh seed would). So the seeded names are rebuilt
    # in memory from the shipped files with the current code — the curated list first, then every
    # country of the places fixture, the way the seed itself orders them — and stand in for the
    # ledger's seeded rows; only the ledger's OWN user aliases are read from it. `--aliases-from
    # ledger` measures the table as it stands; `--aliases-from <db>` another database's table.
    other_aliases: dict[str, tuple[str, str]] | None = None
    if args.aliases_from == "ledger":
        print("[gate] aliases: the ledger's own merchant table, as it stands")
    elif args.aliases_from:
        con = sqlite3.connect(f"file:{Path(args.aliases_from).resolve()}?mode=ro&immutable=1", uri=True)
        try:
            other_aliases = {
                s_: (c, src) for s_, c, src in con.execute(
                    "SELECT search_string, category_id, source FROM merchant_aliases "
                    "WHERE alias_type = 'name' AND source != 'user'"
                )
            }
        finally:
            con.close()
        print(f"[gate] aliases from {Path(args.aliases_from).name}: {len(other_aliases)} seeded names stand in for the ledger's")
    else:
        from app.services import merchant_fixture, merchant_seed

        other_aliases = {}
        for _name, cat, ns, _kind in merchant_seed._curated_entries():
            other_aliases.setdefault(ns, (cat, "curated"))
        recs = merchant_fixture.load_fixture_records()
        countries = set(args.countries.upper().split(",")) if args.countries else merchant_fixture.fixture_countries(recs)
        # The cash machines of the installation's own country alone, as the loader keeps them (#2131),
        # where the backend under test has that rule.
        own: dict[str, str] = {}
        if "cash_country" in inspect.signature(merchant_fixture.fixture_entries).parameters:
            from app.core.region import installation_country

            own["cash_country"] = installation_country()
        for e in merchant_fixture.fixture_entries(recs, countries, **own):
            other_aliases.setdefault(e["search_string"], (e["category_id"], merchant_fixture.SOURCE))
        del recs
        print(f"[gate] aliases: the shipped lists as the current code seeds them — {len(other_aliases)} names, "
              f"{len(countries)} fixture countr{'y' if len(countries) == 1 else 'ies'}")
    # the engine's R6 rule — a channel row without a party never reaches the model — when the code has it
    is_channel = getattr(merchant_lookup, "is_payment_channel", lambda _n: False)
    party = getattr(merchant_lookup, "channel_party", lambda _n, _d: None)
    # The seeded rows the current code's hygiene rule refuses are pruned at the service's next
    # start; reading them here would measure the ledger's past, not the code under test.
    hygienic = getattr(merchant_lookup, "alias_is_hygienic", lambda _s, _src: True)

    # The same phrase filters as `_lookup_by_phrases` itself: a first-name brand only in its shop's
    # shape, `holding` (a payment channel's party, #1881), which this copy did not take and so
    # crashed the run on the first channel row, and `surname` (#2024): no answer when every hit
    # lies in the surname of a name written as a person's.
    first_names = getattr(merchant_lookup, "_FIRST_NAME_BRANDS", {})

    async def _lookup_patched(db, normalized, *, holding=None, surname=None):
        def only_the_surname(found: list[str]) -> bool:
            return surname is not None and all(f" {p} " in f" {surname} " for p in found)

        phrases = [p for p in merchant_lookup._phrase_windows(normalized)
                   if p not in first_names or first_names[p].match(normalized)]
        if holding is not None:
            phrases = [p for p in phrases if f" {holding} " in f" {p} "]
        if not phrases:
            return None
        sim = state["sim_aliases"]
        if sim:
            hits = [(p, sim[p]) for p in phrases if p in sim]
            if hits and not only_the_surname([p for p, _cat in hits]):
                p, cat = max(hits, key=lambda h: len(h[0]))
                return cat, p, "user"
        where = [MerchantAlias.alias_type == "name", MerchantAlias.search_string.in_(phrases)]
        if state["hide_user"]:
            where.append(MerchantAlias.source != "user")
        if other_aliases is not None:
            where.append(MerchantAlias.source == "user")
        rows = list((await db.execute(
            select(MerchantAlias.category_id, MerchantAlias.search_string, MerchantAlias.source).where(*where)
        )).all())
        if other_aliases is not None:
            Row = namedtuple("Row", "category_id search_string source")  # noqa: PYI024 — a local shape for the same max() below
            rows += [Row(c, p_, src) for p_ in phrases if (hit := other_aliases.get(p_)) for c, src in [hit]]
        rows = [r for r in rows if r.source == "user" or hygienic(r.search_string, r.source)]
        if not rows or only_the_surname([r.search_string for r in rows]):
            return None
        best = max(rows, key=lambda r: (len(r.search_string), -merchant_lookup._source_rank(r.source)))
        return best.category_id, best.search_string, best.source

    merchant_lookup._lookup_by_phrases = _lookup_patched
    # The IBAN alias path in `_lookup_merchant_uncached` reads the ledger's table directly; the
    # shipped lists carry no IBAN aliases, so in shipped mode — and whenever user aliases are hidden
    # — every IBAN counts as a shared acquirer's and the path is skipped. Measured on the production
    # copy before this: twelve of fourteen answers at 0.97 came from user IBAN aliases learned before
    # the shared-IBAN guard existed, on a run that was supposed to hide the reader's learning.
    _orig_shared_acquirer = merchant_lookup._is_shared_acquirer_iban

    def _shared_acquirer_patched(iban_clean: str) -> bool:
        if other_aliases is not None or state["hide_user"]:
            return True
        return _orig_shared_acquirer(iban_clean)

    merchant_lookup._is_shared_acquirer_iban = _shared_acquirer_patched

    # ── the model, in memory only ──
    # The app's own pipeline and calibration (categorization_ml._build_pipeline,
    # calibrate_auto_threshold): what is measured is what ships. An engine without the calibration
    # (main before R5) measures with the policy's threshold alone.
    build_pipeline = categorization_ml._build_pipeline if hasattr(categorization_ml, "_build_pipeline") else None
    calibrate = getattr(categorization_ml, "calibrate_auto_threshold", None)
    if build_pipeline is None:
        from sklearn.compose import ColumnTransformer
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import OneHotEncoder, StandardScaler

        def build_pipeline():
            pre = ColumnTransformer(transformers=[
                ("text_word", TfidfVectorizer(analyzer="word", ngram_range=(1, 3), min_df=1, max_features=30_000, sublinear_tf=True), 0),
                ("text_char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, max_features=15_000, sublinear_tf=True), 0),
                ("numeric", Pipeline(steps=[("scaler", StandardScaler())]), [1, 2, 3]),
                ("day_of_week", OneHotEncoder(handle_unknown="ignore"), [4]),
                ("bank_code", OneHotEncoder(handle_unknown="ignore"), [5]),
            ], remainder="drop")
            return Pipeline([("features", pre), ("clf", LogisticRegression(max_iter=1000, C=3.0, solver="lbfgs", class_weight="balanced"))])

    def feature_row(tx: Any) -> list[object]:
        return _build_feature_row(counterparty_name=tx.counterparty_name, description=tx.description,
                                  amount=tx.amount, booking_date=tx.booking_date, counterparty_iban=tx.counterparty_iban)

    class FoldModel:
        def __init__(self, pipe: Any, labels: list[str], threshold: float | None) -> None:
            self.pipe, self.labels, self.threshold = pipe, labels, threshold

        def suggest(self, tx: Any) -> list[tuple[str, float]]:
            row = feature_row(tx)
            if not str(row[0]).strip():
                return []
            proba = self.pipe.predict_proba(np.array([row], dtype=object))[0]
            out: list[tuple[str, float]] = []
            for idx in proba.argsort()[::-1][:3]:
                c, p = str(self.labels[int(idx)]), float(proba[idx])
                if p < 0.05:
                    break
                if c in _SKIP_CATEGORIES:
                    continue
                out.append((c, p))
            return out

    def fit_model(rows: list[tuple[Any, str]]) -> tuple[FoldModel | None, float]:
        """``rows`` = (transaction, truth category). Two classes at least, else no model."""
        from sklearn.preprocessing import LabelEncoder

        rows = [(tx, c) for tx, c in rows if c not in _SKIP_CATEGORIES]
        if len({c for _, c in rows}) < 2:
            return None, 0.0
        X = np.array([feature_row(tx) for tx, _ in rows], dtype=object)
        le = LabelEncoder()
        y = le.fit_transform([c for _, c in rows])
        t = time.time()
        threshold = calibrate(X, y, [group_key(tx) for tx, _ in rows]) if calibrate is not None else None
        pipe = build_pipeline()
        pipe.fit(X, y)
        return FoldModel(pipe, list(le.classes_), threshold), time.time() - t

    class LiveModel:
        """The model file beside the ledger, with the threshold it was calibrated to."""

        threshold = getattr(categorization_ml, "auto_threshold", lambda: None)()

        @staticmethod
        def suggest(tx: Any) -> list[tuple[str, float]]:
            return [(s.category_id, s.confidence) for s in suggest_from_text(
                tx.counterparty_name, tx.description, amount=tx.amount, booking_date=tx.booking_date,
                counterparty_iban=tx.counterparty_iban)]

    class NoModel:
        threshold = None

        @staticmethod
        def suggest(_tx: Any) -> list[tuple[str, float]]:
            return []

    # ── the cut (#1319) ──
    # The engine's own rule, imported rather than copied: which answers it FILES and which it keeps as
    # a proposal. An engine from before the cut (`BALANCE_GATE_BACKEND` at a commit before #1310) has
    # no such module and filed every answer, which is what the two stand-ins say.
    filing = getattr(__import__("app.services", fromlist=["automatic_filing"]), "automatic_filing", None)
    cut_held = getattr(filing, "held_reason", lambda *_a: None)
    cut_code = getattr(filing, "transaction_code", lambda _p: None)
    print("[gate] cut: " + ("automatic_filing.held_reason, the engine's own" if filing is not None
                            else "none — this engine predates automatic_filing and filed every answer"))
    # THE VETO ONLY FROM A FILE THAT IS NAMED. The engine reads the external model's answers only
    # while the reader has switched it on, and on a box where he never did there is no cache at all;
    # a "cut + veto" figure without one would be the cut alone under the veto's name.
    veto: dict[str, Any] | None = None
    if args.veto:
        # The nightly job rewrites this file; one caught half-written is NOT RUN, not a red stage.
        try:
            raw_veto = json.loads(Path(args.veto).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"NOT RUN — the veto file {Path(args.veto).name} could not be read ({type(exc).__name__})", flush=True)
            return NOT_RUN_EXIT
        answers = raw_veto.get("answers") if isinstance(raw_veto, dict) else None
        veto = {k: a for k, a in answers.items() if isinstance(a, dict)} if isinstance(answers, dict) else {}
        certain = sum(1 for a in veto.values() if isinstance(a, dict) and a.get("certainty") == "certain")
        print(f"[gate] veto: {Path(args.veto).name} — {len(veto)} answers, {certain} of them certain")
    else:
        print("[gate] veto: none — the figures of the cut are the cut alone; cut + veto NOT RUN (pass --veto <model_proposals.json>)")
    # a rule, the memory or the reader's own alias decided it: the salary pass never relabels it (#1354)
    cut_taught = getattr(filing, "reader_taught", lambda *_a: False)

    # ── the salary pass (#1647) ──
    # `recategorize_all` runs it after the main loop: an employer with at least three payments in, one
    # of them filed as Salary, has its payments of at least half its median filed as Salary too, inside
    # the cut. Its decision is the engine's own, imported rather than copied; an engine from before
    # #1647 keeps it inside the session, and the run says the pass is not mirrored.
    salary_candidates = getattr(categorization, "salary_candidates", None)
    salary_held = getattr(categorization, "salary_held", None)
    salary_employer = getattr(categorization, "salary_employer", None)
    salary_conf = float(getattr(categorization, "_CONF_SALARY", 0.9))
    history: dict[str, list[Any]] = defaultdict(list)  # employer -> its every incoming row, read with the truth rows
    salary_filed: Counter = Counter()  # condition -> the measured rows the pass filed
    print("[gate] salary pass: " + ("categorization.salary_candidates, the engine's own, over each employer's whole incoming history"
                                    if salary_candidates is not None else "NOT mirrored — this engine predates #1647"))

    # ── the walk: the engine's stages, no writes ──
    async def walk(session, txns, *, memory_index, model, truth):
        shared: dict[str, bool] = {}
        mcache: dict[Any, Any] = {}
        out = []
        # the model's calibrated threshold, never below the policy's — the engine's own rule
        effective = max(threshold, model.threshold) if model.threshold is not None else threshold
        for tx in txns:
            rec: dict[str, Any] = {"id": tx.id, "truth": truth.get(tx.id), "stages": {}}
            if tx.is_internal_transfer:
                rec.update(final=CAT_INTERNAL, final_stage="internal_transfer", final_conf=1.0)
                out.append(rec)
                continue
            chosen, trace = await _collect_deterministic_evidence(
                session=session, tx=tx, compiled_rules=compiled, deterministic_priority=prio,
                memory_index=memory_index, shared_iban_cache=shared, merchant_cache=mcache,
                income_ids=income_ids, known_ids=known_ids)
            for step in trace:
                if step.get("matched") and step.get("category_id"):
                    rec["stages"].setdefault(step["stage"], (step["category_id"], step.get("confidence")))
            ml = model.suggest(tx) if ml_enabled and not (is_channel(tx.counterparty_name) and party(tx.counterparty_name, tx.description) is None) else []
            if ml:
                rec["ml_top3"] = [(c, round(p, 4)) for c, p in ml]
                rec["ml_threshold"] = effective
            if chosen is not None:
                rec.update(final=chosen.category_id, final_stage=chosen.stage_name, final_conf=chosen.confidence)
            elif ml and ml[0][1] >= effective and not _sign_contradicts(ml[0][0], tx.amount, income_ids) \
                    and not _category_absent(ml[0][0], known_ids):
                rec.update(final=ml[0][0], final_stage="ml", final_conf=ml[0][1])
            else:
                pl = places_answer(tx) if not (is_channel(tx.counterparty_name) and party(tx.counterparty_name, tx.description) is None) else None
                if pl is not None and not _sign_contradicts(pl[0], tx.amount, income_ids) and not _category_absent(pl[0], known_ids):
                    rec.update(final=pl[0], final_stage="ml_places", final_conf=pl[1])
                    rec["stages"]["ml_places"] = (pl[0], round(pl[1], 4))
                else:
                    fb = _evaluate_default_fallback(tx)
                    rec.update(final=fb.category_id, final_stage="fallback", final_conf=0.0)
                    op = places_opinion(tx) if not (is_channel(tx.counterparty_name) and party(tx.counterparty_name, tx.description) is None) else None
                    if op is not None:
                        rec["places_opinion"] = (op[0], round(op[1], 4))
            # THE CUT, as `apply_categorization` applies it at the write (#1319): the answer above is
            # what the engine computes; what it FILES is what `held_reason` lets through.
            code = cut_code(tx.raw_payload)
            detail = chosen.detail if chosen is not None else None
            rec["held"] = held_by_cut(cut_held, rec["final_stage"], detail, code, rec["final"], None, ml_stage=STAGE_ML)
            if cut_taught(rec["final_stage"], detail):
                rec["taught"] = True
            if veto is not None:
                key = category_memory.question_key(tx.counterparty_iban, tx.counterparty_name, tx.description)
                rec["held_veto"] = held_by_cut(cut_held, rec["final_stage"], detail, code, rec["final"],
                                               veto.get(key) if key else None, ml_stage=STAGE_ML)
            out.append(rec)
        return out

    async def salary_pass(session, recs, measured, *, cond, manual, memory_index, model) -> None:
        """THE SALARY PASS, MIRRORED (#1647), over the employers of the rows just walked.

        The engine decides it on an employer's whole incoming history after the main loop, so every such
        row is read: the rows under measure as this condition answered them, the reader's own rows
        (``manual``) as he filed them, and every other row walked here under the same condition. What it
        files replaces the row's answer — behind the cut, and behind the cut + veto when there is one.
        """
        if salary_candidates is None:
            return
        by_id = {r["id"]: r for r in recs}
        keys = sorted({salary_employer(tx) for tx in measured if tx.amount > 0 and not tx.is_internal_transfer} - {""})
        rows = [tx for key in keys for tx in history.get(key, ())]
        walked = await walk(session, [tx for tx in rows if tx.id not in by_id and tx.id not in manual],
                            memory_index=memory_index, model=model, truth={})
        answered = {r["id"]: r for r in walked} | by_id
        answers: dict[str, Any] = {"held": lambda _v: None}
        if veto is not None:
            answers["held_veto"] = lambda v: veto.get(category_memory.question_key(v.counterparty_iban, v.counterparty_name, v.description) or "")
        filed = {key: salary_filings(rows, answered, manual, candidates=salary_candidates, held=salary_held, answer=answer, held_key=key)
                 for key, answer in answers.items()}
        salary_filed[cond] += apply_salary_pass(recs, filed["held"], filed.get("held_veto"), salary_conf)

    # THE SHIPPED PLACES MODEL (R9), behind whichever model the condition carries, above the
    # threshold `places_model.calibrate` would compute on this ledger: its dictionary-decided rows,
    # scored once here. Without the file, or below the threshold, it says nothing.
    places = getattr(__import__("app.services", fromlist=["places_model"]), "places_model", None)
    places_threshold: float | None = None

    def places_answer(tx: Any) -> tuple[str, float] | None:
        if places is None or places_threshold is None:
            return None
        hit = places.suggest(tx.counterparty_name, tx.description)
        if hit is None or hit.confidence < places_threshold:
            return None
        return hit.category_id, hit.confidence

    def places_opinion(tx: Any) -> tuple[str, float] | None:
        """What the model WOULD say, whatever the threshold — for the report on the rows the engine asks about."""
        if places is None or places_threshold is None:
            return None
        hit = places.suggest(tx.counterparty_name, tx.description)
        return (hit.category_id, hit.confidence) if hit else None

    def band_of(conf: float) -> str:
        for edge, name in BANDS:
            if conf >= edge:
                return name
        return BANDS[-1][1]

    def summarise(recs: list[dict[str, Any]]) -> dict[str, Any]:
        rows = [r for r in recs if r["truth"] is not None]
        n = len(rows)
        if not n:
            return {"n": 0}
        ok = sum(r["final"] == r["truth"] for r in rows)
        # "geen": the reader says no category applies, the engine should ask — and asking IS
        # the fallback to cat_uncategorized for money out, so exact match already covers it.
        auto = [r for r in rows if r["final_stage"] != "fallback"]
        auto_ok = sum(r["final"] == r["truth"] for r in auto)
        by_stage: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        by_band: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        by_cat: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        stage_alone: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for r in rows:
            hit = r["final"] == r["truth"]
            by_stage[r["final_stage"]][1] += 1
            by_stage[r["final_stage"]][0] += hit
            by_cat[r["truth"]][1] += 1
            by_cat[r["truth"]][0] += hit
            if r["final_stage"] != "fallback":
                b = band_of(float(r["final_conf"] or 0.0))
                by_band[b][1] += 1
                by_band[b][0] += hit
            for st, (cat, _conf) in r["stages"].items():
                stage_alone[st][1] += 1
                stage_alone[st][0] += cat == r["truth"]
        parent_ok = sum(1 for r in rows if r["final"] != r["truth"] and parent_of.get(r["final"], r["final"]) == parent_of.get(r["truth"], r["truth"]))
        confusions = Counter((r["truth"], r["final"]) for r in rows if r["final"] != r["truth"])

        def table(d: dict[str, list[int]]) -> dict[str, dict[str, Any]]:
            return {k: {"n": v[1], "ok": v[0], "precision": round(v[0] / v[1], 4)} for k, v in sorted(d.items(), key=lambda x: -x[1][1])}

        return {
            "n": n, "ok": ok,
            "accuracy": round(ok / n, 4),
            # informational: a leaf's parent given where the reader chose the leaf (the direct-debit
            # code says Vaste lasten, the reader says Telecom) — wrong by the reader's word, right
            # by the branch. Never floored; it says how much of the gap is depth rather than direction.
            "accuracy_parent": round((ok + parent_ok) / n, 4),
            "auto_n": len(auto), "auto_ok": auto_ok,
            "precision_auto": round(auto_ok / len(auto), 4) if auto else None,
            "silent_wrong": len(auto) - auto_ok,
            "silent_wrong_rate": round((len(auto) - auto_ok) / n, 4),
            "asks": n - len(auto), "ask_rate": round((n - len(auto)) / n, 4),
            "same_parent_when_wrong": parent_ok,
            # what is FILED, beside what was answered (#1319): the cut alone, and the cut + veto when
            # --veto named the model's answers
            **cut_figures(rows),
            **({f"{k}_veto": v for k, v in cut_figures(rows, "held_veto").items()} if veto is not None else {}),
            "by_final_stage": table(by_stage),
            "by_confidence_band": table(by_band),
            "stage_alone_when_it_answers": table(stage_alone),
            "recall_by_truth_category": table(by_cat),
            "top_confusions": [{"truth": t, "final": f, "n": c} for (t, f), c in confusions.most_common(15)],
        }

    def places_on_the_asked(recs: list[dict[str, Any]]) -> dict[str, Any]:
        """The places model's opinion on the rows the engine ASKED about: what it would file, and how
        right, per band — the figure that says whether a threshold exists worth having."""
        rows = [r for r in recs if r["truth"] is not None and r["final_stage"] == "fallback" and "places_opinion" in r
                and r["truth"] not in (CAT_INTERNAL, CAT_UNCATEGORIZED)]
        if not rows:
            return {"n": 0}
        bands: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for r in rows:
            c, p_ = r["places_opinion"]
            bands[band_of(p_)][1] += 1
            bands[band_of(p_)][0] += c == r["truth"]
        ok = sum(r["places_opinion"][0] == r["truth"] for r in rows)
        return {"n": len(rows), "top1": round(ok / len(rows), 4),
                "bands": {k: {"n": v[1], "ok": v[0], "precision": round(v[0] / v[1], 4)} for k, v in sorted(bands.items(), key=lambda x: -x[0].startswith(">"))}}

    def ml_alone(recs: list[dict[str, Any]]) -> dict[str, Any]:
        rows = [r for r in recs if r["truth"] is not None and "ml_top3" in r and r["truth"] not in (CAT_INTERNAL, CAT_UNCATEGORIZED)]
        asked = [r for r in recs if r["truth"] is not None and r["truth"] not in (CAT_INTERNAL, CAT_UNCATEGORIZED)]
        if not rows:
            return {"n": 0, "of": len(asked)}
        bands: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for r in rows:
            c, p = r["ml_top3"][0]
            bands[band_of(p)][1] += 1
            bands[band_of(p)][0] += c == r["truth"]
        # above the EFFECTIVE threshold — the model's calibrated one where it has one, the policy's
        # otherwise — because that is the line above which the engine files without asking
        above = [r for r in rows if r["ml_top3"][0][1] >= r.get("ml_threshold", threshold)]
        thresholds = sorted({round(float(r.get("ml_threshold", threshold)), 4) for r in rows})
        top1 = sum(r["ml_top3"][0][0] == r["truth"] for r in rows)
        b95 = bands.get(BANDS[0][1], [0, 0])
        return {
            "n": len(rows), "of": len(asked),
            "top1": round(top1 / len(rows), 4),
            "thresholds": thresholds,
            "never_files": all(t >= 2.0 for t in thresholds),
            "coverage_above_threshold": round(len(above) / len(asked), 4),
            "precision_above_threshold": round(sum(r["ml_top3"][0][0] == r["truth"] for r in above) / len(above), 4) if above else None,
            "n_above_threshold": len(above),
            "precision_band_95": round(b95[0] / b95[1], 4) if b95[1] else None,
            "n_band_95": b95[1],
            "calibration": {k: {"n": v[1], "ok": v[0], "precision": round(v[0] / v[1], 4)} for k, v in sorted(bands.items(), key=lambda x: -x[0].startswith(">"))},
        }

    # A LEDGER COPY OLDER THAN THE TREE. The production sample's rows live in a copy whose schema
    # predates the models (no `duplicate_of_id`, no `counterparty_label`): the ORM cannot select
    # from it, so its rows are read by name and built as detached `Transaction` objects — the
    # engine's stages read attributes, not the session — and its category tree, which is also old,
    # is replaced by the shipped one. Everything the stages DO ask the session for (user aliases,
    # the shared-IBAN count) still works on the old tables.
    raw_con = sqlite3.connect(f"file:{ledger}?mode=ro&immutable=1", uri=True)
    tx_cols = {r[1] for r in raw_con.execute("PRAGMA table_info(transactions)")}
    old_schema = "duplicate_of_id" not in tx_cols or "counterparty_label" not in tx_cols
    dup_clause = "AND duplicate_of_id IS NULL" if "duplicate_of_id" in tx_cols else ""

    def raw_rows(where: str, params: tuple = ()) -> list[Any]:
        cols = ["id", "account_id", "booking_date", "amount", "currency", "counterparty_name", "counterparty_iban",
                "description", "raw_payload", "is_internal_transfer", "is_manual_override", "is_locked_by_user",
                "category_id", "categorization_source"]
        out = []
        for row in raw_con.execute(f"SELECT {', '.join(cols)} FROM transactions WHERE {where}", params):  # noqa: S608 — column names and WHERE clauses are this script's own constants; values travel as parameters
            rec = dict(zip(cols, row, strict=True))
            if isinstance(rec["raw_payload"], str):
                with contextlib.suppress(ValueError):
                    rec["raw_payload"] = json.loads(rec["raw_payload"])
            if isinstance(rec["booking_date"], str):
                with contextlib.suppress(ValueError):
                    rec["booking_date"] = date.fromisoformat(rec["booking_date"][:10])
            for flag in ("is_internal_transfer", "is_manual_override", "is_locked_by_user"):
                rec[flag] = bool(rec[flag])
            out.append(Transaction(**rec))
        return out

    results: dict[str, Any] = {"label": args.label, "ledger": ledger.name, "ml_train": args.ml_train, "aliases_from": args.aliases_from,
                               "old_schema": old_schema, "truth_sha": truth_sha, "measured_at": datetime.now().isoformat(timespec="seconds")}
    async with Session() as s:
        try:
            pol = (await s.execute(text(
                "SELECT stage_order_json, thresholds_json FROM categorization_policy_versions "
                "WHERE is_active = 1 ORDER BY activated_at DESC LIMIT 1"))).first()
        except Exception:  # noqa: BLE001 — a copy without the policy table answers with the defaults
            pol = None
        stage_order = normalize_stage_order(json.loads(pol[0]) if pol and isinstance(pol[0], str) else (pol[0] if pol else None))
        threshold = normalize_thresholds(json.loads(pol[1]) if pol and isinstance(pol[1], str) else (pol[1] if pol else None))["ml_confidence_threshold"]
        prio = _deterministic_priority(stage_order)
        ml_enabled = STAGE_ML in stage_order
        if old_schema or args.categories == "shipped":
            from app.data.shipped_categories import SHIPPED_CATEGORIES

            known_ids = frozenset(row[0] for row in SHIPPED_CATEGORIES)
            parent_of = {row[0]: (row[2] or row[0]) for row in SHIPPED_CATEGORIES}
            income_ids = frozenset(cid for cid, parent in parent_of.items() if cid == "cat_income" or parent == "cat_income")
            print("[gate] categories: the shipped tree" + (" (the ledger's schema is older than the models)" if old_schema else ""))
        else:
            income_ids = await load_income_category_ids(s)
            known_ids = await load_category_ids(s)
            parent_of = {cid: (pid or cid) for cid, pid in (await s.execute(select(Category.id, Category.parent_id))).all()}
        compiled = []
        if not old_schema:
            for r in (await s.execute(select(Rule).where(Rule.is_active.is_(True)).order_by(Rule.priority.desc(), Rule.id.asc()))).scalars().all():
                with contextlib.suppress(re.error):
                    compiled.append((r, re.compile(r.pattern, re.IGNORECASE)))
        live_memory = await preload_memory_index(s)
        opts = (lazyload(Transaction.account), lazyload(Transaction.category), noload(Transaction.attachments))
        ids = sorted(union)
        txns: list[Any] = []
        for i in range(0, len(ids), 900):
            chunk = ids[i:i + 900]
            if old_schema:
                txns += raw_rows(f"id IN ({','.join('?' * len(chunk))})", tuple(chunk))
            else:
                txns += (await s.execute(select(Transaction).where(Transaction.id.in_(chunk)).options(*opts))).scalars().all()
        by_id = {tx.id: tx for tx in txns}
        missing = [i for i in ids if i not in by_id]
        results["setup"] = {
            "stage_order": stage_order, "threshold": threshold, "rules": len(compiled), "memory_keys": len(live_memory),
            "truth_rows": {k: len(v) for k, v in truth_sets.items()}, "truth_unknown_dropped": unknown_total,
            "truth_rows_not_in_ledger": len(missing),
        }
        print(f"[gate] ledger {ledger.name} — stages {stage_order}, threshold {threshold}, rules {len(compiled)}, memory keys {len(live_memory)}")
        print("[gate] truth: " + ", ".join(f"{k} {len(v)}" for k, v in truth_sets.items()) + f"; onbekend dropped {unknown_total}; not in ledger {len(missing)}")
        rows_all = [by_id[i] for i in ids if i in by_id]

        async def incoming_rows() -> list[Any]:
            """Every row the salary pass reads: money in, no internal transfer, no hidden duplicate."""
            if old_schema:
                return raw_rows(f"amount > 0 AND is_internal_transfer = 0 {dup_clause}")
            return list((await s.execute(select(Transaction).where(
                Transaction.amount > 0, Transaction.is_internal_transfer.is_(False), Transaction.duplicate_of_id.is_(None),
            ).options(*opts))).scalars().all())

        # AN EMPLOYER'S WHOLE HISTORY, NOT ITS ROWS UNDER MEASURE (#1647): the salary pass counts the
        # payments, looks for the one filed as Salary and takes the median over all of them. Every
        # incoming row of each employer a measured row belongs to is read once, here.
        if salary_candidates is not None:
            wanted = {salary_employer(tx) for tx in rows_all if tx.amount > 0 and not tx.is_internal_transfer} - {""}
            for tx in await incoming_rows():
                if (key := salary_employer(tx)) in wanted:
                    history[key].append(tx)
            results["setup"]["salary_history_rows"] = sum(len(v) for v in history.values())

        def group_key(tx: Any) -> str:
            keys = derive_keys(tx.counterparty_iban, tx.counterparty_name)
            names = [v for k, v in keys if k == "name"]
            return names[0] if names else (keys[0][1] if keys else f"row:{tx.id}")

        # THE TRAINING POOL: the old corrections, never the sample (owner, 22 September 2026).
        old_truth = truth_sets.get("old", {})
        pool: list[tuple[Any, str]] = [(tx, old_truth[tx.id]) for tx in rows_all if tx.id in old_truth]

        # `--ml-train engine`: the model learns from every categorised row of the ledger with the
        # category the ENGINE gave it — what `retrain_model` did before 21 September 2026 (R1 of the
        # report). Kept as a variant so that decision stays measurable against the same truth.
        engine_rows: list[tuple[Any, str]] = []
        if args.ml_train == "engine":
            last_id = None
            if old_schema:
                engine_rows = [(tx, str(tx.category_id)) for tx in raw_rows(
                    f"category_id IS NOT NULL {dup_clause} AND category_id NOT IN (?, ?)", (CAT_INTERNAL, CAT_UNCATEGORIZED))]
            while not old_schema:
                stmt = (select(Transaction).where(Transaction.category_id.is_not(None), Transaction.duplicate_of_id.is_(None),
                                                  Transaction.category_id.notin_([CAT_INTERNAL, CAT_UNCATEGORIZED]))
                        .options(*opts).order_by(Transaction.id).limit(2000))
                if last_id is not None:
                    stmt = stmt.where(Transaction.id > last_id)
                batch = (await s.execute(stmt)).scalars().all()
                if not batch:
                    break
                engine_rows += [(tx, str(tx.category_id)) for tx in batch]
                last_id = batch[-1].id
            print(f"[gate] ml-train engine: {len(engine_rows)} engine-labelled rows")

        def training_rows(exclude_ids: set[str], exclude_keys: set[str]) -> list[tuple[Any, str]]:
            """The fold's training set: the corrections outside the fold, or (variant) every
            engine-labelled row outside it — the fold's own rows and counterparties never leak in,
            and a sample row is never in it at all."""
            source = engine_rows if args.ml_train == "engine" else pool
            return [(tx, c) for tx, c in source if tx.id not in exclude_ids and group_key(tx) not in exclude_keys]

        conditions: dict[str, list[dict[str, Any]]] = {}

        if places is not None and places.available() and not args.no_places_model:
            cal_rows = raw_rows(f"categorization_source = 'dictionary' AND is_manual_override = 0 AND is_internal_transfer = 0 "
                                f"AND category_id IS NOT NULL {dup_clause} LIMIT 20000") if old_schema else (await s.execute(
                select(Transaction).where(Transaction.categorization_source == "dictionary", Transaction.is_manual_override.is_(False),
                                          Transaction.is_internal_transfer.is_(False), Transaction.duplicate_of_id.is_(None),
                                          Transaction.category_id.is_not(None)).options(*opts).limit(20_000))).scalars().all()
            scored = places.calibration_rows_from([(tx.counterparty_name, tx.description, str(tx.category_id)) for tx in cal_rows])
            places_threshold = places.choose_threshold(scored)
            above = [ok for conf, ok in scored if conf >= places_threshold]
            results["places_model"] = {"calibration_rows": len(scored), "threshold": places_threshold,
                                       "precision_above": round(sum(above) / len(above), 4) if above else None, "n_above": len(above),
                                       "top1_on_calibration_rows": round(sum(ok for _c, ok in scored) / len(scored), 4) if scored else None}
            print(f"[gate] places model: calibrated on {len(scored)} dictionary-decided rows — files above "
                  f"{'never' if places_threshold >= 2.0 else f'{places_threshold:.2f}'} ({len(above)} rows above, top-1 on those rows "
                  f"{results['places_model']['top1_on_calibration_rows']})")

        # live
        state.update(hide_user=False, sim_aliases=None)
        conditions["live"] = await walk(s, rows_all, memory_index=live_memory, model=LiveModel, truth=union)
        # the reader's own rows are the ledger's: filed by hand, or locked
        await salary_pass(s, conditions["live"], rows_all, cond="live", memory_index=live_memory, model=LiveModel,
                          manual={tx.id: tx.category_id for employer_rows in history.values() for tx in employer_rows
                                  if tx.is_manual_override or tx.is_locked_by_user})
        print(f"[gate] live done {time.time() - t0:.0f}s rss {rss_mb()} MB")

        # fresh: a new install — nothing learned, no model
        state.update(hide_user=True, sim_aliases=None)
        conditions["fresh"] = await walk(s, rows_all, memory_index={}, model=NoModel, truth=union)
        await salary_pass(s, conditions["fresh"], rows_all, cond="fresh", manual={}, memory_index={}, model=NoModel)
        print(f"[gate] fresh done {time.time() - t0:.0f}s")

        # cold: a reader with corrections, a counterparty they never corrected — group folds
        recs_cold: list[dict[str, Any]] = []
        fit_times: list[float] = []
        for f in range(FOLDS):
            test = [tx for tx in rows_all if fold_of(group_key(tx)) == f]
            if not test:
                continue
            test_ids = {tx.id for tx in test}
            test_keys = {group_key(tx) for tx in test}
            model, dt = fit_model(training_rows(test_ids, test_keys))
            fit_times.append(dt)
            fold_recs = await walk(s, test, memory_index={}, model=(model or NoModel), truth=union)
            # the reader's own rows: his corrections of the OTHER counterparties
            await salary_pass(s, fold_recs, test, cond="cold", memory_index={}, model=(model or NoModel),
                              manual={tx.id: c for tx, c in pool if tx.id not in test_ids and group_key(tx) not in test_keys})
            recs_cold += fold_recs
        conditions["cold"] = recs_cold
        print(f"[gate] cold done {time.time() - t0:.0f}s (fits {', '.join(f'{d:.1f}' for d in fit_times)} s)")

        # corrections: memory, user aliases and model rebuilt from the corrections outside the fold
        recs_corr: list[dict[str, Any]] = []
        shared_cache: dict[str, bool] = {}

        async def simulate_user(train: list[tuple[Any, str]]) -> tuple[dict[tuple[str, str], str], dict[str, str]]:
            """The memory and the user aliases as `remember_override` would have left them after
            these corrections: per key the most frequent choice, ties to the most recent booking;
            a shared IBAN is skipped exactly as the engine skips it."""
            votes: dict[tuple[str, str], Counter] = defaultdict(Counter)
            latest: dict[tuple[str, str, str], date] = {}
            aliases: dict[str, str] = {}
            for tx, cat in train:
                if cat in (CAT_INTERNAL, CAT_UNCATEGORIZED):
                    continue
                for kind, value in derive_keys(tx.counterparty_iban, tx.counterparty_name):
                    if kind == "iban" and await _is_shared_iban(s, tx.counterparty_iban, shared_cache):
                        continue
                    votes[(kind, value)][cat] += 1
                    d = tx.booking_date if isinstance(tx.booking_date, date) else date.min
                    latest[(kind, value, cat)] = max(latest.get((kind, value, cat), date.min), d)
                for norm in merchant_lookup.merchant_name_variants(tx.counterparty_name):
                    if len(norm) >= merchant_lookup._MIN_ALIAS_LEN:
                        aliases[norm] = cat
            return ({k: max(c, key=lambda cat: (c[cat], latest.get((k[0], k[1], cat), date.min))) for k, c in votes.items()},
                    aliases)

        for f in range(FOLDS):
            test = [tx for tx in rows_all if fold_of("row:" + tx.id) == f]
            if not test:
                continue
            test_ids = {tx.id for tx in test}
            train = [(tx, c) for tx, c in pool if tx.id not in test_ids]
            model, _dt = fit_model(training_rows(test_ids, set()))
            sim_memory, aliases = await simulate_user(train)
            state.update(hide_user=True, sim_aliases=aliases)
            fold_recs = await walk(s, test, memory_index=sim_memory, model=(model or NoModel), truth=union)
            # the reader's own rows: his corrections outside the fold
            await salary_pass(s, fold_recs, test, cond="corrections", manual={tx.id: c for tx, c in train},
                              memory_index=sim_memory, model=(model or NoModel))
            recs_corr += fold_recs
        conditions["corrections"] = recs_corr
        print(f"[gate] corrections done {time.time() - t0:.0f}s")

        # THE CURVE: what the reader's FIRST corrections buy (owner's question, 22 September 2026).
        # N corrections drawn at random from the pool, the sample walked with the memory, aliases and
        # model those N leave behind; several draws pooled, because which counterparty you correct
        # first matters more than how many. Rows of the measuring stick itself are never drawn.
        if args.corrections_curve:
            sample_truth = truth_sets.get("sample", {})
            drawable = [(tx, c) for tx, c in pool if tx.id not in sample_truth]
            sample_rows = [tx for tx in rows_all if tx.id in sample_truth]
            print(f"[gate] corrections curve on {len(sample_rows)} sample rows, drawing from {len(drawable)} corrections")
            for n in [int(x) for x in args.corrections_curve.split(",") if x.strip()]:
                recs_n: list[dict[str, Any]] = []
                for draw in range(args.curve_draws):
                    rnd = random.Random(f"{n}:{draw}")  # noqa: S311 — a reproducible draw for a measurement, not a secret
                    take = rnd.sample(drawable, min(n, len(drawable)))
                    model, _dt = fit_model(take)
                    sim_memory, aliases = await simulate_user(take)
                    state.update(hide_user=True, sim_aliases=aliases)
                    draw_recs = await walk(s, sample_rows, memory_index=sim_memory, model=(model or NoModel), truth=union)
                    # the reader's own rows: the corrections drawn
                    await salary_pass(s, draw_recs, sample_rows, cond=f"after {n} corrections", manual={tx.id: c for tx, c in take},
                                      memory_index=sim_memory, model=(model or NoModel))
                    recs_n += draw_recs
                conditions[f"after {n} corrections"] = recs_n
                print(f"[gate] curve {n} done {time.time() - t0:.0f}s ({args.curve_draws} draws pooled)")

        # where the old corrections and the fresh sample touch the same counterparty: do they agree?
        sample_truth = truth_sets.get("sample", {})
        by_key_old: dict[str, Counter] = defaultdict(Counter)
        for tx, c in pool:
            by_key_old[group_key(tx)][c] += 1
        shared_rows = 0
        agree = 0
        pairs: Counter = Counter()
        same_id = {"n": 0, "agree": 0}
        for tx in rows_all:
            if tx.id not in sample_truth:
                continue
            if tx.id in old_truth:
                same_id["n"] += 1
                same_id["agree"] += old_truth[tx.id] == sample_truth[tx.id]
            votes_old = by_key_old.get(group_key(tx))
            if not votes_old:
                continue
            shared_rows += 1
            old_cat = votes_old.most_common(1)[0][0]
            if old_cat == sample_truth[tx.id]:
                agree += 1
            else:
                pairs[(old_cat, sample_truth[tx.id])] += 1
        results["agreement_old_vs_sample"] = {
            "sample_rows_whose_counterparty_the_old_corrections_know": shared_rows,
            "agree": agree, "disagree": shared_rows - agree,
            "agreement_rate": round(agree / shared_rows, 4) if shared_rows else None,
            "same_row_in_both": same_id,
            "disagreements_old_to_sample": [{"old": o, "sample": n, "n": c} for (o, n), c in pairs.most_common(15)],
        }

        # one fit on the whole training pool: the cost figure
        state.update(hide_user=False, sim_aliases=None)
        r0 = rss_mb()
        _m, dt_full = fit_model(engine_rows if args.ml_train == "engine" else pool)
        results["fit"] = {"rows": len(engine_rows if args.ml_train == "engine" else pool), "seconds": round(dt_full, 1),
                          "rss_before_mb": r0, "rss_after_mb": rss_mb()}

        # the whole ledger, live: how often does the engine ask
        if not args.skip_ledger:
            asked = 0
            waiting = 0  # every row the cut does not file: a question AFTER the cut
            n_ledger = 0
            last_id = None
            stages: Counter = Counter()
            incoming_recs: dict[str, dict[str, Any]] = {}  # the loop's answer on each row the salary pass reads
            while True:
                if old_schema:
                    batch = raw_rows(f"is_manual_override = 0 AND is_locked_by_user = 0 {dup_clause} AND id > ? ORDER BY id LIMIT 1000",
                                     (last_id or "",))
                else:
                    stmt = (select(Transaction).where(Transaction.is_manual_override.is_(False), Transaction.is_locked_by_user.is_(False),
                                                      Transaction.duplicate_of_id.is_(None)).options(*opts).order_by(Transaction.id).limit(1000))
                    if last_id is not None:
                        stmt = stmt.where(Transaction.id > last_id)
                    batch = (await s.execute(stmt)).scalars().all()
                if not batch:
                    break
                recs = await walk(s, batch, memory_index=live_memory, model=LiveModel, truth={})
                if salary_candidates is not None:
                    incoming_recs.update((tx.id, r) for tx, r in zip(batch, recs, strict=True)
                                         if tx.amount > 0 and not tx.is_internal_transfer)
                asked += sum(r["final_stage"] == "fallback" for r in recs)
                waiting += sum(not is_filed(r) for r in recs)
                stages.update(r["final_stage"] for r in recs)
                n_ledger += len(recs)
                last_id = batch[-1].id
                s.expire_all()
            # THE SALARY PASS OVER THE WHOLE LEDGER (#1647): a row it files is a question neither before
            # the cut nor after it. The reader's own rows are the ledger's: filed by hand, or locked.
            ledger_salary = 0
            if salary_candidates is not None:
                every_incoming = await incoming_rows()
                own = {tx.id: tx.category_id for tx in every_incoming if tx.is_manual_override or tx.is_locked_by_user}
                for tx_id in salary_filings(every_incoming, incoming_recs, own, candidates=salary_candidates,
                                            held=salary_held, answer=lambda _v: None):
                    r = incoming_recs[tx_id]
                    asked -= int(r["final_stage"] == "fallback")
                    waiting -= int(not is_filed(r))
                    stages[r["final_stage"]] -= 1
                    stages[SALARY_STAGE] += 1
                    ledger_salary += 1
            results["ledger_walk"] = {"n": n_ledger, "asks": asked, "ask_rate": round(asked / n_ledger, 4) if n_ledger else None,
                                 "asks_after_cut": waiting,
                                 "ask_rate_after_cut": round(waiting / n_ledger, 4) if n_ledger else None,
                                 "by_final_stage": dict((+stages).most_common()), "salary_pass_filed": ledger_salary}
            print(f"[gate] ledger walk done {time.time() - t0:.0f}s — {n_ledger} rows, ask rate {results['ledger_walk']['ask_rate']}")

    merchant_lookup._lookup_by_phrases = _orig_lookup
    merchant_lookup._is_shared_acquirer_iban = _orig_shared_acquirer
    raw_con.close()
    await engine.dispose()

    # ── figures per truth set × condition ──
    figures: dict[str, Any] = {}
    for set_name, truth in truth_sets.items():
        figures[set_name] = {}
        for cond, recs in conditions.items():
            sub = [dict(r, truth=truth.get(r["id"])) for r in recs if r["id"] in truth]
            figures[set_name][cond] = summarise(sub)
            figures[set_name][cond]["ml_alone"] = ml_alone(sub)
            figures[set_name][cond]["places_on_the_asked"] = places_on_the_asked(sub)
    results["figures"] = figures
    # Where the cut and the veto came from, and which corrections, in the saved file too (#1319).
    results["cut"] = filing is not None
    results["salary_pass"] = {"mirrored": salary_candidates is not None, "filed_measured_rows": dict(salary_filed)}
    results["veto"] = Path(args.veto).name if args.veto else None
    results["corrections_sha"] = corrections_sha
    results["elapsed_s"] = round(time.time() - t0)
    results["peak_rss_mb"] = rss_mb()

    # ── flat figures for the floors ──
    flat = flat_figures(figures)
    if results.get("ledger_walk", {}).get("ask_rate") is not None:
        flat["ledger.live.ask_rate"] = results["ledger_walk"]["ask_rate"]
    if results.get("ledger_walk", {}).get("ask_rate_after_cut") is not None:
        flat["ledger.live.ask_rate_after_cut"] = results["ledger_walk"]["ask_rate_after_cut"]
    flat["fit.fit_seconds"] = results["fit"]["seconds"]
    flat["fit.fit_rss_mb"] = float(results["fit"]["rss_after_mb"] - results["fit"]["rss_before_mb"])
    results["flat"] = flat

    # ── report ──
    print()
    print("every answer the engine computes, BEFORE the cut — auto is every answer but the fallback:")
    print(f"{'truth set / condition':28} {'n':>5} {'accuracy':>9} {'(parent)':>9} {'auto':>6} {'prec@auto':>10} {'silent':>7} {'asks':>6}  ml: top1 / cov / prec>=thr / prec>=.95  thr")
    for set_name, conds in figures.items():
        for cond, fig in conds.items():
            if not fig.get("n"):
                continue
            ml = fig["ml_alone"]
            thr_txt = "never" if ml.get("never_files") else "/".join(f"{t:.2f}" for t in ml.get("thresholds", [])[:5])
            ml_txt = (f"{ml['top1']:.3f} / {ml['coverage_above_threshold']:.3f} / "
                      f"{(ml['precision_above_threshold'] if ml['precision_above_threshold'] is not None else float('nan')):.3f} (n {ml['n_above_threshold']}) / "
                      f"{(ml['precision_band_95'] if ml['precision_band_95'] is not None else float('nan')):.3f} (n {ml['n_band_95']})"
                      f"  thr {thr_txt}") if ml.get("n") else "—"
            print(f"{set_name + ' / ' + cond:28} {fig['n']:>5} {fig['accuracy']:>9.4f} {fig['accuracy_parent']:>9.4f} {fig['auto_n']:>6} "
                  f"{(fig['precision_auto'] if fig['precision_auto'] is not None else float('nan')):>10.4f} {fig['silent_wrong']:>7} {fig['asks']:>6}  {ml_txt}")
    print()
    print("what the cut FILES (#1319) — " + (f"the cut alone, and + veto from {Path(args.veto).name}" if veto is not None
                                           else "the cut alone; cut + veto NOT RUN (no --veto)") + ":")
    print(f"{'truth set / condition':28} {'n':>5} {'filed':>6} {'coverage':>9} {'precision':>10} {'Wilson lo':>10} {'asks':>6}")
    for set_name, conds in figures.items():
        for cond, fig in conds.items():
            for suffix, label in (("", ""), ("_veto", " + veto")):
                if not fig.get("n") or "filed_n" + suffix not in fig:
                    continue
                prec, low = fig["precision_filed" + suffix], fig["precision_filed_wilson" + suffix]
                print(f"{set_name + ' / ' + cond + label:28} {fig['n']:>5} {fig['filed_n' + suffix]:>6} "
                      f"{fig['coverage_filed' + suffix]:>9.4f} {(prec if prec is not None else float('nan')):>10.4f} "
                      f"{(low if low is not None else float('nan')):>10.4f} {fig['asks_after_cut' + suffix]:>6}")
    print("salary pass (#1647): " + (("measured rows it files as Salary — " + (", ".join(f"{c} {k}" for c, k in salary_filed.items()) or "none"))
                                     if salary_candidates is not None else "NOT mirrored — this engine predates #1647"))
    for set_name in ("sample",):
        po = figures.get(set_name, {}).get("fresh", {}).get("places_on_the_asked") or {}
        if po.get("n"):
            print(f"places model on the {po['n']} sample rows the engine asks about (fresh): top-1 {po['top1']:.3f}; per band: "
                  + ", ".join(f"{k} n={v['n']} prec={v['precision']:.2f}" for k, v in po["bands"].items()))
    agr = results.get("agreement_old_vs_sample")
    if agr and agr["sample_rows_whose_counterparty_the_old_corrections_know"]:
        print(f"old corrections vs the sample, same counterparty: {agr['agree']} agree / {agr['disagree']} disagree of "
              f"{agr['sample_rows_whose_counterparty_the_old_corrections_know']} sample rows ({agr['agreement_rate']:.1%}); "
              f"same row in both sets: {agr['same_row_in_both']['agree']} of {agr['same_row_in_both']['n']} agree")
        for d in agr["disagreements_old_to_sample"][:8]:
            print(f"    old {d['old']:24} -> sample {d['sample']:24} {d['n']}")
    if results.get("ledger_walk"):
        lw = results["ledger_walk"]
        print(f"{'ledger / live (ask rate)':28} {lw['n']:>5} {'':>9} {'':>9} {'':>6} {'':>10} {'':>7} {lw['asks']:>6}  {lw['ask_rate']:.4f}"
              f"  (after the cut: {lw['asks_after_cut']} rows, {lw['ask_rate_after_cut']:.4f})")
    print(f"fit on {results['fit']['rows']} rows: {results['fit']['seconds']} s, +{flat['fit.fit_rss_mb']:.0f} MB RSS; total {results['elapsed_s']} s, peak {results['peak_rss_mb']} MB")
    if args.detail:
        for set_name in args.detail:
            for cond, fig in figures.get(set_name, {}).items():
                if not fig.get("n"):
                    continue
                print(f"\n── {set_name} / {cond} ──")
                for title, key in (("final stage", "by_final_stage"), ("confidence band (auto only)", "by_confidence_band"),
                                   ("stage alone, when it answers", "stage_alone_when_it_answers")):
                    print(f"  {title}:")
                    for k, v in fig[key].items():
                        print(f"    {k:22} n {v['n']:>5}  ok {v['ok']:>5}  precision {v['precision']:.3f}")
                print("  ml calibration:")
                for k, v in (fig["ml_alone"].get("calibration") or {}).items():
                    print(f"    {k:22} n {v['n']:>5}  ok {v['ok']:>5}  precision {v['precision']:.3f}")
                print("  top confusions (truth -> final):")
                for c in fig["top_confusions"][:10]:
                    print(f"    {c['truth']:24} -> {c['final']:24} {c['n']}")

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"results": results, "rows": conditions}, default=str, indent=0), encoding="utf-8")
        print(f"[gate] written {out}")

    # ── floors ──
    floors_path = Path(args.floors)
    floors_doc: dict[str, Any] = json.loads(floors_path.read_text(encoding="utf-8")) if floors_path.is_file() else {}
    floors: dict[str, float] = floors_doc.get("floors", {})
    comparable = floors_are_comparable(floors_doc, truth_sha, corrections_sha)
    if floors and not comparable:
        print(f"\n[gate] THE TRUTH MOVED: the floors were set against truth {floors_doc.get('truth_sha')} / corrections "
              f"{floors_doc.get('corrections_sha') or '-'}, this run reads {truth_sha} / {corrections_sha or '-'} "
              f"— the figures below are NOT compared to them (a difference would be the new rows, not the code). "
              f"Re-baseline with --rebaseline once the labelling is done.")
    worse = below_floors(flat, floors)
    unmeasured = sorted(k for k in floors if k not in flat)
    if unmeasured:
        print(f"\n[gate] floored but not measured this run (no rows, or the model's precision over fewer than "
              f"{ML_FLOOR_MIN_ROWS}): " + ", ".join(unmeasured))
    if worse:
        print("\n[gate] BELOW THE FLOOR:" if comparable else "\n[gate] below the floors of the OTHER truth (not compared):")
        for w in worse:
            print(f"  {w}")
    has_floors = bool(floors)  # as this run found them, before a --ratchet adds to them
    if args.rebaseline is not None:
        refusal = rebaseline_refusal(args.rebaseline, comparable)
        if refusal:
            print(f"\n[gate] {refusal}")
            return 1
        floors, note = rebaselined_floors(flat, floors)
        previous_note = floors_doc.get("reset_note")
        floors_doc = dict(floors_doc)
        floors_doc["reset_note"] = (f"{results['measured_at']}: re-baselined on truth {truth_sha} (the floors stood against "
                                    f"{floors_doc.get('truth_sha')}); what fell: {note}. Owner: {args.rebaseline.strip()}"
                                    + (f"\n{previous_note}" if previous_note else ""))
        floors_path.write_text(json.dumps(floors_document(
            floors_doc, ledger=ledger.name, truth_rows=results["setup"]["truth_rows"], truth_sha=truth_sha,
            measured_at=results["measured_at"], floors=floors, **pins,
        ), indent=2) + "\n", encoding="utf-8")
        print(f"[gate] floors: re-baselined on the new truth, written to {floors_path} — {note}")
        return 0
    if args.ratchet and floors and not comparable:
        # A moved truth is adopted by --rebaseline with the owner's sentence, never by a ratchet.
        print("\n[gate] --ratchet refused: the floors were made from another truth; use --rebaseline")
        return 1
    if args.ratchet:
        floors, moved = ratchet_floors(flat, floors)
        floors_path.write_text(json.dumps(floors_document(
            floors_doc, ledger=ledger.name, truth_rows=results["setup"]["truth_rows"], truth_sha=truth_sha,
            measured_at=results["measured_at"], floors=floors, **pins,
        ), indent=2) + "\n", encoding="utf-8")
        print(f"[gate] floors: {moved} moved, written to {floors_path}")
    # Read after the ratchet, which writes the floors a measured figure lacked (#1591).
    unfloored = unfloored_figures(flat, floors)
    if unfloored:
        print("\n[gate] measured but not floored, so compared with nothing (--ratchet floors them): " + ", ".join(unfloored))
    status, why = gate_verdict(worse=bool(worse), comparable=comparable, has_floors=has_floors, unmeasured=unmeasured,
                               unfloored=unfloored,
                               measured_rows=sum(fig.get("n", 0) for conds in figures.values() for fig in conds.values()))
    if why:
        # the last line that starts "NOT RUN" is the reason the preflight's ledger shows
        print(f"\n{why}", flush=True)
    return status


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ledger", help="the SQLite ledger to measure (opened read-only, immutable); required but with --labels")
    ap.add_argument("--labels", action="append", metavar="LABELS_CSV",
                    help="a tester's labels file (/tester/labels.csv, #1914; repeatable): measure every cut the engine "
                         "knows on its rows instead of walking a ledger — coverage, precision and the Wilson lower bound")
    ap.add_argument("--truth", action="append", help="a keuzes.json the reader labelled (repeatable)")
    ap.add_argument("--corrections", action="append", help="a ledger or backup whose is_manual_override rows are truth AND the training pool (repeatable)")
    ap.add_argument("--corrections-curve", help="also measure the sample after N random corrections, comma-separated (e.g. 20,50,100)")
    ap.add_argument("--curve-draws", type=int, default=3, help="how many random draws per point of the curve, pooled (default 3)")
    ap.add_argument("--floors", default=str(FLOORS_DEFAULT))
    ap.add_argument("--ratchet", action="store_true", help="move the floors in the good direction to what this run measured")
    ap.add_argument("--rebaseline", metavar="REASON",
                    help="set the floors to what this run measured, up or DOWN, against a truth the floors were not made "
                         "from (the reader labelled more rows). Takes the owner's reason in one sentence and writes it into "
                         "the file: a floor falls only with his word")
    ap.add_argument("--skip-ledger", action="store_true", help="skip the whole-ledger ask-rate walk (faster iterations)")
    ap.add_argument("--out", help="write the full results (ids and category ids only) as JSON here")
    ap.add_argument("--label", default="", help="a name for this run, kept in the JSON")
    ap.add_argument("--no-places-model", action="store_true", help="measure without the shipped places model (the what-if for R9)")
    ap.add_argument("--categories", choices=("ledger", "shipped"), default="ledger",
                    help="the category tree the engine may answer with: the ledger's own, or the shipped tree (forced for a ledger copy older than the models)")
    ap.add_argument("--countries", help="load only these fixture countries (comma-separated, e.g. NL) — the install before "
                    "22 September 2026 loaded NL plus the own accounts' countries; default: all the fixture carries")
    ap.add_argument("--aliases-from", help="'ledger' to read the ledger's own seeded aliases as they stand, or another SQLite database whose seeded aliases stand in; default: the shipped lists as the current code seeds them")
    ap.add_argument("--ml-train", choices=("truth", "engine"), default="truth",
                    help="what the fold models learn from: the truth rows (the engine's rule since R1) or every engine-labelled row (the variant before it)")
    ap.add_argument("--detail", action="append", help="print the per-stage/band/confusion tables for this truth set (sample|old)")
    ap.add_argument("--veto", metavar="MODEL_PROPOSALS_JSON",
                    help="also measure the cut with the external model's certain veto, from a file in the engine's "
                         "model_proposals.json shape; without it the cut + veto figures are NOT RUN")
    ap.add_argument("--pinned", nargs=2, metavar=("TRUTH_DIR", "CORRECTIONS_DIR"),
                    help="read the truth and corrections files the floors file names, from these two directories, "
                         "instead of --truth/--corrections: what the preflight runs")
    args = ap.parse_args()
    if args.labels:
        for p in args.labels:
            if not os.access(p, os.R_OK) or not Path(p).is_file():
                print(f"NOT RUN — {p} is not on this box, or not readable here.")
                return NOT_RUN_EXIT
        return measure_labels(args.labels)
    if not args.ledger:
        ap.error("--ledger is required, unless --labels names a tester's labels file")
    floors_doc: dict[str, Any] = {}
    if args.pinned:
        if args.truth or args.corrections:
            ap.error("--pinned reads the files the floors file names; drop --truth/--corrections")
        floors_path = Path(args.floors)
        floors_doc = json.loads(floors_path.read_text(encoding="utf-8")) if floors_path.is_file() else {}
        args.truth, args.corrections = pinned_paths(floors_doc, Path(args.pinned[0]), Path(args.pinned[1]))
    if not args.truth and not args.corrections:
        print("NOT RUN — no truth file given (--truth / --corrections, or a floors file that names one for --pinned); "
              "nothing to measure against.")
        return NOT_RUN_EXIT
    for p in [*(args.truth or []), *(args.corrections or []), *([args.veto] if args.veto else []), args.ledger]:
        # access() first: in a directory this user may not read, is_file() raises instead of answering
        if not os.access(p, os.R_OK) or not Path(p).is_file():
            print(f"NOT RUN — {p} is not on this box, or not readable here.")
            return NOT_RUN_EXIT
    # A pinned run whose truth moved is compared with nothing, so it need not walk for minutes to
    # say so. A re-baseline is the one run that reads a moved truth on purpose.
    if args.pinned and args.rebaseline is None and not floors_are_comparable(
            floors_doc, fingerprint(args.truth or []), fingerprint(args.corrections or [])):
        print("NOT RUN — the truth moved since the floors were set: a pinned file's fingerprint is not the one "
              "the floors file carries; re-baseline with --rebaseline and the owner's sentence once the labelling is done.")
        return NOT_RUN_EXIT
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
