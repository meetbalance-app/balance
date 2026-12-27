#!/usr/bin/env python3
"""What the help can COUNT, it generates; what it has to MEAN, a person writes.

WHY THIS EXISTS. Every gate around the help corpus checks that something *exists* — an error code,
a quoted string, a card, a glossary anchor. None of them can notice an omission. A prose table listing twelve widget types stays green forever after a
thirteenth is added, because nothing in the tree knows the table was supposed to be complete.

A generator cannot forget, because it reads the union type. That is the whole argument, and the
precedent is already in the tree: `docs/self-hosting/configuration.md` is 3,700 words of pure
reference generated out of `config.py` by `gen_env_example.py`, and `gen-help.mjs` reads it
without copying it.

So: three blocks in two help pages are written from the code that defines them. Each sits between

    <!-- generated: <id> -->
    ...
    <!-- /generated: <id> -->

and everything between those markers is replaced wholesale. Prose outside them is untouched.

THE ONE RULE THIS FILE OBEYS. Every extractor fails loudly when its source stops matching. A
generator that quietly emits an empty table when a regex goes stale is worse than the hand-written
table it replaced: the hand-written one at least still says something, while the empty one reads
as "there are none of these". Measured in this repo before: a filter whose every hit passes its own
test is a filter pointed at the wrong thing. So each `_extract_*` asserts a plausible floor on what
it found, and the gate goes red rather than shipping a blank.

WHAT THIS DELIBERATELY DOES NOT GENERATE. The seven-action copilot table in `copilot.md`, the
meaning of a Kruispost, why a credit card is a debt, what safe-to-spend leaves out. Those are not
enumerable and prose is the right tool. Roughly twenty such passages exist, and they are the ones
a person is actually needed for.

AND ONE THAT WAS TRIED AND REJECTED. The keyboard-shortcut table was going to be generated too —
the key list IS a literal array. But the hand-written table says where each key works, which for
several of them is not everywhere, and no array holds that. Generating it would have replaced good
prose with a flatter version of itself. The completeness guarantee is worth having without that
cost, so it moved to a gate: `scripts/check_help_shortcuts.py` asserts every advertised key is
described and every key that reaches nothing says so. The renderers below are still exported,
because that gate reads them.

Usage:
    python3 scripts/gen_help_tables.py            # rewrite the generated blocks in place
    python3 scripts/gen_help_tables.py --check    # fail if any checked-in block is stale
    python3 scripts/gen_help_tables.py --list     # every block, its page and its sources
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HELP = REPO / "docs" / "help"
FRONTEND = REPO / "frontend" / "src"
BACKEND = REPO / "backend" / "app"

#: A source that yields fewer rows than this has almost certainly changed shape rather than shrunk.
#: Better to stop the build than to publish a table that reads "there are none of these".
FLOORS = {
    "copilot-intents": 20,
    "copilot-tools": 8,
    "phone-settings": 10,
    "palette-shortcuts": 6,
}


class SourceDrift(RuntimeError):
    """An extractor no longer recognises its source. Never swallow this."""


def _count_word(n: int) -> str:
    """A small count as the word the sentence needs; larger counts stay digits."""
    words = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}
    return words.get(n, str(n))


def _read(path: Path) -> str:
    if not path.exists():
        raise SourceDrift(f"source has moved or gone: {path.relative_to(REPO)}")
    return path.read_text(encoding="utf-8")


def _floor(block_id: str, rows: list, what: str) -> list:
    minimum = FLOORS[block_id]
    if len(rows) < minimum:
        raise SourceDrift(
            f"{block_id}: found {len(rows)} {what}, expected at least {minimum}. "
            "The source changed shape — fix the extractor, do not lower the floor."
        )
    return rows


def _balanced(src: str, start: int, pair: str) -> tuple[str, int]:
    """The text inside the bracket at `start`, and the index just past its match."""
    opener, closer = pair
    if src[start] != opener:
        raise SourceDrift(f"expected {opener!r} at offset {start}")
    depth = 0
    for i in range(start, len(src)):
        if src[i] == opener:
            depth += 1
        elif src[i] == closer:
            depth -= 1
            if depth == 0:
                return src[start + 1 : i], i + 1
    raise SourceDrift(f"unbalanced {pair} — the source is not the shape this expects")


def _lookup(messages: dict, dotted: str) -> str:
    node: object = messages
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            raise SourceDrift(f"{dotted} is named by the code and missing from en.json")
        node = node[part]
    return str(node)


def _cell(text: str) -> str:
    """A pipe inside a cell ends the cell, and a newline ends the row."""
    return text.replace("|", "\\|").replace("\n", " ").strip()


# ── the copilot ───────────────────────────────────────────────────────────────


def _intent_gloss() -> dict[str, str]:
    """`INTENT_GLOSS` in schemas/assistant.py — a real dict literal, so parse it as one."""
    src = _read(BACKEND / "schemas" / "assistant.py")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if not isinstance(node, ast.AnnAssign | ast.Assign):
            continue
        targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
        names = [t.id for t in targets if isinstance(t, ast.Name)]
        if "INTENT_GLOSS" not in names or node.value is None:
            continue
        value = ast.literal_eval(node.value)
        if not isinstance(value, dict):
            raise SourceDrift("INTENT_GLOSS is no longer a dict literal")
        return value
    raise SourceDrift("INTENT_GLOSS not found in backend/app/schemas/assistant.py")


def _intents() -> tuple[str, ...]:
    src = _read(BACKEND / "schemas" / "assistant.py")
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "INTENTS" for t in node.targets
        ):
            return tuple(ast.literal_eval(node.value))
    raise SourceDrift("INTENTS not found in backend/app/schemas/assistant.py")


def render_copilot_intents() -> str:
    """Every question shape the copilot can answer, with the gloss the model itself is given."""
    gloss = _intent_gloss()
    intents = _intents()
    missing = [i for i in intents if i not in gloss]
    if missing:
        raise SourceDrift(f"INTENTS without a gloss: {missing}")
    rows = _floor("copilot-intents", list(intents), "intents")

    out = [
        f"There are **{len(rows)}** of them. Each is a shape of question rather than a phrasing, so",
        "the words you use do not have to match.",
        "",
        "| Question shape | What it answers |",
        "|---|---|",
    ]
    for intent in rows:
        text = gloss[intent]
        needs_entity = "(entity=" in text
        text = re.sub(r"\s*\(entity=[^)]*\)", "", text).strip()
        if needs_entity:
            text += " — you have to name the one you mean"
        out.append(f"| `{intent}` | {_cell(text)} |")
    return "\n".join(out)


def render_copilot_tools() -> str:
    """The read tools, taken from the DISPATCH rather than from the menu the model is shown.

    Those two disagree: the menu omits two tools the dispatch will happily run. The dispatch is
    what decides, so the dispatch is what this reads.
    """
    src = _read(BACKEND / "services" / "assistant_agent.py")
    tools = re.findall(r'data\.get\("tool"\)\s*==\s*"([a-z_]+)"', src)
    seen: list[str] = []
    for tool in tools:
        if tool not in seen:
            seen.append(tool)
    rows = _floor("copilot-tools", seen, "read tools")

    gated = "transactions" in rows
    out = [
        f"Behind the answer sit **{len(rows)}** read tools. The copilot chooses one, Balance runs it",
        "on this machine, and only the result is phrased.",
        "",
        "| Tool | What it reads |",
        "|---|---|",
    ]
    known = {
        "query": "a single figure for a period — the workhorse behind most answers",
        "transactions": "a capped sample of individual rows, never a complete list",
        "affordability": "whether a named amount fits, and what it would leave",
        "compare": "one figure against another period",
        "holdings": "what you own, priced",
        "recurring": "the charges Balance believes repeat",
        "explain": "why a figure is what it is",
        "category_variation": "which categories move most from month to month",
        "breakdown": "a period split by category",
        "insights": "what Balance noticed without being asked",
        "chart": "a series over time rather than one number",
    }
    for tool in rows:
        note = known.get(tool, "")
        if not note:
            raise SourceDrift(
                f"new read tool {tool!r} has no description here — add one rather than shipping a blank cell"
            )
        if tool == "transactions":
            note += " — this one is behind the individual-transactions switch"
        out.append(f"| `{tool}` | {_cell(note)} |")
    if not gated:
        raise SourceDrift("the `transactions` tool is gone; the privacy sentence above it is now wrong")
    return "\n".join(out)


# ── the phone shell ───────────────────────────────────────────────────────────

#: Where a topic with `offeredOnly` is offered, in words: `simplefinOffered` says yes on the route
#: of `SIMPLEFIN_COUNTRIES` (`backend/app/core/region.py`). A value with no words here is drift.
_OFFERED_IN = {"simplefin": "the US and Canada"}


def _settings_topics() -> dict[str, str | None]:
    """Each topic of the settings register, and the one bank route it is offered on, if any."""
    src = _read(FRONTEND / "components" / "settings" / "registry.ts")
    start = src.find("const SETTINGS_TOPICS = [")
    if start < 0:
        raise SourceDrift("SETTINGS_TOPICS in registry.ts no longer matches")
    body, _ = _balanced(src, src.index("[", start), "[]")
    topics: dict[str, str | None] = {}
    at = body.find("{")
    while at >= 0:
        entry, end = _balanced(body, at, "{}")
        topic = re.search(r'^\s*id:\s*"([\w-]+)"', entry, re.MULTILINE)
        if not topic:
            raise SourceDrift("an entry of SETTINGS_TOPICS in registry.ts has no id")
        only = re.search(r'\bofferedOnly:\s*"(\w+)"', entry)
        topics[topic.group(1)] = only.group(1) if only else None
        at = body.find("{", end)
    _floor("phone-settings", list(topics), "settings topics")
    return topics


def render_phone_settings() -> str:
    """Every destination the phone's Settings can reach, and which are still placeholders."""
    settings = _read(FRONTEND / "components" / "mobile" / "screens" / "mobile-settings.tsx")

    block = re.search(r"type View =\s*((?:\s*\|\s*\"[a-z]+\")+)\s*;", settings)
    if not block:
        raise SourceDrift("the `View` union in mobile-settings.tsx no longer matches")
    views = re.findall(r'"([a-z]+)"', block.group(1))
    views = _floor("phone-settings", views, "settings destinations")

    # The switch names the REAL screens case by case and sweeps everything else into
    # `default: <Generic view={view} />` — so a stub is a destination the switch never names.
    # Reading it the other way round (looking for `case "x": return <Generic`) matches nothing and
    # would have reported all fourteen as working screens.
    named = dict(re.findall(r'case "([a-z]+)":\s*return <([A-Za-z]+)', settings))
    if not named:
        raise SourceDrift("the Detail() switch in mobile-settings.tsx no longer parses")
    if "Generic" not in settings.split("default:")[-1][:80]:
        raise SourceDrift("the Detail() switch no longer falls back to <Generic> — stubs cannot be counted")
    stubs = {v for v in views if v not in named and v != "hub"}

    shell = _read(FRONTEND / "components" / "mobile" / "mobile-shell.tsx")
    tabs_block = re.search(r"const TABS = \[(.*?)\]\s*as const;", shell, re.DOTALL)
    if not tabs_block:
        raise SourceDrift("the TABS array in mobile-shell.tsx no longer matches")
    tab_labels = re.findall(r'label:\s*"([^"]+)"', tabs_block.group(1))
    if len(tab_labels) < 3:
        raise SourceDrift(f"TABS parsed to {len(tab_labels)} tab(s) — the row shape changed")
    messages = json.loads(_read(FRONTEND / "lib" / "i18n" / "messages" / "en.json"))
    tabs = [_lookup(messages, key) for key in tab_labels]

    labels = {
        "hub": "the list itself",
        "enable": "the bank connection",
        # The US and Canada's bank link (#1932); its row stands only where the route offers it.
        "simplefin": "SimpleFIN Bridge",
        "banks": "your linked banks",
        "sync": "syncing",
        "salary": "your salary cycle",
        "manual": "accounts you keep by hand",
        "cats": "categories",
        "rules": "rules",
        "env": "envelope budgets",
        "merchants": "merchant names",
        "engine": "the categorization engine",
        # Not "notifications": the row reads Notification channels since #1905, and on a larger
        # screen Notifications is the event grid, a page the phone does not have.
        "notif": "notification channels",
        "applock": "app lock",
        # The phone's Assistant row ("AI memory" before #1905) is the copilot's memory (its line
        # reads "What the assistant remembers"), not what the categorisation engine learned.
        "memory": "what the assistant remembers",
        "region": "your country",
        "system": "this machine",
        "external": "outside services",
        # The phone's devices and sessions (#1377), which the desktop reaches from the account menu.
        "sessions": "sessions",
    }
    # A SCREEN WITH NO WORDS STOPS THE BLOCK. The lookup below used to fall back to the id, and the
    # help printed `applock` mid-sentence for as long as the map lacked it (#1315). A destination
    # this map cannot name is the source changing shape, like every other drift in this file.
    unnamed = [v for v in views if v not in labels]
    if unnamed:
        raise SourceDrift(
            f"phone-settings: no words for {', '.join(unnamed)} in the label map — add them"
        )
    real = [v for v in views if v not in stubs and v != "hub"]
    stubbed = [v for v in views if v in stubs]

    # A ROW THE HUB LEAVES OUT where its topic is not offered (#1932) is counted as the hub counts
    # it: by the topic each view opens (`VIEW_TOPIC`) and that topic's `offeredOnly`.
    view_topic = re.search(r"const VIEW_TOPIC\b[^=]*=\s*\{(.*?)\};", settings, re.DOTALL)
    opens = dict(re.findall(r'(\w+): "([\w-]+)"', view_topic.group(1))) if view_topic else {}
    if not opens or "isTopicOffered(" not in settings:
        raise SourceDrift("VIEW_TOPIC or its isTopicOffered filter in mobile-settings.tsx no longer reads")
    topics = _settings_topics()
    if lacking := set(opens.values()) - set(topics):
        raise SourceDrift(f"VIEW_TOPIC names topics the settings register lacks: {sorted(lacking)}")
    route = {v: topics[opens[v]] for v in views if v in opens and topics[opens[v]]}
    if working := [v for v in real if v in route]:
        raise SourceDrift(f"working screens offered on one route only, which this block cannot word: {working}")
    if unworded := set(route.values()) - set(_OFFERED_IN):
        raise SourceDrift(f"no words for where {sorted(unworded)} is offered: add them to _OFFERED_IN")
    filtered = [v for v in stubbed if v in route]

    def named(views: list[str]) -> str:
        words = [_cell(labels[v]) for v in views]
        return ", ".join(words[:-1]) + f" and {words[-1]}" if len(words) > 1 else words[0]

    out = [
        # The COUNT is read off the shell too: it said "four" for a month after the Reports tab
        # left the phone (the owner's decision of 13 September, #644), because the word was typed.
        f"The phone draws its own {_count_word(len(tabs))} tabs — "
        f"{', '.join(f'**{t}**' for t in tabs)} — and its own",
        "Settings behind the last of them.",
        "",
        f"**{len(real)} of those settings screens do their own work:** {named(real)}.",
    ]
    if stubbed:
        out += [
            "",
            f"**{len(stubbed)} are a title and a sentence only** — {named(stubbed)}. They name the",
            "setting and send you to a larger screen to change it.",
        ]
    for where in sorted({route[v] for v in filtered}):
        here = [v for v in filtered if route[v] == where]
        out[-1] += (
            f" Outside {_OFFERED_IN[where]}, {len(stubbed) - len(here)}: {named(here)} "
            f"{'is' if len(here) == 1 else 'are'} offered only there."
        )
    return "\n".join(out)


