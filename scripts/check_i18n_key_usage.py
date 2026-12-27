#!/usr/bin/env python3
"""A message key that nothing renders is hand-written prose no reader can reach.

WHY. `en.json` is the source dictionary and every key in it has 21 counterparts, one per locale.
`nl` is hand-written native Dutch and is never machine-translated, so a dead key is a sentence a
person wrote by hand for a string that appears on no screen. `i18n:check` cannot see this: it
verifies that every locale has the SAME keys, never that any of them is USED.

AND IT IS FALSE EVIDENCE, WHICH IS WORSE THAN WASTE. A dead key reads exactly like a live one when
you grep for a label. Four candidate definitions for the help glossary were drafted from keys
nothing renders — one of them, `settingsGovernance.bootstrapButton` ("Smart recategorise"), has a
live sibling with a DIFFERENT label: the button actually reads "Re-sort". Anyone reasoning from
`en.json` gets the wrong name for a real button (#452).

WHAT COUNTS AS RENDERED, and every rule here is deliberately generous, because a false "dead"
verdict invites deleting a live string:

  * the full dotted key IS a string literal somewhere in the code — `"a.b"`, `'a.b'`, `` `a.b` `` —
    read by a lexer that skips comments and regex literals, so a quote in either is neither a
    literal nor the start of one (#721);
  * a plural or ordinal variant resolves to its base key, so `x_plural` keeps `x` alive;
  * a template literal with an interpolation holds live the keys its fixed parts can spell: the
    text before the first `${` and the text after the last `}`. `t(`transactions.duplicatesField${…}`)`
    holds `transactions.duplicatesField*`, not all of `transactions.*` (#1371: the namespace rule held
    46 dead keys live, one template per namespace being enough to hide the rest);
  * only product code reads: a key quoted in a `*.test.*` / `*.spec.*` file or under `src/test/`
    is not rendered by that (#1371 — a test that names a key proves the test, not the screen).

THE FLOOR IS EXACT AND ONLY EVER GOES DOWN. A run reporting MORE dead keys than the floor is a new
one arriving — usually a key written for a surface that was never wired up. A run reporting FEWER
fails too, and asks for the floor to be lowered to what it measured: a floor left stale is a gate
that has stopped measuring, and this repo's coverage floors carry the same rule (ADR-0008).

WHAT THIS DOES NOT MEASURE, said out loud because a gate that does not print its own reach gets
read as one that covers everything:

  * keys rendered from outside `frontend/src` — a build script, the landing, the backend;
  * whether a key that IS rendered is rendered on a screen a reader can actually reach;
  * whether the sentence is any good, or still describes the app.

Deletion is not this script's job. A key can be legitimately unreferenced — reserved for a surface
being built, or reached by a pattern no scan sees — and deciding which is a reading of each one.
This measures; the removing is a separate, deliberate pass.

Usage:
    python3 scripts/check_i18n_key_usage.py            # verify against the floor
    python3 scripts/check_i18n_key_usage.py --list     # every unrendered key
    python3 scripts/check_i18n_key_usage.py --namespaces  # the count per namespace
    python3 scripts/check_i18n_key_usage.py --probe    # assert the scan still reads
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SOURCES = REPO / "frontend" / "src"
MESSAGES = SOURCES / "lib" / "i18n" / "messages"
EN_JSON = MESSAGES / "en.json"

#: Keys in `en.json` that nothing under `frontend/src` renders, measured 2026-08-28 on `main`.
#: ONLY EVER LOWER THIS. Raising it to make a run pass is adding hand-written Dutch for a string
#: no reader can reach and calling it green.
#:
#: 378 -> 377 on the day it was written: `budget.spentScopeHint` had shipped in all 22 languages
#: and was rendered by nothing, and the tooltip that renders it landed hours later (#454). That is
#: the ratchet doing the only thing it is for — a run that measured FEWER refused to pass until
#: the number here said so.
#:
#: 339 -> 325 on 5 September 2026. Two settings screens were deleted — an account's settings and
#: the bank-connection list, both of which the accounts panel already carried — and their 49 keys
#: per language went with them. 1,078 strings in 22 languages for two surfaces that no longer
#: exist; the parity check would have kept every one of them green forever.
#:
#: 325 -> 305 on 7 September 2026. `connectBank.countries` — twenty country names, hand-carried in
#: all 22 languages, rendered by nothing since the picker started building its list from
#: `COUNTRY_CODES` through `Intl.DisplayNames` (connect-bank-dialog.tsx). The browser already knows
#: what "NL" is called in Bulgarian; the dictionary was a second, staler answer to the same
#: question. One decision, not 22.
#: 305 -> 293 on 7 September 2026. Two whole namespaces, dead end to end and referenced by no
#: component at all: `topExpenses` (a "Top expenses" card, 7 keys) and `goals` (5 keys, superseded
#: by the live `savingsGoals` that savings-goals-card.tsx actually renders). 264 hand-written
#: strings across 22 languages for two surfaces that do not exist. Checked before cutting: neither
#: name appears in any `.tsx` under `frontend/src`, and no key of either is named anywhere else in
#: the repository as a complete key — the scan below only reads `frontend/src`, so that second
#: sweep is the part it cannot do for itself. 293 -> 292 in the same pass: `reports.hero.title`
#: moved into KEPT below rather than being deleted.
#:
#: 292 -> 248 on 7 September 2026. Forty-four leftovers of surfaces that were replaced rather than
#: removed, read one at a time: the old push panel (12 — the live notification matrix computes the
#: same three unsupported states and answers all of them with one `settings.notifMatrix.pushHint`,
#: and its trigger rows carry their own `settings.notifMatrix.trigger*` labels), the category chart
#: the reports renderer replaced (5, keeping `other`, which it still uses), a PWA return notice for
#: a flow no file detects (`connectBank.pwaReturn*` — nothing under frontend/src reads
#: `display-mode: standalone`), and single labels left behind in twelve live namespaces. 968
#: strings across 22 languages. Cross-checked before cutting: none of the 44 is named as a complete
#: key anywhere else in the repository, and none is reserved by an open issue.
#:
#: 248 -> 162 on 7 September 2026. Eighty-six labels left behind by nine dashboard cards that were
#: REDESIGNED rather than removed — every one of those namespaces still has live keys (forecast 19,
#: budget 19, spendPulse 22, moneyFlow 14, netWorthTrend 14, insights 12, investments_widget 9,
#: incomeTrend 7), so the surface exists and these strings are simply not on it any more. The clearest
#: case is `healthScore.gradeA`-`gradeF`: the letter grade was retired when an empty install scored
#: an F, and `kpi-hero.tsx` now renders `notYetMeasurable` and a weakest-lever sentence instead.
#: 1,892 strings across 22 languages.
#:
#: 162 -> 88 on 7 September 2026. Seventy-four more of the same kind, across seven namespaces that
#: are all still live: the accounts panel's per-consent expiry wording (the surface now says
#: `linksExpired` and the header carries `statusTokenExpiring`), the retired `accounts` card labels
#: beside its nine live ones, the categoriser's confidence words, and single labels in `common`,
#: `dashboard`, `import` and `mobile`. 1,628 strings.
#:
#: THE COST THIS PASS MADE VISIBLE, and the reason #452 asks for the deletion rather than just the
#: gate: two help pages were quoting four of these strings. `docs/help/notifications.md` claimed
#: Balance "says which of the three reasons applies" when push is unavailable — it has shown ONE
#: line for all three for as long as the notification matrix has existed, and that line names the
#: browser even when the server is the reason. The citation gate could not see it: the strings were
#: still in the dictionary, so the quotes still resolved. A dead key is not waste, it is evidence
#: that reads exactly like the live kind.
#:
#: 88 -> 0 on 7 September 2026. The last two namespaces, and both needed reading rather than
#: sweeping. `reports` (21): the annual-overview labels the builder replaced, plus six of the eight
#: `reports.hero.*` — `net` and `netNote` stay because the designer's brand-bar revision keeps
#: exactly those two, and `reports.hero.title` went WITH the rest because the sentence naming it in
#: her specification is the one that removes its `CardHeader`. `settings` (68): four whole
#: subgroups whose sections moved rather than vanished — milestones to a dashboard dialog, demo to
#: the settings page itself, reconciliation to the accounts panel (the client still calls
#: `/accounts/{id}/reconcile`) — and one that did NOT move: the low-balance threshold is
#: readable and writable over `/system/config`, drives a live alert kind, and no screen can set it.
#: Its five strings were the last record of that, so #921 was filed before they were removed.
#:
#: ZERO IS NOT THE END OF THE MEASUREMENT. 69 namespaces are still held live wholesale by an
#: interpolated template literal, so a dead key inside one of them is invisible here.
FLOOR = 0

#: KEPT ON PURPOSE, and therefore not counted dead. A key can be legitimately unrendered: reserved
#: for a surface being built, where deleting it means writing the same 22 strings again later. Each
#: entry says WHO is going to render it, so that a reservation nobody claims expires by being
#: unreadable rather than by being forgotten. Anything not listed here and not rendered is dead.
#:
#: EMPTY TODAY, and the one candidate is why the rule says "who", not "where it is mentioned".
#: `reports.hero.title` was put here on 7 September 2026 because the designer's own specification
#: names it. Reading the sentence around the name reversed it: her brand-bar revision has
#: `HeroBanner` LOSE its `CardHeader` — the icon, the title and the action slot — because "zonder
#: titel en zonder actie heeft die kaart geen kop meer nodig". The key was named in the passage
#: that removes it. It went with the rest of the pass. A mention is not a reservation.
KEPT: dict[str, str] = {
    # Rendered by no screen, but a test uses each as a fixture for the formatter it exercises
    # (#1371). Drop one here in the same change that gives its test another key.
    "categoryTrend.subtitleWindow": "i18n.test.tsx: the interpolation fixture",
    "common.settings": "i18n.test.tsx: the plain-key fixture",
    # The core sentences' one source (#1821, the tagline #1858). No app screen shows these three; the
    # landing and the README show the first, and no page says the other two since the founding page went. Their sibling `about.whatItIs` is rendered by the app's own metadata (layout.tsx).
    "about.benefit": "the landing and the README, held by scripts/check_core_sentences.py",
    "about.forWhom": "a core sentence no page says for now, kept by scripts/check_core_sentences.py",
    "about.tagline": "a core sentence no page says for now, kept by scripts/check_core_sentences.py",
}

# i18next's own suffixes. A count-dependent variant is not a key of its own to a reader.
_VARIANT = re.compile(r"_(plural|zero|one|two|few|many|other|\d+)$")
_TEST_FILE = re.compile(r"\.(test|spec)\.tsx?$")

# THE LITERALS ARE READ BY A LEXER, NOT PAIRED BY A REGEX OVER THE WHOLE FILE (#721). The first
# version of this script collected `"…"` with one regex over the file text, which pairs quotes
# left to right and has no idea what a comment or a regex literal is. One lone `"` — in a
# character class such as `/[\\/:*?"<>|]+/g`, or in a comment that names the glyph — flipped the
# parity of every quote after it: the opener of one literal paired with the closer of the next,
# and every `t("…")` in between vanished into what the scanner took for one long string. Fourteen
# keys in one file read as rendered-by-nothing the day three identical `.replace()` blocks were
# merged into one. That side is loud. The quiet side is the same instrument counting a key
# quoted only in a comment, or only inside a regex, as rendered — the key must BE a string
# literal in CODE: `"settings.title"` renders `settings.title`; `// see "settings.title"` does not.
#
# So `literals()` walks the source the way the language does: a comment is skipped to its end, a
# regex literal to its closing slash, a template literal keeps its `${…}` expressions as code, and
# a string that reaches the end of its line without closing is dropped rather than carried on —
# which is what bounds a stray quote to its own line instead of the rest of the file.
#
# Regex or division is the one place this is a guess, because `/` is both. The rule is the usual
# one — a regex can only START where an expression can — read off the last significant character
# before the slash. Wrong in both directions is contained: a regex read as division leaks its body
# into code, where a quote inside it can only spoil its own line, and a division read as a regex
# is refused as soon as the "regex" would have to cross a newline.

# The next character the code lexer has to look at. Braces are here only so that the `}` closing
# a `${…}` expression can be told from one inside a nested object literal.
_CODE_NEXT = re.compile(r"[\"'`/{}]")
# A string body: anything but its quote, a backslash or a newline, or an escape of anything.
_DQ_BODY = re.compile(r'(?:[^"\\\n]|\\[\s\S])*')
_SQ_BODY = re.compile(r"(?:[^'\\\n]|\\[\s\S])*")
# A template literal's next event: an escape, the `$` of a `${`, or the closing backtick.
_TPL_NEXT = re.compile(r"[\\$`]")
# A regex body up to (not including) its closing slash. A `/` inside `[…]` does not close it, an
# escaped one does not either, and a newline means this was never a regex.
_REGEX_BODY = re.compile(r"(?:[^/\\\[\n]|\\[^\n]|\[(?:[^\]\\\n]|\\[^\n])*\])*")
# After one of these a `/` begins a regex, not a division. `>` is here only as the tail of `=>`;
# on its own it closes a JSX tag, and `}` and `)` are left out on purpose: `{x} />` and `(a) / 2`
# are everywhere, `} /re/` and `) /re/` are nowhere.
_REGEX_AFTER_CHAR = set("(,=:[!&|?{;+-*%~^")
_REGEX_AFTER_WORD = {
    "return", "typeof", "case", "do", "else", "in", "of", "instanceof", "new", "delete", "void",
    "throw", "yield", "await",
}


def _regex_allowed(text: str, slash: int) -> bool:
    """Whether the `/` at `slash` can start a regex, read off the last significant character."""
    j = slash - 1
    while j >= 0 and text[j] in " \t\r\n":
        j -= 1
    if j < 0:
        return True
    char = text[j]
    if char == ">":
        return j > 0 and text[j - 1] == "="
    if char in _REGEX_AFTER_CHAR:
        return True
    if char.isalnum() or char in "_$":
        start = j
        while start >= 0 and (text[start].isalnum() or text[start] in "_$"):
            start -= 1
        return text[start + 1 : j + 1] in _REGEX_AFTER_WORD
    return False


def _template(text: str, start: int, found: list[tuple[str, str]]) -> int:
    """Read a template literal whose opening backtick sits just before `start`.

    Returns the index after the closing backtick. The body is kept raw, `${…}` and all: the
    prefix rule in `rendered()` reads it. The expressions inside are lexed as code, so a literal
    nested in one is found on its own.
    """
    pos = start
    while True:
        match = _TPL_NEXT.search(text, pos)
        if match is None:
            return len(text)
        at = match.start()
        char = match.group()
        if char == "\\":
            pos = at + 2
        elif char == "$":
            pos = _code(text, at + 2, found, nested=True) if text[at + 1 : at + 2] == "{" else at + 1
        else:
            found.append(("`", text[start:at]))
            return at + 1


def _code(text: str, pos: int, found: list[tuple[str, str]], nested: bool) -> int:
    """Lex code from `pos`, appending every string and template literal to `found`.

    Returns the index after the `}` that closes the enclosing `${` when `nested`, else the end
    of the text.
    """
    n = len(text)
    depth = 0
    while True:
        match = _CODE_NEXT.search(text, pos)
        if match is None:
            return n
        at = match.start()
        char = match.group()
        if char in "\"'":
            body = (_DQ_BODY if char == '"' else _SQ_BODY).match(text, at + 1)
            assert body is not None  # the body pattern matches the empty string
            end = body.end()
            if end < n and text[end] == char:
                found.append((char, body.group()))
                pos = end + 1
            else:
                pos = end  # unterminated at a newline: the line was not code, carry on after it
        elif char == "`":
            pos = _template(text, at + 1, found)
        elif char == "/":
            after = text[at + 1 : at + 2]
            if after == "/":
                newline = text.find("\n", at)
                pos = n if newline == -1 else newline
            elif after == "*":
                close = text.find("*/", at + 2)
                pos = n if close == -1 else close + 2
            elif _regex_allowed(text, at):
                body = _REGEX_BODY.match(text, at + 1)
                assert body is not None  # the body pattern matches the empty string
                pos = body.end() + 1 if body.end() < n and text[body.end()] == "/" else at + 1
            else:
                pos = at + 1
        elif char == "{":
            depth += 1
            pos = at + 1
        else:
            if nested and depth == 0:
                return at + 1
            depth -= 1
            pos = at + 1


def literals(text: str) -> list[tuple[str, str]]:
    """Every string and template literal in `text`, as (quote, raw body), in source order.

    A quote inside a comment or a regex literal is not a literal and does not pair with anything
    after it; a `${…}` inside a template is code, and a literal nested in it is found on its own.
    """
    found: list[tuple[str, str]] = []
    _code(text, 0, found, nested=False)
    return found


def flatten(node: object, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(node, dict):
        for key, value in node.items():
            out.update(flatten(value, f"{prefix}{key}."))
    else:
        out[prefix.rstrip(".")] = str(node)
    return out


def source_files() -> list[Path]:
    """Every `.ts`/`.tsx` under `frontend/src`, minus the dictionaries themselves."""
    files = []
    for path in sorted(SOURCES.rglob("*.ts*")):
        if path.suffix not in {".ts", ".tsx"}:
            continue
        parts = set(path.parts)
        if "node_modules" in parts or MESSAGES in path.parents:
            continue
        files.append(path)
    return files


def rendered(keys: list[str]) -> tuple[set[str], set[tuple[str, str]]]:
    """(keys a source file renders, the (head, tail) patterns an interpolation holds live).

    Every string literal is collected once per file and intersected with the dictionary, rather
    than searching the file once per key: the second shape is 425 files x 3.274 keys of substring
    search, and it took seven seconds in a gate that has nine for everything.
    """
    quoted: set[str] = set()
    patterns: set[tuple[str, str]] = set()
    wanted = set(keys)
    for path in source_files():
        if _TEST_FILE.search(path.name) or "test" in path.relative_to(SOURCES).parts[:1]:
            continue
        for quote, body in literals(path.read_text(encoding="utf-8", errors="replace")):
            quoted.add(body)
            if quote != "`":
                continue
            cut = body.find("${")
            if cut == -1:
                continue
            head = body[:cut]
            # The fixed text on both sides: `transactions.duplicatesField${x}` names keys that start
            # with `transactions.duplicatesField`, and `a.${x}.label` keys that also end in `.label`.
            # A head with no dot names no namespace at all, and holds nothing.
            if "." in head:
                patterns.add((head, body[body.rindex("}") + 1:]))
    return quoted & wanted, patterns


def _held(key: str, patterns: set[tuple[str, str]]) -> bool:
    """Whether an interpolated template's fixed head and tail can spell `key` (or its base)."""
    base = _VARIANT.sub("", key)
    return any(
        (key.startswith(head) or base.startswith(head)) and (key.endswith(tail) or base.endswith(tail))
        for head, tail in patterns
    )


