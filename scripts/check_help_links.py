#!/usr/bin/env python3
"""Every way into the help from the app lands on a page that exists, at a heading that exists.

WHAT THIS IS FOR. `HelpLink` asserts its page id at render time — in development only, and only
the page: a `section` that names no heading lands the reader silently at the top of a long
article, and `/help?p=nonsense` renders the index, which looks as if it worked. The owner asked on
19 September 2026 whether every help link in Balance still worked, pointed at the right help, and
had help behind it. This is the half a gate can answer: EXISTENCE, of the page and of the anchor,
read from the generated corpus (`frontend/src/lib/help/content.json`, which `gen-help.mjs --check`
keeps equal to `docs/help`).

WHAT IT READS:

    <HelpLink page="…" section="…" />        every literal call site under frontend/src
    SETTINGS_TOPIC_HELP                       the twenty settings topics' pairs (registry.ts)
    KNOWN_LIMITS                              the caveats' page/section (known-limits.ts)
    `/help?p=<page>#<anchor>` literals        anywhere under frontend/src

Links between help pages (`page.md#anchor`) are checked by `gen-help.mjs` itself; error codes by
`check_help_ids.py`; the anchors settings surfaces must carry by `check_help_surfaces.py`. This
gate is the fourth direction: from the app INTO the corpus.

A TRANSLATED PAGE IS THE SAME DESTINATION (#496). `/help?p=errors#sync-provider-error` opens the
German `errors` for a German reader, so every anchor an English page has must be on its
translation, or the link lands at the top of it. A heading's id comes from its words and German
words slug into other ids, so a translated heading keeps its English id as `{#id}`. This gate reads
each overlay `gen-help.mjs` writes beside the corpus (`content.<locale>.json`) and fails on an id
the translation lacks, and on one its English page does not have.

WHAT IT DOES NOT CHECK: whether the page a link names is the RIGHT page, and a target built from
pieces at runtime (`/help?p=${x}`), which it cannot see and lists as such.

Usage:
    python3 scripts/check_help_links.py           # verify
    python3 scripts/check_help_links.py --list    # every link and where it lands
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend" / "src"
CONTENT = FRONTEND / "lib" / "help" / "content.json"
REGISTRY = FRONTEND / "components" / "settings" / "registry.ts"
KNOWN_LIMITS = FRONTEND / "components" / "dashboard" / "known-limits.ts"

HELP_LINK = re.compile(r"<HelpLink\b(?P<attrs>[^>]*?)/?>", re.DOTALL)
ATTR = re.compile(r'\b(page|section)="([^"]*)"')
PAIR = re.compile(r'page:\s*"(?P<page>[a-z0-9-]+)"(?:\s*,\s*section:\s*"(?P<section>[a-z0-9-]+)")?')
LITERAL = re.compile(r"/help\?p=(?P<page>[A-Za-z0-9_$\{\}-]+)(?:#(?P<anchor>[A-Za-z0-9_$\{\}-]+))?")


def corpus() -> dict[str, set[str]]:
    data = json.loads(CONTENT.read_text(encoding="utf-8"))
    return {page["id"]: {h["id"] for h in page.get("headings", [])} for page in data["pages"]}


def translation_problems(pages: dict[str, set[str]]) -> tuple[int, list[str]]:
    """(translated pages read, problems): each translation carries exactly its English page's ids.

    Read from the overlays `gen-help.mjs` writes beside `content.json`, one per language, which
    `gen-help.mjs --check` keeps equal to `docs/help/<locale>/`.
    """
    read = 0
    problems: list[str] = []
    for overlay in sorted(CONTENT.parent.glob("content.*.json")):
        data = json.loads(overlay.read_text(encoding="utf-8"))
        for page in data["pages"]:
            read += 1
            where = f"docs/help/{data['locale']}/{page['id']}.md"
            english = pages.get(page["id"], set())
            ids = {h["id"] for h in page.get("headings", [])}
            for anchor in sorted(english - ids):
                problems.append(
                    f"{where}  lacks #{anchor}, which docs/help/{page['id']}.md has"
                    " — a link to it would land at the top of the page"
                )
            for anchor in sorted(ids - english):
                problems.append(
                    f"{where}  has #{anchor}, which docs/help/{page['id']}.md does not"
                    " — give the translated heading its English id as {#id}"
                )
    return read, problems


def source_files() -> list[Path]:
    return sorted(
        p
        for p in FRONTEND.rglob("*.ts*")
        if ".test." not in p.name and not p.name.endswith(".d.ts") and "/help/content.json" not in str(p)
    )


def check() -> int:
    pages = corpus()
    found: list[tuple[str, str, str | None]] = []  # (where, page, anchor)
    dynamic: list[str] = []
    for path in source_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = str(path.relative_to(ROOT))
        for m in HELP_LINK.finditer(text):
            attrs = dict(ATTR.findall(m.group("attrs")))
            if "page" not in attrs:
                continue  # `page={…}` — an expression, checked where the value is defined
            line = text.count("\n", 0, m.start()) + 1
            found.append((f"{rel}:{line}", attrs["page"], attrs.get("section")))
        for m in LITERAL.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            line_text = text[text.rfind("\n", 0, m.start()) + 1 : m.start()].lstrip()
            if line_text.startswith(("*", "//", "/*")):
                continue  # prose in a comment, such as help-link.tsx's own example of a bad id
            page, anchor = m.group("page"), m.group("anchor")
            if "$" in page or (anchor and "$" in anchor) or "<" in page:
                dynamic.append(f"{rel}:{line}  /help?p={page}" + (f"#{anchor}" if anchor else ""))
                continue
            found.append((f"{rel}:{line}", page, anchor))
    for table in (REGISTRY, KNOWN_LIMITS):
        text = table.read_text(encoding="utf-8")
        rel = str(table.relative_to(ROOT))
        for m in PAIR.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            found.append((f"{rel}:{line}", m.group("page"), m.group("section")))

    problems: list[str] = []
    for where, page, anchor in found:
        if page not in pages:
            problems.append(f"{where}  /help?p={page} — no help page `{page}`")
        elif anchor and anchor not in pages[page]:
            problems.append(f"{where}  /help?p={page}#{anchor} — `{page}` has no heading `{anchor}`")
    translated, drifted = translation_problems(pages)
    problems.extend(drifted)
    if "--list" in sys.argv:
        for where, page, anchor in found:
            print(f"{where}  /help?p={page}" + (f"#{anchor}" if anchor else ""))
        for d in dynamic:
            print(f"{d}  (built at runtime — not checked)")
    if problems:
        print(f"[help-links] {len(problems)} link(s) into the help land nowhere:")
        for p in problems:
            print(f"  - {p}")
        print(
            "\nA page is docs/help/<page>.md; a section is a heading on it — an explicit `{#id}` or the"
            " slug gen-help makes. Write the section, or point at one that exists. A translated page"
            " keeps its English page's ids, each written as `{#id}` on the translated heading."
        )
        return 1
    print(
        f"[help-links] OK — {len(found)} link(s) into the help, every page and heading present;"
        f" {translated} translated page(s) carry every anchor of their English page;"
        f" {len(dynamic)} built at runtime and not checked. NOT measured: whether a link names the"
        " right page, and whether the page is any good."
    )
    return 0


if __name__ == "__main__":
    sys.exit(check())