# ── the command palette and the keys ──────────────────────────────────────────

#: The overlay advertises a key the way a reader types it; the hook branches on the event's own
#: name. Neither is wrong, and nothing in the tree joins them — so the join lives here, and an
#: unmapped key is a hard failure rather than a row quietly dropped from the table.
_KEY_ALIASES = {
    "⌘K": ["k"],
    "Esc": ["Escape"],
    "? / h": ["?", "h"],
    "← / →": ["ArrowLeft", "ArrowRight"],
    "g s": ["g", "s"],
}


def _shortcut_rows() -> list[tuple[str, str]]:
    src = _read(FRONTEND / "components" / "ui" / "keyboard-shortcuts-overlay.tsx")
    block = re.search(r"const SHORTCUTS = \[(.*?)\]\s*as const;", src, re.DOTALL)
    if not block:
        raise SourceDrift("the SHORTCUTS array in keyboard-shortcuts-overlay.tsx no longer matches")
    rows = re.findall(r'\{\s*key:\s*"([^"]+)",\s*i18nKey:\s*"([^"]+)"\s*\}', block.group(1))
    return _floor("palette-shortcuts", rows, "advertised shortcuts")


def _hook_branches() -> dict[str, str | None]:
    """key literal → the `kb:` event it dispatches, or None when it acts on the spot."""
    src = _read(FRONTEND / "hooks" / "use-keyboard-shortcuts.ts")
    branches: dict[str, str | None] = {}
    # A guard can nest parens — `if ((e.metaKey || e.ctrlKey) && (e.key === "k" || …))` — so the
    # condition has to be scanned balanced. A `[^)]*` version silently skipped that one, which is
    # the failure this file exists to make impossible: it would have dropped ⌘K from the table.
    for match in re.finditer(r"\bif \(", src):
        cond, end = _balanced(src, match.end() - 1, "()")
        if "e.key ===" not in cond:
            continue
        keys = re.findall(r'e\.key === "([^"]+)"', cond)
        brace = src.find("{", end)
        if brace == -1:
            continue
        body, _ = _balanced(src, brace, "{}")
        found = re.findall(r'"(kb:[A-Za-z]+)"', body)
        for key in keys:
            branches.setdefault(key, found[0] if found else None)
    if len(branches) < 6:
        raise SourceDrift("use-keyboard-shortcuts.ts no longer parses into key branches")
    return branches


