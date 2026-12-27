#!/usr/bin/env python3
"""A `t("key")` whose key exists in no locale renders the KEY — "common.back" on a button.

WHY. The counterparty page shipped on 21 September 2026 asking for `common.back`, a key nobody had
written. Every locale gate was green: `i18n:check` compares the 21 locales against the keys that
ARE in `en.json`; `check_i18n_key_usage.py` asks whether every key in `en.json` is rendered;
`check_i18n_fallback_keys.py` reads `tr(t, "key", "fallback")` and nothing else. None of them read
a plain `t("…")` against the dictionary, so the owner read "common.back" on :3010, in the head's
one control, on the page's first morning.

WHAT IT READS. Every `t(`, `tr(` and `messageOf(` call under `frontend/src` whose key argument is a
string literal — or a one-level ternary between two literals, `t(x ? "a" : "b")`, which is the
shape half the conditional labels take. A key exists when `en.json` has it, or has a plural or
ordinal variant of it (`x_plural` keeps `x` legitimate, as `check_i18n_key_usage.py` reads it).

WHAT IT CANNOT SEE, counted and printed rather than assumed clean: a key built from an expression
(`t(key)`, `t(SENTENCE[kind])`, `t(`ns.${x}`)`) — the same blind spot the fallback gate has, and
`--list` prints where those sit. Test files are skipped: a test may name a key on purpose to show
what a missing one looks like.

Usage:
    python3 scripts/check_i18n_literal_keys.py            # the gate
    python3 scripts/check_i18n_literal_keys.py --list     # also the calls it could not read
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend/src"
EN = ROOT / "frontend/src/lib/i18n/messages/en.json"

# The call sites: `t(` on a word boundary (so `it(` and `useT(` are not it), `tr(` and
# `messageOf(`. A `.t(` after a dot is one too — an i18n object's method reads the same dictionary.
_CALL = re.compile(r"(?<![\w$])(t|tr|messageOf)\(")
# `function tr(` is a definition, not a call; its "arguments" are parameters.
_DEFINITION = re.compile(r"function\s+$")
# `"key" as TKey` — a literal under a cast is still a literal.
_CAST = re.compile(r"\s+as\s+[\w.<>|\[\] ]+$")
_LITERAL = re.compile(r"""^(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|`([^`$\\]*)`)$""")
_TERNARY = re.compile(r"""^(?P<cond>.+?)\?\s*(?P<a>"[^"]*"|'[^']*')\s*:\s*(?P<b>"[^"]*"|'[^']*')$""", re.S)
_VARIANT_SUFFIXES = ("_plural", "_zero", "_one", "_two", "_few", "_many", "_other")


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
            if depth == 0:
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
    m = _LITERAL.match(_CAST.sub("", arg.strip()))
    if not m:
        return None
    return next(g for g in m.groups() if g is not None).replace('\\"', '"').replace("\\'", "'")


def keys_named(arg: str) -> list[str] | None:
    """The literal key(s) an argument names: one for a literal, two for `x ? "a" : "b"`, None when
    the argument is an expression this cannot read."""
    one = literal(arg)
    if one is not None:
        return [one]
    m = _TERNARY.match(arg.strip())
    if m:
        both = [literal(m.group("a")), literal(m.group("b"))]
        return [k for k in both if k is not None]
    return None


def exists(key: str, known: set[str]) -> bool:
    return key in known or any(f"{key}{s}" in known for s in _VARIANT_SUFFIXES)


def scan(src: Path, known: set[str]) -> tuple[list[tuple[str, int, str, str]], int, list[tuple[str, int, str]]]:
    """(missing [(file, line, call, key)], literal calls seen, unreadable [(file, line, arg)])."""
    missing: list[tuple[str, int, str, str]] = []
    unreadable: list[tuple[str, int, str]] = []
    seen = 0
    for path in sorted(src.rglob("*.ts*")):
        if path.name.endswith((".test.ts", ".test.tsx", ".d.ts")):
            continue
        text = path.read_text(encoding="utf-8")
        rel = str(path.relative_to(src.parent.parent)) if src.parent.parent in path.parents else str(path)
        for m in _CALL.finditer(text):
            if _DEFINITION.search(text[max(0, m.start() - 12) : m.start()]):
                continue
            args = split_args(text, m.end())
            if not args:
                continue
            call = m.group(1)
            # `tr(t, "key", …)` passes `t` first; `tr("key", …)` does not.
            key_arg = args[1] if call == "tr" and args[0].strip() == "t" and len(args) > 1 else args[0]
            keys = keys_named(key_arg)
            line = text.count("\n", 0, m.start()) + 1
            if keys is None:
                unreadable.append((rel, line, key_arg.strip()[:60]))
                continue
            for key in keys:
                seen += 1
                if not exists(key, known):
                    missing.append((rel, line, call, key))
    return missing, seen, unreadable


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--list", action="store_true", help="also print every call whose key this cannot read")
    ap.add_argument("--src", type=Path, default=SRC, help=argparse.SUPPRESS)
    ap.add_argument("--en", type=Path, default=EN, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    known = flat_keys(json.loads(args.en.read_text(encoding="utf-8")))
    missing, seen, unreadable = scan(args.src, known)

    if missing:
        print(f"[i18n-literal-keys] {len(missing)} call(s) name a key that exists in no locale:")
        for rel, line, call, key in missing:
            print(f"  - {rel}:{line}  {call}({key!r})")
        print(
            "\nEach of these renders the KEY ITSELF on the screen, in all twenty-two languages, and\n"
            "no other gate sees it: `i18n:check` compares locales against the keys that ARE in\n"
            "en.json, and check_i18n_key_usage.py asks the opposite question. Add the key to\n"
            "en.json and nl.json by hand, null in the other twenty, and run `npm run i18n:translate`."
        )
        return 1

    print(f"[i18n-literal-keys] {seen} literal key(s) at t()/tr()/messageOf() call sites; every one exists in en.json")
    print(
        f"  {len(unreadable)} call(s) could not be read (the key is built from an expression) — counted\n"
        "  rather than assumed clean; a green run is not a claim about those. `--list` prints them."
    )
    if args.list:
        for rel, line, arg in unreadable:
            print(f"  · {rel}:{line}  {arg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
