#!/usr/bin/env python3
"""Text the help quotes from the app must still exist in the app.

WHAT THIS CATCHES: a renamed button, a renamed settings section, a reworded sentence — anything
where the words on a screen changed and the help still quotes the old ones. That is the class this
project walked into three times while the help was being written, and it is the one a gate can
actually see.

WHAT IT CANNOT SEE, and this is the larger half: **a behaviour change with no text change.** A
figure that starts counting something different, a default that moves, a button that keeps its
label and does something else — none of that touches a string, so none of it fails here. This gate
says the help still quotes words the app still has. It says nothing about whether the help is
right. That sentence is printed on every run for the same reason it is written here.

Also outside its reach: a screen named in ordinary prose rather than quoted, other than through a
Settings path; a string that still exists but has moved to another screen; a label deeper in a
path than its menu item whose old wording survives somewhere else in the app; and the end of a
path outside bold, which is read only as far as the longest menu title it begins with.

THREE CITATION FORMS ARE CHECKED, all of them already conventions rather than new rules:

    > quoted line          `docs/help/` reserves `>` for text the app itself shows, quoted
                           verbatim. The generator's own docstring says so.
    **Settings → X → Y**   a navigation path. Split on the arrow; every segment but the leading
                           "Settings" must exist as a string somewhere in the app.
    Settings → X …         the same path read STEP BY STEP against the menu (#1905), bold or not:
                           X must be an item of the settings menu in the page's language, or one of
                           its groups and then an item under it. The steps after it are the page's
                           own labels, which the line above reads. A string anywhere in the app was
                           not enough: "Settings → Sync" passed for years after the item became
                           "Sync & matching", because the word stood on other screens. In bold the
                           path ends where the bold does, so each step must be a title in full:
                           "Shops & services" no longer passes as "Shops" followed by prose.

WHICH MENU. A larger screen's is the settings register (`components/settings/registry.ts`): its
groups, and each topic under its group, by their titles in the page's language. A phone draws a
settings tree of its own (`mobile/screens/mobile-settings.tsx`): groups of its own, and rows that
are no topic of the register (Bank connections, Manual accounts, Envelopes) with names of their
own. ONE NAME PER PAGE (the owner's decision of 2 October 2026): a phone row that opens a topic
(`VIEW_TOPIC` there) carries that topic's title, so this reads such a row by the register's name
and a path names a page the same way on both screens; the phone's old second names
("Categorization engine" for Filing, "AI memory" for Assistant) are no item of either menu. A path
in a section or a paragraph about a phone (`PHONE_WORDS`, in its heading or in the paragraph
itself) is read against the phone's tree, and every other path against the register. Both are
read as text, as `gen-help.mjs` reads the figure registry: a reader that stops finding them can
only refuse every path, never pass one, and an empty menu stops the gate outright.

A TRANSLATED PAGE IS HELD TO ITS OWN LANGUAGE (#496). `docs/help/<locale>/` is matched against
`<locale>.json`, the labels its reader actually sees, and a path there starts at that language's
name for Settings. A German page quoting the English label would pass against `en.json` and send a
German reader looking for a button their screen does not have.

BOLD IS DELIBERATELY NOT CHECKED. In this corpus `**...**` does two jobs — `**Re-check
everything**` is a citation and `**A snapshot, every day.**` is the writer's own lead-in. Measured
before this was written: 105 bold spans, 43 of them prose. A gate with 41% noise is one people
learn to click past, which is worse than not having it. `check_help_button_names.py` reads the
part of it the sentence around it calls a button.

A TEMPLATE IS NOT A CITATION. A source string made only of placeholders — `"{card} {action}"` is
a real one in this app — normalises to `^.+ .+$` and matches any two words. Feeding those into the
matcher scored a triumphant 100% and accepted "Sync and matching", "Re-check all" and "Merging
removes nothing", none of which exist. Strings without enough literal text of their own are
dropped before matching, and `--probe` re-runs that negative test on demand.

Usage:
    python3 scripts/check_help_citations.py           # verify
    python3 scripts/check_help_citations.py --list    # every citation and where it was found
    python3 scripts/check_help_citations.py --probe   # prove it still rejects text that is absent
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HELP_DIR = REPO / "docs" / "help"
EN_JSON = REPO / "frontend" / "src" / "lib" / "i18n" / "messages" / "en.json"
BACKEND = REPO / "backend" / "app"
#: The two settings menus a path is read against (#1905): the larger screen's, and the phone's.
REGISTRY = REPO / "frontend" / "src" / "components" / "settings" / "registry.ts"
PHONE_SETTINGS = REPO / "frontend" / "src" / "components" / "mobile" / "screens" / "mobile-settings.tsx"

#: The translated corpora, by locale (#496): `docs/help/<locale>/`, held against `<locale>.json`
#: beside `en.json`. The value is that language's name for the Settings screen, which starts a
#: navigation path and is not a label inside it.
TRANSLATED: dict[str, str] = {"de": "Einstellungen"}

#: What says a section or a paragraph is about a phone, per language (#1905): its Settings paths
#: are then read against the phone's own tree. Every language of `TRANSLATED` has one.
PHONE_WORDS: dict[str, re.Pattern[str]] = {
    "en": re.compile(r"\bphones?\b", re.IGNORECASE),
    "de": re.compile(r"\b(?:Handys?|Telefons?)\b", re.IGNORECASE),
}

#: Minimum characters of NON-placeholder text a source string must carry to identify anything.
#: Below this it is a template — a shape the app fills in — not a sentence a reader can meet.
MIN_LITERAL = 3

#: A quotation shorter than this is matched only as a whole string, never as a fragment: a short
#: fragment is inside too many longer strings to prove anything.
FRAGMENT_FLOOR = 20

#: When matching a filled-in template, only literal runs at least this long count towards the
#: decision. Without it a template like "{a} · {b}" would be "matched" by the middle dot.
SEGMENT_FLOOR = 6

#: …and those runs together have to carry most of the citation. Measured: without this, the
#: template "Remove {stage}" accepted "Merging removes nothing" — six characters of evidence for
#: twenty-three characters of claim. Every real filled-in citation in this corpus clears 80%.
SEGMENT_SHARE = 0.6

#: Citations that are deliberately not checked, each with the reason. ONLY EVER SHRINKS.
#: Never add an entry to make a run pass — a citation that cannot be found is either a stale doc
#: or a gap in this matcher, and both are worth knowing about.
WAIVED: dict[str, str] = {
    "Renewing costs one login at the bank and keeps your history intact.": (
        "The tail of `settings.sessions.renewNudge`, whose `{count}` prefix is not in the quote. "
        "Matching a fragment ACROSS a placeholder would mean accepting any text that contains the "
        "literal pieces in order, which is looser than this gate is willing to be."
    ),
}

_PLACEHOLDER = re.compile(r"\{[^{}]*\}")
_MARKUP = re.compile(r"[`*]")
_WHITESPACE = re.compile(r"\s+")


def normalise(text: str) -> str:
    """One spelling for both sides: no markdown, no curly quotes, placeholders as a wildcard."""
    text = _MARKUP.sub("", text)
    text = text.replace("“", '"').replace("”", '"').replace("’", "'")
    text = _PLACEHOLDER.sub("\x00", text)
    return _WHITESPACE.sub(" ", text).strip().rstrip(".")


def literal_length(normalised: str) -> int:
    return len(normalised.replace("\x00", "").strip())


def app_strings(messages: Path | None = None) -> dict[str, str]:
    """Every string a reader can meet: the English messages, plus the backend's own sentences.

    `messages` names another language's file for a translated corpus (#496); the backend's
    sentences are English in every language, so they count for it too.
    """
    source = messages or EN_JSON
    found: dict[str, str] = {}

    def walk(node: object, path: str = "") -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, f"{path}.{key}" if path else key)
        elif isinstance(node, str):
            found[f"{source.name}:{path}"] = node

    walk(json.loads(source.read_text(encoding="utf-8")))

    for py in sorted(BACKEND.rglob("*.py")):
        text = py.read_text(encoding="utf-8", errors="replace")
        # Python joins adjacent string literals, so a sentence split over two source lines is one
        # string at runtime. Several of the longest messages in this app are written that way.
        text = re.sub(r'"\s*\n\s*"', "", text)
        for match in re.finditer(r'f?"([A-Z][^"\\]{10,400})"', text):
            line = text.count("\n", 0, match.start()) + 1
            found[f"{py.relative_to(REPO)}:{line}"] = match.group(1)
    return found


def build_index(messages: Path | None = None) -> tuple[dict[str, str], int]:
    """Source strings that can identify something, and how many were dropped as templates."""
    raw = app_strings(messages)
    index = {}
    for key, value in raw.items():
        normalised = normalise(value)
        if literal_length(normalised) >= MIN_LITERAL:
            index[key] = normalised
    return index, len(raw) - len(index)


def find(citation: str, index: dict[str, str]) -> str | None:
    """Where this citation lives in the app, or None.

    THREE WAYS, TIGHTEST FIRST.

    1. The same string. A label, a section name, a sentence with nothing variable in it.
    2. A fragment of a longer string, for a quotation that takes the useful half of a sentence.
       Only above `FRAGMENT_FLOOR`: a short fragment sits inside too many longer strings to prove
       anything.
    3. A TEMPLATE WITH ITS VALUES FILLED IN. The app says "Committed to {count} recurring
       charges"; a help page quoting that to a reader writes "Committed to 7 recurring charges",
       and it is right to — a reader has never seen a brace. So every literal run of the template
       must appear in the citation, in order, with something between them where the placeholder
       was. `SEGMENT_FLOOR` keeps the short connective runs (" · ", " of ") out of the decision,
       and `SEGMENT_SHARE` requires what is left to account for most of the citation — six
       characters of evidence must not be allowed to carry a twenty-three character claim.
    """
    text = normalise(citation)
    if not text:
        return None
    for key, value in index.items():
        if value.lower() == text.lower():
            return key
    if len(text) < FRAGMENT_FLOOR:
        return None
    lowered = text.lower()
    for key, value in index.items():
        if "\x00" not in value and lowered in value.lower():
            return key
    for key, value in index.items():
        if "\x00" not in value:
            continue
        segments = [part.strip().lower() for part in value.split("\x00")]
        segments = [part for part in segments if len(part) >= SEGMENT_FLOOR]
        if not segments:
            continue  # nothing but placeholders and punctuation: a shape, not a sentence
        if sum(len(part) for part in segments) < SEGMENT_SHARE * len(lowered):
            continue  # too little of the citation is accounted for to call this a match
        cursor = 0
        for part in segments:
            position = lowered.find(part, cursor)
            if position < 0:
                break
            cursor = position + len(part)
        else:
            return key
    return None


def citations(folder: Path | None = None, settings: str = "Settings") -> list[tuple[str, int, str, str]]:
    """(page, line, kind, text) for every citation in one corpus — the English one unless named.

    `page` is relative to `docs/help/`, so a translated page reads `de/errors.md` in every report,
    and `settings` is that language's name for the Settings screen.
    """
    out: list[tuple[str, int, str, str]] = []
    for page in sorted((folder or HELP_DIR).glob("*.md")):
        name = page.relative_to(HELP_DIR).as_posix()
        for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), start=1):
            if line.startswith("> "):
                out.append((name, number, "quote", line[2:].strip()))
            for match in re.finditer(r"\*\*([^*]*→[^*]*)\*\*", line):
                for segment in match.group(1).split("→"):
                    segment = segment.strip().rstrip(".")
                    # The app's own name for the screen ("Settings", "Einstellungen"), not a
                    # label inside it.
                    if segment and segment != settings:
                        out.append((name, number, "path", segment))
    return out


_ARROW = " → "


@dataclass(frozen=True)
class Menu:
    """One settings menu in one language: the titles a reader can open, and each group heading
    with the titles under it."""

    source: str
    items: frozenset[str]
    groups: dict[str, frozenset[str]]


def _read(path: Path, what: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        sys.exit(f"[help-citations] cannot read {what} ({path}): no Settings path can be checked.")


def _label(key: str, messages: dict[str, object], english: dict[str, object]) -> str:
    """A label as its reader sees it: the language's own, else English, which the app falls back
    to for a key the language lacks."""
    for source in (messages, english):
        node: object = source
        for part in key.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, str):
            return node
    sys.exit(f"[help-citations] the menu names `{key}`, which no message file holds.")


def _menu(source: str, groups: list[tuple[str, list[str]]], messages: Path) -> Menu:
    """A menu from (group label key, its items' label keys), in the language of `messages`."""
    english = json.loads(EN_JSON.read_text(encoding="utf-8"))
    own = json.loads(messages.read_text(encoding="utf-8"))
    titled = {
        _label(group, own, english): frozenset(_label(item, own, english) for item in items)
        for group, items in groups
    }
    items = frozenset(title for under in titled.values() for title in under)
    if not items:
        # THE INSTRUMENT FIRST: a menu read as empty would refuse every path for a reason that is
        # not the help's, and one read wrongly could pass them; neither is a measurement.
        sys.exit(f"[help-citations] no item read from {source}: the reader no longer fits the file.")
    return Menu(source=source, items=items, groups=titled)


def _topics() -> list[tuple[str, str, str]]:
    """(id, group, label key) of every topic in the settings register, in its order."""
    return re.findall(
        r'id: "([\w-]+)",\s*group: "([\w-]+)",\s*icon: \w+,\s*labelKey: "([\w.]+)"',
        _read(REGISTRY, "the settings register"),
    )


def register_menu(messages: Path) -> Menu:
    """The larger screen's settings menu: the register's groups and each topic under its group."""
    text = _read(REGISTRY, "the settings register")
    keys = dict(re.findall(r'\{ id: "([\w-]+)", labelKey: "([\w.]+)" \}', text))
    topics: dict[str, list[str]] = {group: [] for group in keys}
    for _topic, group, key in _topics():
        topics.setdefault(group, []).append(key)
    return _menu(
        "the settings menu (registry.ts)",
        [(keys[group], items) for group, items in topics.items() if group in keys],
        messages,
    )


def phone_menu(messages: Path) -> Menu:
    """The phone's settings tree: the hub's groups and their rows, a row that opens a topic of the
    register (`VIEW_TOPIC`) by that topic's title (#1905), any other by its own (`mobile.set.<id>`)."""
    text = _read(PHONE_SETTINGS, "the phone's settings")
    titles = {topic: key for topic, _group, key in _topics()}
    block = re.search(r"const VIEW_TOPIC\b[^=]*=\s*\{(.*?)\};", text, re.DOTALL)
    named = dict(re.findall(r'(\w+): "([\w-]+)"', block.group(1))) if block else {}
    if not named or not set(named.values()) <= titles.keys():
        # THE INSTRUMENT FIRST, as for an empty menu: a row read as having no topic is held to a
        # key that no longer exists, which says nothing about the help.
        sys.exit("[help-citations] cannot read which phone rows open a topic (VIEW_TOPIC, mobile-settings.tsx).")
    start = text.find("const groups:")
    hub = text[start : text.find("\n  ];", start)] if start >= 0 else ""
    groups = [
        (
            chunk[: chunk.index('"')],
            [
                titles[named[row]] if row in named else f"mobile.set.{row}"
                for row in re.findall(r'\{\s*id: "(\w+)"', chunk)
            ],
        )
        for chunk in re.split(r'title: t\("', hub)[1:]
    ]
    return _menu("the phone's settings (mobile-settings.tsx)", groups, messages)


def menu_paths(folder: Path, settings: str, phone: re.Pattern[str]) -> list[tuple[str, int, str, bool, bool]]:
    """(page, line, the text after `Settings → `, whether it is about a phone, whether it is bold)
    for every Settings path in one corpus. About a phone: the section's heading or the paragraph
    says so. A bold path's text ends where the bold does; any other runs to the end of the line."""
    out: list[tuple[str, int, str, bool, bool]] = []
    start = settings + _ARROW
    for page in sorted(folder.glob("*.md")):
        name = page.relative_to(HELP_DIR).as_posix()
        heading = ""
        for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), start=1):
            if line.startswith("#"):
                heading = line
                continue
            on_a_phone = bool(phone.search(heading) or phone.search(line))
            for match in re.finditer(re.escape(start), line):
                rest = line[match.end() :]
                # Inside bold when an odd number of `**` stands before it on the line.
                bold = line.count("**", 0, match.start()) % 2 == 1 and "**" in rest
                if bold:
                    rest = rest[: rest.index("**")]
                out.append((name, number, _MARKUP.sub("", rest), on_a_phone, bold))
    return out