def _kb_listeners() -> set[str]:
    listened: set[str] = set()
    for path in FRONTEND.rglob("*.ts*"):
        if ".test." in path.name:
            continue
        listened.update(re.findall(r'addEventListener\(\s*"(kb:[A-Za-z]+)"', path.read_text(encoding="utf-8")))
    if not listened:
        raise SourceDrift("no kb: listeners found anywhere — the extractor is looking in the wrong place")
    return listened


def render_palette_shortcuts() -> str:
    """The advertised keys and whether each reaches anything — kept for `check_help_shortcuts.py`.

    A key is advertised in one file, handled in a second and answered in a third. Nothing in the
    tree joins those, so a key can be published, handled, and still do nothing at all because the
    event it fires has no listener. That is issue #466, and it was found by hand. This column
    finds the next one by itself.
    """
    rows = _shortcut_rows()
    branches = _hook_branches()
    listened = _kb_listeners()
    messages = json.loads(_read(FRONTEND / "lib" / "i18n" / "messages" / "en.json"))

    out = ["| Key | What it does |", "|---|---|"]
    dead: list[str] = []
    for display, i18n_key in rows:
        keys = _KEY_ALIASES.get(display, [display])
        unknown = [k for k in keys if k not in branches]
        if unknown:
            raise SourceDrift(
                f"the overlay advertises {display!r} and the hook has no branch for {unknown} — "
                "either the key was removed or _KEY_ALIASES needs the new spelling"
            )
        events = {branches[k] for k in keys if branches[k]}
        orphans = sorted(e for e in events if e not in listened)
        text = _cell(_lookup(messages, i18n_key))
        if orphans:
            dead.append(display)
            text += " — advertised, but nothing happens"
        out.append(f"| **{_cell(display)}** | {text} |")

    if dead:
        out += [
            "",
            f"The {', '.join(f'**{d}**' for d in dead)} row is advertised and reaches nothing: the key is",
            "caught, it fires its event, and no screen is listening for it. Nothing breaks — nothing",
            "happens.",
        ]
    return "\n".join(out)


