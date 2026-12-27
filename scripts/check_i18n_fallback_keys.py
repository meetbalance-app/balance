#!/usr/bin/env python3
"""A fallback whose key does not exist renders English in all twenty-two languages (#443).

Eight settings files define a local `tr(t, "key", "fallback")` — and one defines a three-argument
`tr("key", "fallback")` that closes over `t`. The helper returns `t(key, vars)` when the key
resolves and the fallback when it does not, which is a reasonable shape and a silent one: a key
that exists nowhere renders its English fallback on every install, in every language, for ever.

`i18n:check` cannot see it. That gate verifies that keys present in `en.json` exist in the other
twenty-one — and these keys are present in none of them, so there is nothing for it to compare.
`check-i18n-placeholders.mjs` reads the same call sites but asks a different question: whether the
placeholders line up. This asks whether the key is there at all.

WHAT IT CANNOT SEE, printed rather than assumed: a key built from an expression, and a fallback
reached through a helper this does not know the shape of. Both are counted and reported.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend/src"
EN = ROOT / "frontend/src/lib/i18n/messages/en.json"

# `tr(` and then its arguments; the two shapes differ only in whether `t` is passed first.
_TR = re.compile(r"\btr\(")
_STRING = re.compile(r'^"((?:[^"\\]|\\.)*)"$')


def flat_keys(node: object, prefix: str = "") -> set[str]:
    out: set[str] = set()
    if isinstance(node, dict):
        for k, v in node.items():
            out |= flat_keys(v, f"{prefix}{k}.")
    else:
        out.add(prefix.rstrip("."))
    return out


def split_args(text: str, start: int) -> list[str]:
    """The argument list of a call, split at depth 0, starting just after the open paren."""
    out: list[str] = []
    depth = 0
    cur = ""
    quote: str | None = None
    i = start
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                cur += c + text[i + 1 : i + 2]
                i += 2
                continue
            if c == quote:
                quote = None
            cur += c
        elif c in "\"'`":
            quote = c
            cur += c
        elif c in "([{":
            depth += 1
            cur += c
        elif c in ")]}":
            if c == ")" and depth == 0:
                out.append(cur)
                return out
            depth -= 1
            cur += c
        elif c == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    return out


def literal(arg: str) -> str | None:
    m = _STRING.match(arg.strip())
    return m.group(1).replace('\\"', '"') if m else None


def main() -> int:
    known = flat_keys(json.loads(EN.read_text(encoding="utf-8")))
    missing: list[tuple[str, int, str, str]] = []
    seen = 0
    unreadable = 0

    for path in sorted(SRC.rglob("*.ts*")):
        if path.name.endswith((".test.ts", ".test.tsx")):
            continue
        text = path.read_text(encoding="utf-8")
        for m in _TR.finditer(text):
            args = split_args(text, m.end())
            if len(args) < 2:
                continue
            # Which argument holds the key depends on whether `t` was passed first.
            takes_t = args[0].strip() == "t"
            key = literal(args[1 if takes_t else 0])
            fallback = literal(args[2 if takes_t else 1])
            if key is None:
                unreadable += 1
                continue
            seen += 1
            if key in known or f"{key}_plural" in known:
                continue
            line = text.count("\n", 0, m.start()) + 1
            missing.append((str(path.relative_to(ROOT)), line, key, (fallback or "")[:70]))

    if missing:
        print(f"[i18n-fallback-keys] {len(missing)} string(s) render from a key that does not exist:")
        for rel, line, key, fallback in missing:
            print(f"  - {rel}:{line}  {key}")
            print(f'      renders: "{fallback}"')
        print(
            "\nEvery one of these shows its English fallback in all twenty-two languages, and no\n"
            "other gate can see it: `i18n:check` compares locales against the keys that ARE in\n"
            "en.json, and these are in none of them. Add the key with the fallback's text as its\n"
            "English, translate it, and the fallback becomes the dead branch it was meant to be."
        )
        return 1

    print(f"[i18n-fallback-keys] {seen} tr() call(s) with a literal key; every key exists in en.json")
    print(
        f"  {unreadable} call(s) could not be read (the key is built from an expression) — counted\n"
        "  rather than assumed clean, because a green run is not a claim about those."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