def _title_at(text: str, titles: frozenset[str] | set[str]) -> str | None:
    """The longest of `titles` that `text` begins with, ending where a word ends."""
    fits = [
        title
        for title in titles
        if text.startswith(title) and (len(text) == len(title) or not text[len(title)].isalnum())
    ]
    return max(fits, key=len, default=None)


def menu_miss(rest: str, menu: Menu, bold: bool = False) -> str | None:
    """None when `rest`, the text after `Settings → `, begins with an item of `menu`, or with a
    group of it and then an item under that group; else the words the path names instead.

    A bold path ends where the bold does, so there each step is a title in full or a miss: read as
    a beginning, "Shops & services" passed as the item "Shops" with prose after it."""
    if bold:
        steps = [step.strip().rstrip(".") for step in rest.split("→")]
        if steps[0] in menu.items:
            return None
        if steps[0] in menu.groups and len(steps) > 1 and steps[1] in menu.groups[steps[0]]:
            return None
        return " → ".join(steps[:2] if steps[0] in menu.groups else steps[:1])[:72]
    step = _title_at(rest, menu.items | menu.groups.keys())
    if step in menu.items:
        return None
    after = rest[len(step) + len(_ARROW) :] if step is not None else ""
    if step is not None and rest[len(step) :].startswith(_ARROW) and _title_at(after, menu.groups[step]):
        return None
    # What the path says, up to where its sentence goes on.
    return re.split(r"[,.;:()]", rest, maxsplit=1)[0].strip()[:72]