# ── the registry ──────────────────────────────────────────────────────────────

BLOCKS: list[tuple[str, str, Callable[[], str], str]] = [
    ("copilot-intents", "copilot.md", render_copilot_intents, "backend/app/schemas/assistant.py"),
    ("copilot-tools", "copilot.md", render_copilot_tools, "backend/app/services/assistant_agent.py"),
    (
        "phone-settings",
        "what-balance-does.md",
        render_phone_settings,
        "frontend/src/components/mobile/screens/mobile-settings.tsx + mobile-shell.tsx + settings/registry.ts",
    ),
]


def _delims(block_id: str) -> tuple[str, str]:
    return f"<!-- generated: {block_id} -->", f"<!-- /generated: {block_id} -->"


def apply_block(page_text: str, block_id: str, body: str) -> str:
    open_tag, close_tag = _delims(block_id)
    # `.*?` rather than `\n.*?\n`: a freshly placed pair sits on two adjacent lines with nothing
    # between them yet, and the first run has to be able to fill it.
    pattern = re.compile(re.escape(open_tag) + r".*?" + re.escape(close_tag), re.DOTALL)
    replacement = f"{open_tag}\n{body}\n{close_tag}"
    if not pattern.search(page_text):
        raise SourceDrift(
            f"{block_id}: the page has no `{open_tag}` … `{close_tag}` pair. "
            "Add the markers where the table belongs — this script fills them, it does not place them."
        )
    return pattern.sub(lambda _: replacement, page_text, count=1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if any block is stale")
    parser.add_argument("--list", action="store_true", help="every block, its page and its sources")
    args = parser.parse_args()

    if args.list:
        for block_id, page, _, sources in BLOCKS:
            print(f"{block_id:20} docs/help/{page:34} ← {sources}")
        return 0

    stale: list[str] = []
    try:
        for block_id, page, render, _ in BLOCKS:
            path = HELP / page
            before = _read(path)
            after = apply_block(before, block_id, render())
            if before == after:
                continue
            if args.check:
                stale.append(f"docs/help/{page} → {block_id}")
            else:
                path.write_text(after, encoding="utf-8")
                print(f"[help-tables] rewrote {block_id} in docs/help/{page}")
    except SourceDrift as exc:
        print(f"[help-tables] SOURCE DRIFT — {exc}", file=sys.stderr)
        print(
            "[help-tables] A generated table is only worth having if it stops when it stops "
            "understanding its source. Fix the extractor.",
            file=sys.stderr,
        )
        return 1

    if stale:
        print("[help-tables] generated block(s) out of date — run scripts/gen_help_tables.py:", file=sys.stderr)
        for item in stale:
            print(f"  {item}", file=sys.stderr)
        return 1

    verb = "match their sources" if args.check else "written"
    print(f"[help-tables] {len(BLOCKS)} generated block(s) {verb}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
