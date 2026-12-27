#!/usr/bin/env python3
"""Every link into the settings names a topic that exists — and lands on it.

WHAT THIS IS FOR. Settings became twenty routed topics on 17 September 2026 (ADR-0022), and the
old single page kept a redirect for `/settings#<anchor>`. The owner asked on the 19th whether
every reference into the settings still worked. Measured in a browser on the review instance,
before this gate: `/settings?rule_pattern=…#rules-section` — the way from a transaction to "make
a categorisation rule" — landed on `/settings/enable-banking` with the query dropped and the form
shut; `/settings#accounts` and `/settings?tab=accounts` landed there too, by fallback rather than
by intent. A link that lands on the default topic looks as if it worked.

WHAT IT CHECKS, by reading the source tree — no browser, no server:

    /settings/<topic>[?…]      <topic> is an id in `components/settings/registry.ts`
    /settings#<anchor>[?…]     <anchor> is a topic id or a legacy anchor the redirect resolves
    /settings?tab=…            refused — nothing reads `tab` any more
    /settings, /settings/      the index, which redirects to the default topic: allowed

over every `.ts`/`.tsx` file under `frontend/src` except tests, and over the help corpus
(`docs/help/*.md`), where a link into the settings is written as `/settings/<topic>`.

WHAT IT DOES NOT CHECK: a link built from pieces at runtime (`/settings/${x}`), which it cannot
see and lists as such; whether the topic a link names is the RIGHT one — `#accounts` resolving to
Enable Banking is a mapping somebody chose, and the gate only asks that somebody chose it.

Usage:
    python3 scripts/check_settings_links.py           # verify
    python3 scripts/check_settings_links.py --list    # every reference and where it lands
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "frontend" / "src" / "components" / "settings" / "registry.ts"
FRONTEND = ROOT / "frontend" / "src"
HELP = ROOT / "docs" / "help"

# A settings reference inside a string literal or a template literal: `/settings` followed by
# nothing, a slash, a hash or a query, up to the closing quote/backtick or whitespace.
REF = re.compile(r"""(?<![\w./-])/settings(?P<rest>[/#?][^\s"'`)]*)?(?=[\s"'`)]|$)""")


def topic_ids() -> set[str]:
    src = REGISTRY.read_text(encoding="utf-8")
    return set(re.findall(r'^\s+id:\s*"([a-z-]+)",\s*$', src, re.MULTILINE))


def legacy_anchors() -> set[str]:
    src = REGISTRY.read_text(encoding="utf-8")
    block = re.search(r"LEGACY_ANCHOR_TO_TOPIC[^{]*\{(.*?)\n\};", src, re.DOTALL)
    if not block:
        return set()
    return set(re.findall(r'^\s+"?([a-z-]+)"?:\s*"[a-z-]+",', block.group(1), re.MULTILINE))


def files() -> list[Path]:
    out: list[Path] = []
    for p in FRONTEND.rglob("*.ts*"):
        name = p.name
        if ".test." in name or name.endswith(".d.ts") or "/i18n/messages/" in str(p):
            continue
        out.append(p)
    out.extend(sorted(HELP.glob("*.md")))
    return sorted(out)


def check() -> int:
    topics = topic_ids()
    legacy = legacy_anchors()
    problems: list[str] = []
    seen: list[str] = []
    dynamic: list[str] = []
    for path in files():
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(ROOT)
        for m in REF.finditer(text):
            rest = m.group("rest") or ""
            line = text.count("\n", 0, m.start()) + 1
            where = f"{rel}:{line}"
            ref = "/settings" + rest
            if "<" in rest or ">" in rest:
                continue  # prose — `/settings#<anchor>` in a docstring
            if "${" in rest:
                dynamic.append(f"{where}  {ref}")
                # A template literal can still end in a hash: `/settings?x=${y}#rules-section`.
                tail = text[m.end() : m.end() + 400].split("`", 1)[0]
                hashed = re.search(r"#([a-z][a-z-]*)$", (rest + tail).strip())
                if hashed and hashed.group(1) not in topics and hashed.group(1) not in legacy:
                    problems.append(
                        f"{where}  {ref}… — ends in `#{hashed.group(1)}`, which is neither a"
                        " topic nor a legacy anchor"
                    )
                continue
            seen.append(f"{where}  {ref}")
            if rest in ("", "/"):
                continue
            path_part = rest.split("#", 1)[0].split("?", 1)[0]
            query = ""
            if "?" in rest:
                query = rest.split("?", 1)[1].split("#", 1)[0]
            anchor = rest.split("#", 1)[1] if "#" in rest else ""
            if re.search(r"(^|&)tab=", query):
                problems.append(f"{where}  {ref} — `?tab=` names a tab that no longer exists")
                continue
            if path_part.startswith("/"):
                topic = path_part[1:].split("/", 1)[0]
                if topic == "[topic]":
                    continue
                if topic and topic not in topics:
                    problems.append(f"{where}  {ref} — no settings topic `{topic}`")
                    continue
            if anchor:
                if anchor in topics or anchor in legacy:
                    continue
                problems.append(
                    f"{where}  {ref} — `#{anchor}` is neither a topic nor a legacy anchor the "
                    "redirect resolves: it lands on the default topic"
                )
    if "--list" in sys.argv:
        for s in seen:
            print(s)
        for d in dynamic:
            print(f"{d}  (built at runtime — not checked)")
    if problems:
        print(f"[settings-links] {len(problems)} reference(s) into the settings do not land where they point:")
        for p in problems:
            print(f"  - {p}")
        print(
            "\nName the topic: `/settings/<id>` with `<id>` from components/settings/registry.ts. A"
            " legacy `#anchor` must be in LEGACY_ANCHOR_TO_TOPIC there, or the index redirect sends"
            " the reader to the default topic and drops the query on the way."
        )
        return 1
    print(
        f"[settings-links] OK — {len(seen)} reference(s) into the settings, every one on a topic"
        f" that exists; {len(dynamic)} built at runtime and not checked. NOT measured: whether the"
        " topic a link names is the right one."
    )
    return 0


if __name__ == "__main__":
    sys.exit(check())