LIMITS = (
    "This gate checks that quoted text still EXISTS in the app. It cannot see a behaviour change\n"
    "that left the words alone — a figure that counts something different, a default that moved,\n"
    "a button that kept its label. That is the larger half of going stale, and no gate catches it."
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="print every citation and its source")
    parser.add_argument("--probe", action="store_true", help="prove it rejects text that is absent")
    args = parser.parse_args()

    index, dropped = build_index()

    if args.probe:
        # The negative test, kept runnable rather than described. Every one of these is a plausible
        # rewording of something the help quotes, and none of it exists in the app.
        absent = [
            "Re-check all",
            "Sync and matching",
            "Merging removes nothing",
            "Runs the transfer matcher over your whole history.",
            "Store these codes somewhere safe. Each code works twice",
            "Renewing costs two logins at the bank and keeps your history intact.",
            # The one this gate actually caught on its first run against the real corpus: the
            # help said "Settings → Logs" twice and the section is called "Activity log".
            "Logs",
            "Committed to 7 recurring payments",  # the template's own words, one of them changed
        ]
        leaked = [text for text in absent if find(text, index) is not None]
        for text in absent:
            hit = find(text, index)
            print(f"  {'ACCEPTED — ' + hit if hit else 'rejected':<44} {text[:52]!r}")
        print(
            f"\n[help-citations] {len(absent) - len(leaked)}/{len(absent)} rejected. "
            f"{dropped} template string(s) held out of the index."
        )
        return 1 if leaked else 0

    # One corpus per language — English, then each translation that exists yet (#496) — and each
    # is matched against the strings its own reader sees.
    corpora = [(HELP_DIR, "Settings", index, EN_JSON, "en")] + [
        (
            HELP_DIR / locale,
            settings,
            build_index(EN_JSON.parent / f"{locale}.json")[0],
            EN_JSON.parent / f"{locale}.json",
            locale,
        )
        for locale, settings in TRANSLATED.items()
        if (HELP_DIR / locale).is_dir()
    ]
    found: list[tuple[str, int, str, str, str]] = []
    missing: list[tuple[str, int, str, str]] = []
    menu_found = 0
    for folder, settings, corpus_index, messages, locale in corpora:
        for page, line, kind, text in citations(folder, settings):
            if text in WAIVED:
                continue
            key = find(text, corpus_index)
            if key:
                found.append((page, line, kind, text, key))
            else:
                missing.append((page, line, kind, text))
        # Each Settings path against the menu its reader sees, in that language (#1905).
        larger, phone = register_menu(messages), phone_menu(messages)
        for page, line, rest, on_a_phone, bold in menu_paths(folder, settings, PHONE_WORDS[locale]):
            menu = phone if on_a_phone else larger
            named = menu_miss(rest, menu, bold)
            if named is None:
                menu_found += 1
            else:
                missing.append((page, line, "menu", f"{named} — no item of {menu.source}"))

    if args.list:
        for page, line, kind, text, key in found:
            print(f"  {kind:<6} {page}:{line}\n           {text[:88]}\n        -> {key}")
        return 0

    if missing:
        print("[help-citations] the help quotes text the app no longer has:\n", file=sys.stderr)
        labels = {"quote": "quoted line", "path": "navigation segment", "menu": "menu path"}
        for page, line, kind, text in missing:
            print(f"  - docs/help/{page}:{line}  ({labels[kind]})", file=sys.stderr)
            # A menu path names its menu after the words, so it is never cut.
            print(f"      {text if kind == 'menu' else text[:96]}", file=sys.stderr)
        print(
            "\nEither the app was reworded and the help has to follow, or the citation was never\n"
            "verbatim. Do not add it to WAIVED to make this pass — that list is for citations this\n"
            "matcher genuinely cannot reach, and it only ever shrinks. A menu path names the item\n"
            "as that menu titles it in the page's language: the larger screen's register, or in a\n"
            "section or paragraph about a phone, the phone's own settings.\n\n" + LIMITS,
            file=sys.stderr,
        )
        return 1

    quotes = sum(1 for row in found if row[2] == "quote")
    paths = len(found) - quotes
    waived = f", {len(WAIVED)} waived" if WAIVED else ""
    print(
        f"[help-citations] {quotes} quoted line(s) and {paths} navigation segment(s) still exist "
        f"in the app, and {menu_found} menu path(s) name an item of their menu{waived}, over "
        f"{len(corpora)} language(s) of help.\n{LIMITS}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
