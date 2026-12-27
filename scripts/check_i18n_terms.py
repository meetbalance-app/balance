#!/usr/bin/env python3
"""One concept, one word — the designer's word list (NL and DE) must hold in the app and on the landing.

WHY THIS EXISTS. Measured on 4 September 2026 (#826): the app carried 113 short English terms with more
than one Dutch or German translation, 105 of them the same concept under a different word — *budget*
next to *begroting*, *Transaktion* in the app against *Umsatz* on the landing, *synchronisatie*,
*synchroniseren* and *sync* for one act. Nothing looked at that seam: `i18n:check` compares KEYS, and a
value is free to say anything. The designer settled the list on 4 September (her
`SPEC/ANTWOORD-woordenlijst-NL-DE-4-september.md`); `frontend/src/lib/i18n/terms.json` is that list
as data, and this gate keeps it from drifting again.

WHAT IT CHECKS. For every concept in terms.json, for NL and DE: no RETIRED word appears in a message
value (`frontend/src/lib/i18n/messages/{nl,de}.json`) or in that locale's block of the landing copy
(`landing/src/copy.ts`), except where the list says the word is a DIFFERENT concept there (`except`:
keys, phrases, landing keys). An exception reaches no further than its reason (#1995): a phrase
exempts the retired word inside that phrase, never the rest of the value, and a key exempts that key
(an entry ending in `.` is a prefix: every key under it), never a longer key that starts the same. A retired word matches as a whole word or as the head of a
compound (`budget` catches `budgetteren` and `maandbudget` does not — compounds are caught at their
own head only when listed), case-insensitively.

WHAT IT DOES NOT COVER, said out loud:
 - the other 19 locales and the help texts (`docs/help`), which follow once NL and DE hold;
 - the English source itself (`en.json` has the same question: transaction/payment, counterparty/
   merchant) — a separate measurement, per the designer's §4;
 - whether the STANDING word is actually used where the concept appears — this catches the retired
   word coming back, not a new third word. A third word is what the next measurement is for;
 - grammar around a replacement (gender, case, plural). A gate on words cannot read sentences.

Runs standalone (stdlib only): python3 scripts/check_i18n_terms.py
Exit 1 on findings, 0 on pass.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERMS = ROOT / "frontend/src/lib/i18n/terms.json"
MESSAGES = ROOT / "frontend/src/lib/i18n/messages"
LANDING_COPY = ROOT / "landing/src/copy.ts"

WORD = r"[\wäöüÄÖÜßéèëïóöúü-]"
# `{budget}` or `{count, plural, …}` is the message-format variable the code passes, not a word the
# reader sees; it is dropped before matching. Same for the landing: a source line is matched on its
# string LITERALS only — `budgetPacing:` is a TypeScript identifier and stays English by rule.
PLACEHOLDER = re.compile(r"\{[^{}]*\}")
STRING_LITERAL = re.compile(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"|`((?:[^`\\]|\\.)*)`")


def visible(value: str) -> str:
    return PLACEHOLDER.sub(" ", value)


def outside(value: str, phrases: list[str]) -> str:
    """The value with every exempt phrase blanked out, so a retired word is read only where no
    phrase holds it."""
    for phrase in phrases:
        value = re.sub(re.escape(phrase), lambda m: " " * len(m.group(0)), value, flags=re.IGNORECASE)
    return value


def key_exempt(key: str, keys: list[str]) -> bool:
    """An entry ending in `.` covers every key under it; any other entry covers itself."""
    return any(key.startswith(k) if k.endswith(".") else key == k for k in keys)


def literals(line: str) -> str:
    return " ".join(m.group(1) or m.group(2) or m.group(3) or "" for m in STRING_LITERAL.finditer(line))


def flatten(obj: object, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(flatten(v, f"{prefix}{k}."))
    elif isinstance(obj, str):
        out[prefix.rstrip(".")] = obj
    return out


def landing_block(text: str, locale: str) -> tuple[str, int]:
    """The `const nl: Copy = {…}` (or de) object of copy.ts, and the line it starts on."""
    start = text.index(f"const {locale}: Copy = {{")
    end = text.index("const de: Copy = {") if locale == "nl" else text.index("export const COPY")
    return text[start:end], text[:start].count("\n") + 1


def main() -> int:
    terms = json.loads(TERMS.read_text(encoding="utf-8"))
    copy_text = LANDING_COPY.read_text(encoding="utf-8")
    findings: list[str] = []
    checked_values = 0
    checked_words = 0
    for locale in ("nl", "de"):
        msgs = flatten(json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8")))
        block, offset = landing_block(copy_text, locale)
        lines = block.split("\n")
        checked_values += len(msgs) + len(lines)
        for concept, per in terms["concepts"].items():
            if locale not in per:
                continue
            spec = per[locale]
            exc = spec.get("except", {})
            exc_keys = list(exc.get("keys", []))
            exc_phrases = list(exc.get("phrases", []))
            exc_landing = exc.get("landing", [])
            for retired in spec.get("retired", []):
                checked_words += 1
                rx = re.compile(rf"(?<!{WORD}){re.escape(retired)}{WORD}*", re.I)
                for key, value in msgs.items():
                    if key_exempt(key, exc_keys) or not rx.search(outside(visible(value), exc_phrases)):
                        continue
                    findings.append(
                        f"{locale} · {key}: “{value[:90]}” — “{retired}” retired for “{concept}”, the word is “{spec['word']}”"
                    )
                for i, line in enumerate(lines):
                    m = rx.search(outside(visible(literals(line)), exc_phrases))
                    if not m:
                        continue
                    key_m = re.match(r"\s*([A-Za-z_][\w]*)\s*:", line)
                    key_name = key_m.group(1) if key_m else ""
                    if any(k.split(".")[-1] == key_name for k in exc_landing):
                        continue
                    findings.append(
                        f"{locale} · landing/src/copy.ts:{offset + i}: “{line.strip()[:90]}” — “{retired}” retired for “{concept}”, the word is “{spec['word']}”"
                    )

    if findings:
        print(f"[i18n-terms] {len(findings)} value(s) carry a word the word list retired:", file=sys.stderr)
        for f in findings:
            print(f"  - {f}", file=sys.stderr)
        print(
            "\nOne concept, one word (frontend/src/lib/i18n/terms.json — the designer's list of 4 September\n"
            "2026). Rewrite the value with the standing word, or — only when the retired word is a DIFFERENT\n"
            "concept in that string — add the key or phrase to that concept's `except` in terms.json.",
            file=sys.stderr,
        )
        return 1

    print(
        f"[i18n-terms] {checked_words} retired word(s) over {checked_values} NL+DE value(s) in the app and the landing"
        " — every concept keeps its one word."
    )
    print(
        "  NIET GEDEKT: the other 19 locales, the help texts, and the English source; a NEW third word\n"
        "  for a concept (this catches the retired ones coming back); grammar around a replacement."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
