#!/usr/bin/env python3
"""The seven day-one help pages exist in German, and each one is German rather than a copy (#496).

WHY A GATE. A reader running the app in German gets English help: `docs/help/` holds the English
corpus and nothing else. #496 translates the seven day-one pages into `docs/help/de/`, one patch
per page, reviewed by a person — and a translated corpus that nobody measures decays the way an
unread one does: a page deleted in a clean-up, a page overwritten with its English source by a
tool that copies "missing" files, a stub of two lines left to "do later". This gate says, per
page, that the file is there and that it is the page it claims to be.

WHAT IT MEASURES, per page in `DAY_ONE`:
  * the file `docs/help/de/<page>.md` exists;
  * its word count is at least `MIN_WORD_RATIO` (60%) of the English source's — a stub fails;
  * its sha256 differs from the source's — a copy fails;
  * its German function-word density is at least `MIN_DENSITY` per 100 words, against the frozen
    token set below — an English file under a German name fails. The set is the shape of
    `DUTCH_TOKENS` in `backend/scripts/check_api_docs.py`: tokens that are not English words, or
    whose German spelling differs from the English one. Measured basis (20 September 2026): the
    set hits 0 times in the 78,661 words of English help, while every `de.json` string of 15+
    words carries at least one, lowest density 6.2 — so 5.0 is a floor with a margin, not a guess.

WHAT IT DOES NOT MEASURE, said out loud: whether the German is any good, whether it quotes the
labels the German UI actually ships (`check_help_citations.py` owns quotations, per corpus), or
whether it still matches today's English. Those stay a person's job.

WHEN IT RUNS. Standalone today. It joins `release_preflight.sh` the day all seven files exist —
the issue's own rule: a gate that stands red for weeks gets switched off.

Usage:
    python3 scripts/check_help_de_subset.py            # the gate: exit 0, or 1 naming each failing path
    python3 scripts/check_help_de_subset.py --list     # the measurement per page, pass or fail
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HELP = REPO / "docs" / "help"
HELP_DE = HELP / "de"

#: The seven day-one pages (#489), by id.
DAY_ONE: tuple[str, ...] = (
    "getting-started",
    "what-balance-does",
    "banks-and-consent",
    "importing",
    "budgets-and-envelopes",
    "errors",
    "security",
)

MIN_WORD_RATIO = 0.60
MIN_DENSITY = 5.0  # German function words per 100 words

#: Unambiguous German tokens: not English words, or spelled differently from the English one.
#: Deliberately without the ones that are also English or Dutch (in, an, was, so, man, die, hat,
#: es, ins, …). Measured on 20 September 2026: 0 hits in the 78,661 words of the English corpus;
#: every `de.json` string of 15+ words (207 of them) carries at least one, lowest density 6.2.
GERMAN_TOKENS = frozenset(
    {
        "und", "oder", "nicht", "kein", "keine", "keinen", "eine", "einen", "einem", "einer",
        "eines", "der", "das", "dem", "den", "des", "ist", "sind", "wird", "werden", "wurde",
        "wurden", "sich", "auch", "aber", "wenn", "dann", "noch", "nur", "schon", "sehr",
        "mit", "ohne", "für", "über", "unter", "zwischen", "nach", "vor", "bei", "aus", "zum",
        "zur", "vom", "beim", "durch", "gegen", "seit", "bis", "auf", "als", "dass",
        "weil", "damit", "welche", "welcher", "welches", "diese", "dieser", "dieses", "jede",
        "jeder", "jedes", "alle", "allen", "aller", "ihre", "ihren", "ihrer", "ihrem", "seine",
        "seinen", "seiner", "seinem", "deine", "deinen", "deiner", "deinem", "dein", "sie", "wir",
        "ihr", "du", "ich", "kann", "können", "muss", "müssen", "soll", "sollen", "darf",
        "dürfen", "haben", "hatte", "hatten", "gibt", "geht", "steht", "bleibt", "zeigt",
        "nichts", "etwas", "immer", "wieder", "hier", "dort", "jetzt", "heute", "morgen",
        "gestern", "monat", "monate", "monats", "konto", "konten", "umsatz", "umsätze",
        "kategorie", "kategorien", "einstellungen", "übersicht", "zahlung", "zahlungen",
        "eingabe", "ausgabe", "ausgaben", "einnahmen", "sicherheit", "passwort", "schlüssel",
    }
)

_WORD = re.compile(r"[A-Za-zÄÖÜäöüß]+")


def _words(text: str) -> list[str]:
    return _WORD.findall(text)


def _density(text: str) -> float:
    words = _words(text)
    if not words:
        return 0.0
    hits = sum(1 for w in words if w.lower() in GERMAN_TOKENS)
    return hits * 100.0 / len(words)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def measure(page: str) -> tuple[bool, list[str], dict[str, float | int | bool]]:
    """(ok, reasons, figures) for one page. Every failing rule is named, not just the first."""
    source = HELP / f"{page}.md"
    german = HELP_DE / f"{page}.md"
    reasons: list[str] = []
    figures: dict[str, float | int | bool] = {}
    if not source.exists():
        return False, [f"{source.relative_to(REPO)}: the English source is missing"], figures
    if not german.exists():
        return False, [f"{german.relative_to(REPO)}: missing"], figures
    source_words = len(_words(source.read_text(encoding="utf-8")))
    german_text = german.read_text(encoding="utf-8")
    german_words = len(_words(german_text))
    ratio = german_words / source_words if source_words else 0.0
    density = _density(german_text)
    same = _sha(source) == _sha(german)
    figures.update(words=german_words, source_words=source_words, ratio=round(ratio, 2), density=round(density, 1), copy=same)
    if same:
        reasons.append(f"{german.relative_to(REPO)}: byte-identical to its English source (a copy, not a translation)")
    if ratio < MIN_WORD_RATIO:
        reasons.append(
            f"{german.relative_to(REPO)}: {german_words} words against {source_words} in English "
            f"({ratio:.0%}, floor {MIN_WORD_RATIO:.0%}) — a stub"
        )
    if density < MIN_DENSITY:
        reasons.append(
            f"{german.relative_to(REPO)}: German function-word density {density:.1f} per 100 words "
            f"(floor {MIN_DENSITY:.1f}) — not German"
        )
    return not reasons, reasons, figures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="print the measurement per page")
    args = parser.parse_args(argv)

    failures: list[str] = []
    for page in DAY_ONE:
        ok, reasons, figures = measure(page)
        if args.list:
            state = "ok  " if ok else "FAIL"
            detail = ", ".join(f"{k}={v}" for k, v in figures.items()) or "—"
            print(f"[help-de] {state} {page}: {detail}")
        failures.extend(reasons)
    if failures:
        print(f"[help-de] {len(failures)} finding(s) over {len(DAY_ONE)} day-one page(s):")
        for line in failures:
            print(f"  - {line}")
        print(
            "[help-de] NOT measured: whether the German is any good, whether it quotes the labels the German UI "
            "ships, or whether it still matches today's English."
        )
        return 1
    print(f"[help-de] OK — {len(DAY_ONE)} day-one pages present in German, each a translation and not a copy or a stub.")
    print(
        "[help-de] NOT measured: whether the German is any good, whether it quotes the labels the German UI "
        "ships, or whether it still matches today's English."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
