#!/usr/bin/env python3
"""A button the help tells you to press exists, under that name, in the app (#1315).

WHAT THIS CATCHES: a control renamed or removed in the app and still named in the help. The audit
of 23 September 2026 found the help saying **Remember this** after two buttons had
replaced it, and **Connect bank** where the accounts panel says Link account — with every help gate
green, because `check_help_citations.py` checks quoted lines and settings paths and leaves bold
alone on purpose. Replayed on the corpus as it stood before those two were corrected
(`83620b263^`), this gate names both.

WHY NOT EVERY BOLD SPAN. In this corpus `**...**` does two jobs: `**Re-sort**` is a button and
`**A snapshot, every day.**` is the writer's own lead-in. Measured on 25 September 2026: 1,226 bold
spans, 848 of them short enough to be a label, and 227 of those in no string of `en.json` — nearly
all of them prose. A gate with that much noise is one people learn to click past.

SO THE SENTENCE SAYS WHICH BOLD IS A CONTROL. A bold span is read as a control's name when the
words right beside it say so:

    press · click · tap · choose · pick · select · hit · use · tick     **Re-sort**
    switch on · turn off                                                **Exclude from totals**
    **Categorize** button · **Income** tab · **Dashboard detail** switch · **Connect AI** link
    **Coverage** tile — not a control, but a label on screen all the same (#1837)
    **Remember this** is ticked · **Save** stays greyed
    **Exclude from totals** in its row menu

On 25 September 2026 that read 44 names, and all 44 exist. The one it found missing before then was
a paragraph about a button that is gone — history, which is now written in italics.

EXISTS MEANS: the name — compared without case, markdown, curly or surrounding quotes, or a closing
full stop, colon or ellipsis — is a string in `en.json`, or a string there with a placeholder where
the help wrote a value: `**Restore all 3**` is `Restore all {count}`. A string that is nothing but
placeholders (`{card} {action}`) names nothing and is left out, the lesson
`check_help_citations.py` learned when such a template matched any two words.

LEFT TO THEIR OWN GATES: a keyboard key (`**Ctrl+K**`, `**Esc**`, `**n**`) is
`check_help_shortcuts.py`'s; a settings path (`**Settings → Filing**`) is checked segment by segment
by `check_help_citations.py`.

WHAT IT CANNOT SEE: a control named with none of those words beside it ("**Sign out**, which asks
before it acts"); a label that exists in `en.json` but on another screen; and a button that kept its
name and does something else. It says the help names buttons the app has. It does not say the help
is right about them.

A BUTTON THAT IS GONE ON PURPOSE — a paragraph about what used to be there — is written in italics,
not bold: bold says you can press it today.

PER LANGUAGE (#1594). A translated corpus in `docs/help/<locale>/` is read with its own words for
"press" and "button" and held to `<locale>.json`, the labels its reader sees — the English verbs
never occur in a German sentence, so the German pages were read by nothing, and a German page naming
the English label sends its reader looking for a button their screen does not have. A language whose
pages are there and yield no name at all fails, as English does.

Usage:
    python3 scripts/check_help_button_names.py           # verify
    python3 scripts/check_help_button_names.py --list    # every name read, and whether it exists
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HELP_DIR = REPO / "docs" / "help"
EN_JSON = REPO / "frontend" / "src" / "lib" / "i18n" / "messages" / "en.json"

#: Literal characters a template must carry of its own to name anything; `{card} {action}` has none.
MIN_LITERAL = 3

_VERB = (
    r"(?:press|presses|pressed|pressing|click|clicks|clicked|clicking|tap|taps|tapped|tapping"
    r"|choose|chooses|chose|choosing|pick|picks|picked|picking|select|selects|selected|selecting"
    r"|hit|hits|hitting|use|uses|using|tick|ticks|ticking|untick|unticks|unticking"
    r"|(?:switch|switches|switching|turn|turns|turning)\s+(?:on|off))"
)
#: The verb right before the name, with at most one small word between: "click on", "use the".
BEFORE = re.compile(rf"\b{_VERB}\s+(?:(?:the|its|on)\s+)?$", re.IGNORECASE)
#: The words right after the name that make it a control.
AFTER = re.compile(
    r"^,?\s+(?:(?:button|buttons|tab|switch|toggle|link|checkbox|tile|tiles)\b"
    r"|(?:is\s+|stays\s+)?(?:ticked|unticked|greyed)\b"
    r"|in\s+(?:its|the|a|that|each)\s+(?:[\w'-]+\s+){0,2}menu\b)",
    re.IGNORECASE,
)
#: The German corpus's verbs, as it addresses its reader: the imperative and the present, `du`.
_VERB_DE = (
    r"(?:drück|drücke|drückst|klick|klicke|klickst|tipp|tippe|tippst|wähl|wähle|wählst"
    r"|nutz|nutze|nutzt|verwende|verwendest|benutz|benutze|benutzt"
    r"|aktivier|aktiviere|aktivierst|deaktivier|deaktiviere|deaktivierst)"
)
_CONTROL_DE = r"(?:Schaltfläche|Schaltflächen|Knopf|Button|Reiter|Tab|Schalter|Link|Kontrollkästchen)"
#: German says it before the name ("drück auf **X**", "die Schaltfläche **X**") and after it.
BEFORE_DE = re.compile(
    rf"(?:\b{_VERB_DE}\s+(?:(?:auf|den|die|das|dem|der)\s+){{0,2}}|\b{_CONTROL_DE}\s*,?\s*)$", re.IGNORECASE
)
AFTER_DE = re.compile(
    rf"^,?\s+(?:{_CONTROL_DE}\b"
    r"|(?:ist\s+|bleibt\s+)?(?:angehakt|ausgegraut)\b"
    r"|(?:in|im)\s+(?:(?:seinem|ihrem|dem|jedem|einem)\s+)?(?:[\w'-]+\s+){0,2}\w*menü\b)",
    re.IGNORECASE,
)
#: Each corpus with its own words: `docs/help/` is English, `docs/help/<locale>/` its translation.
LANGUAGES: dict[str, tuple[re.Pattern[str], re.Pattern[str]]] = {
    "en": (BEFORE, AFTER),
    "de": (BEFORE_DE, AFTER_DE),
}
#: A keyboard key: one character, ⌘ and one, a modifier chord, or a named key.
KEY = re.compile(r"^(?:\S|⌘\S|(?:Ctrl|Strg|Cmd|Alt|Shift|Option)\+\S+|Esc|Escape|Enter)$", re.IGNORECASE)
#: Across a line break, because the corpus wraps and a label can straddle one — never across a
#: blank line, so one stray `**` cannot pair with the next paragraph's.
BOLD = re.compile(r"\*\*((?:(?!\n\s*\n)[^*])+?)\*\*")
_PLACEHOLDER = re.compile(r"\{[^{}]*\}")

LIMITS = (
    "This gate checks that a button the help tells you to press EXISTS in the app, where the\n"
    "sentence says it is one. It cannot see a control named without such a word, a label that\n"
    "sits on another screen, or a button that kept its name and does something else."
)


def normalise(text: str) -> str:
    """One spelling for both sides: no markdown, straight quotes, no closing stop, lower case."""
    text = re.sub(r"[`*]", "", text)
    text = text.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    text = re.sub(r"\s+", " ", text).strip().strip('"').strip()
    return text.rstrip(".:…").strip().lower()


def app_labels(messages: Path | None = None) -> tuple[set[str], list[re.Pattern[str]]]:
    """Every string of one language (English unless named): the plain ones as a set, the templates
    with their placeholders open."""
    exact: set[str] = set()
    templates: list[re.Pattern[str]] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, str):
            text = normalise(_PLACEHOLDER.sub("\x00", node))
            if "\x00" not in text:
                exact.add(text)
            elif len(text.replace("\x00", "").strip()) >= MIN_LITERAL:
                pieces = [re.escape(piece.strip()) for piece in text.split("\x00")]
                templates.append(re.compile(r"\s*.*?\s*".join(pieces)))

    walk(json.loads((messages or EN_JSON).read_text(encoding="utf-8")))
    return exact, templates


def control_names(
    text: str, before: re.Pattern[str] = BEFORE, after: re.Pattern[str] = AFTER
) -> list[tuple[int, str]]:
    """(line, name) for every bold span the words beside it call a control."""
    out: list[tuple[int, str]] = []
    for match in BOLD.finditer(text):
        name = re.sub(r"\s+", " ", match.group(1)).strip()
        if "→" in name or KEY.match(name):
            continue  # a settings path or a key: another gate's
        preceding = re.sub(r"\s+", " ", text[max(0, match.start() - 40) : match.start()])
        following = text[match.end() : match.end() + 60]
        if before.search(preceding) or after.match(following):
            out.append((text.count("\n", 0, match.start()) + 1, name))
    return out


def exists(name: str, exact: set[str], templates: list[re.Pattern[str]]) -> bool:
    text = normalise(name)
    return text in exact or any(template.fullmatch(text) for template in templates)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A button the help tells you to press exists.")
    parser.add_argument("--list", action="store_true", help="every name read, and whether it exists")
    args = parser.parse_args(argv)

    read: dict[str, int] = {}
    missing: list[tuple[str, int, str]] = []
    for locale, (before, after) in LANGUAGES.items():
        folder = HELP_DIR if locale == "en" else HELP_DIR / locale
        if locale != "en" and not folder.is_dir():
            continue  # a translation that has not landed yet
        exact, templates = app_labels(EN_JSON.parent / f"{locale}.json")
        read[locale] = 0
        for page in sorted(folder.glob("*.md")):
            where = page.relative_to(HELP_DIR).as_posix()
            for line, name in control_names(page.read_text(encoding="utf-8"), before, after):
                read[locale] += 1
                found = exists(name, exact, templates)
                if args.list:
                    print(f"  {'ok' if found else 'ABSENT':<7}{where}:{line}  {name}")
                if not found:
                    missing.append((where, line, name))

    unread = [locale for locale, n in read.items() if not n]
    if unread:
        print(
            f"[help-buttons] FAIL — no button name was read from the help ({', '.join(unread)}); the "
            "reading no longer fits the corpus.",
            file=sys.stderr,
        )
        return 1
    if missing:
        print("[help-buttons] the help tells you to press a button the app does not have:\n", file=sys.stderr)
        for page, line, name in missing:
            print(f"  - docs/help/{page}:{line}  **{name}**", file=sys.stderr)
        print(
            "\nEither the button was renamed and the help has to follow, or it is gone: then the\n"
            "sentence goes — or, when it tells what used to be there, the name is written in\n"
            "italics, because bold says you can press it today.\n\n" + LIMITS,
            file=sys.stderr,
        )
        return 1

    per_language = ", ".join(f"{locale} {n}" for locale, n in read.items())
    print(
        f"[help-buttons] {sum(read.values())} button name(s) the help tells you to press exist in the app "
        f"({per_language}).\n{LIMITS}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