def unrendered() -> tuple[list[str], set[tuple[str, str]], int]:
    """(the dead keys, the namespaces held live wholesale, how many keys en.json has)."""
    flat = flatten(json.loads(EN_JSON.read_text(encoding="utf-8")))
    keys = sorted(flat)
    quoted, prefixes = rendered(keys)

    dead = []
    for key in keys:
        base = _VARIANT.sub("", key)
        if key in quoted or base in quoted:
            continue
        if _held(key, prefixes):
            continue
        if key in KEPT:
            continue
        dead.append(key)
    return dead, prefixes, len(keys)


def namespaces(dead: list[str]) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for key in dead:
        head = key.split(".", 1)[0]
        counts[head] = counts.get(head, 0) + 1
    return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))


def probe() -> int:
    """Three assertions that fail if this script has stopped reading what it claims to read.

    A detector whose every verdict is "alive" passes silently and measures nothing, which is the
    failure this repo keeps finding. So: a key nobody could render must be reported dead, a key
    the sources quote must not be, and a plural variant must ride on its base.
    """
    flat = flatten(json.loads(EN_JSON.read_text(encoding="utf-8")))
    keys = sorted(flat)
    quoted, prefixes = rendered(keys)
    live = sorted(k for k in quoted if not _held(k, prefixes))
    if not live:
        print("[i18n-key-usage] PROBE FAILED — not one key was found quoted in any source file. "
              "The scan is reading nothing.", file=sys.stderr)
        return 1

    invented = "zzzNoSuchNamespace.noSuchKey"
    checks = [
        (invented not in quoted and not _held(invented, prefixes),
         f"a key nobody renders ({invented}) is reported dead"),
        (live[0] in quoted, f"a key the sources quote ({live[0]}) is reported alive"),
        (_VARIANT.sub("", f"{live[0]}_plural") in quoted,
         f"a plural variant rides on its base ({live[0]}_plural)"),
    ]
    for ok, sentence in checks:
        print(f"  {'OK  ' if ok else 'FAIL'}  {sentence}")
    if not all(ok for ok, _ in checks):
        return 1
    print(f"\n[i18n-key-usage] probe passed over {len(quoted)} quoted key(s) and "
          f"{len(prefixes)} interpolated pattern(s).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="every unrendered key")
    parser.add_argument("--namespaces", action="store_true", help="the count per namespace")
    parser.add_argument("--probe", action="store_true", help="assert the scan still reads")
    args = parser.parse_args()

    if args.probe:
        return probe()

    dead, prefixes, total = unrendered()

    if args.list:
        for key in dead:
            print(f"  {key}")
        print(f"\n{len(dead)} of {total} key(s) in en.json are rendered by nothing under "
              f"frontend/src.")
        return 0

    if args.namespaces:
        for head, count in namespaces(dead):
            print(f"  {head:<24} {count}")
        print(f"\n{len(dead)} of {total}, over {len(namespaces(dead))} namespace(s).")
        return 0

    reach = (
        f"{len(dead)} of {total} key(s) in en.json are rendered by nothing under frontend/src. "
        f"{len(prefixes)} interpolated template pattern(s) hold the keys they can spell live, "
        f"so this is a FLOOR, not a count. NOT measured: keys rendered from outside "
        f"frontend/src, and whether a rendered key sits on a screen a reader can reach."
    )

    if len(dead) > FLOOR:
        print(f"[i18n-key-usage] {reach}\n", file=sys.stderr)
        print(f"That is {len(dead) - FLOOR} more than the floor of {FLOOR}. A key added to "
              f"en.json that nothing renders is\nhand-written prose in 22 languages for a string "
              f"no reader can reach — `nl` by hand.\n\nEither wire it up, or say which key and "
              f"why. `--list` names them all.", file=sys.stderr)
        return 1

    if len(dead) < FLOOR:
        print(f"[i18n-key-usage] {reach}\n", file=sys.stderr)
        print(f"That is {FLOOR - len(dead)} FEWER than the floor of {FLOOR}, which is good news "
              f"and still a failure:\nlower FLOOR in this script to {len(dead)}. A floor left "
              f"stale is a gate that has stopped\nmeasuring — the same rule the coverage floors "
              f"carry (ADR-0008).", file=sys.stderr)
        return 1

    print(f"[i18n-key-usage] {reach}")
    print(f"At the floor of {FLOOR}. Deletion is a separate, deliberate pass — see #452.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
