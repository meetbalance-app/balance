#!/usr/bin/env python3
"""The core sentences of Balance come from one source, and every place that says them agrees (#1821).

WHY. Measured on 30 September 2026 (the inventory in #1821): the main benefit stood in eleven places
in three forms, what Balance is in six different wordings — the landing's subline, its meta
description, the README, the GitHub description, the PWA manifest and the backend package — and the
only sentence for whom sat on the founding page. Each was written for the page it was on, so each
drifted from the others the day one of them was rewritten.

THE SOURCE is the app's own dictionary, namespace `about` in
`frontend/src/lib/i18n/messages/en.json`: `benefit` (the main benefit), `whatItIs` (what Balance is),
`forWhom` (for whom) and `tagline` (what kind of app, and how it reaches your bank — #1858, the
sentence the owner chose on 1 October 2026). English is the source and `nl.json` is hand-written, as
for every other message. GERMAN IS THE ONE EXCEPTION: `de.json` is filled by the translation route
like the other twenty languages, while the landing's German is hand-written — so for German the
landing's own hero is the source, and the other German places are held to it. The German tagline is
the founding subline after the benefit it opens with.

THE ONE SHORT FORM (the designer, 1 October 2026): the founding subline stays within two lines at
1440 and 1024, and where the German cannot, its subline alone may drop the hosting clause
(` — selbst gehostet oder in der Cloud`). The German meta, og and twitter descriptions keep the
whole sentence; so do English and Dutch everywhere. The German short form still takes THREE lines
at both widths, and the owner accepted that on 2 October 2026 (#1858): three German lines are the
decision, not a regression. English and Dutch take two; the Dutch fits only because the founding
head column's right margin is 58px rather than her 72 (`landing/src/components/Founding.tsx`).

THE PLACES, and what each must say:
  * the landing (`landing/src/copy.ts`, en/nl/de): the hero head is `benefit`, the hero subline
    `whatItIs`; the share card's head and `og.sub` the same; the founding subline is `benefit`
    and then `tagline`; the founding page's meta description opens with `tagline`; the founding
    page's first reader is `forWhom`;
  * the three founding heads (`landing/founding/index.html`, `nl/`, `de/`): the meta, og and
    twitter descriptions open with `tagline`;
  * the three landing heads (`landing/index.html`, `nl/`, `de/`): the title, og:title and
    twitter:title are "Balance — <benefit>" without its full stop; the meta, og and twitter
    descriptions and the JSON-LD description are `whatItIs`;
  * the README: the `###` line under the name is `benefit`, and its first paragraph opens with
    `whatItIs`;
  * the PWA manifest, `frontend/package.json`, `landing/package.json` and `backend/pyproject.toml`:
    their description is `whatItIs`;
  * the help (`docs/help/what-balance-does.md`, the map of the app): its first paragraph opens
    with `whatItIs`;
  * the app's `<meta name="description">` (`frontend/src/app/layout.tsx`) READS `about.whatItIs`;
    this holds that it still does, and types no description of its own: the read is a
    `translate(…, "about.whatItIs")` in the code (a comment that names the key is no read), and
    every `description:` in the file is the name it was read into (#1995).

NO PLACE IS HELD TO ITSELF (#1995). The German source is read from the landing's German hero, its
founding subline and its first reader, so those places were compared with the sentence read from
them and could not fail. They are the source and are not counted; the German first reader stands
nowhere else, so nothing holds it, and the run says so.

THE GITHUB DESCRIPTION cannot be read offline, so `--github` reads it with `gh api` and fails on a
difference, naming the command that sets it. It runs in `public-smoke.yml`, which has a token.

WHAT IT DOES NOT COVER, said out loud: the release notes in `docs/releases/` (a published tag says
what that release was, and is not rewritten); the translated help pages; the twenty machine-filled
dictionaries; and whether a sentence is any good.

Usage: python3 scripts/check_core_sentences.py [--root DIR] [--github [--repo OWNER/NAME]]
Exit 1 on a difference, 0 when every place agrees. Stdlib only.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_GITHUB_REPO = "meetbalance-app/balance"

EN_JSON = "frontend/src/lib/i18n/messages/en.json"
NL_JSON = "frontend/src/lib/i18n/messages/nl.json"
COPY_TS = "landing/src/copy.ts"
HEADS = {"en": "landing/index.html", "nl": "landing/nl/index.html", "de": "landing/de/index.html"}
FOUNDING_HEADS = {"en": "landing/founding/index.html", "nl": "landing/founding/nl/index.html", "de": "landing/founding/de/index.html"}
README = "README.md"
MANIFEST = "frontend/public/manifest.webmanifest"
PACKAGES = ("frontend/package.json", "landing/package.json")
PYPROJECT = "backend/pyproject.toml"
HELP = "docs/help/what-balance-does.md"
LAYOUT = "frontend/src/app/layout.tsx"
#: Every file this gate reads, relative to the root: the test copies exactly these.
FILES = (EN_JSON, NL_JSON, COPY_TS, *HEADS.values(), *FOUNDING_HEADS.values(), README, MANIFEST, *PACKAGES, PYPROJECT, HELP, LAYOUT)

KEYS = ("benefit", "whatItIs", "forWhom", "tagline")
#: The German places the German source is read from: never compared with themselves.
DE_SOURCE_PLACES = frozenset({"hero head", "hero subline", "founding subline", "founding first reader"})
#: The app's metadata reads `about.whatItIs` into a name, and its descriptions are that name.
_READ_WHAT_IT_IS = re.compile(r"\bconst\s+(\w+)\s*=\s*translate\(\s*[\w.]+\s*,\s*\"about\.whatItIs\"\s*\)")
_DESCRIPTION = re.compile(r"\bdescription:\s*([^,\n}]+)")
#: The clause only the German founding subline may leave out of `tagline` (the designer, 1 October 2026).
DE_SUBLINE_MAY_DROP = " — selbst gehostet oder in der Cloud"

# One string literal of copy.ts, in either quote.
_LIT = r"(?:'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\")"


class GithubUnreadable(Exception):
    """`gh` could not say what the repository's description is."""


def _unquote(literal: str) -> str:
    body = literal[1:-1]
    body = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), body)
    return re.sub(r"\\(.)", r"\1", body)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _block(copy: str, locale: str) -> str:
    start = copy.index(f"const {locale}: Copy = {{")
    return copy[start : copy.index("\n};", start)]


def _pattern(template: str) -> str:
    """`template` with each `§` standing for one string literal."""
    return template.replace("§", _LIT)


def _field(block: str, template: str, name: str) -> str | None:
    m = re.search(_pattern(template), block)
    return _unquote(m.group(name)) if m else None


def landing_copy(copy: str, locale: str) -> dict[str, str | None]:
    """The core sentences one locale of the landing says, by where it says them."""
    block = _block(copy, locale)
    founding = block[block.index("\n  founding: {") :]
    hero = re.search(_pattern(r"\n  hero: \{\s*badge: §,\s*head1: (?P<a>§),\s*headItalic: (?P<b>§),\s*sub: (?P<sub>§),"), block)
    og = re.search(_pattern(r"\n  og: \{\s*badge: §,\s*head1: (?P<a>§),\s*headItalic: (?P<b>§),\s*sub: (?P<sub>§),"), block)
    return {
        "hero head": f"{_unquote(hero['a'])} {_unquote(hero['b'])}" if hero else None,
        "hero subline": _unquote(hero["sub"]) if hero else None,
        "share card head": f"{_unquote(og['a'])} {_unquote(og['b'])}" if og else None,
        "og.sub": _unquote(og["sub"]) if og else None,
        "founding subline": _field(founding, r"\n    hero: \{[^}]*?\n      sub: (?P<v>§),", "v"),
        "founding meta description": _field(founding, r"\n    meta: \{\s*title: §,\s*description: (?P<v>§),", "v"),
        "founding first reader": _field(founding, r"\n    forWhom: \{\s*head: §,\s*items: \[\s*\{ who: (?P<v>§),", "v"),
    }


def head_places(page: str) -> dict[str, str | None]:
    """The title and description a landing head carries, in every tag that carries one."""

    def meta(attr: str, name: str) -> str | None:
        m = re.search(rf'<meta {attr}="{re.escape(name)}" content="([^"]*)"', page)
        return html.unescape(m.group(1)) if m else None

    title = re.search(r"<title>([^<]*)</title>", page)
    ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)
    app = None
    if ld:
        graph = json.loads(ld.group(1)).get("@graph", [])
        app = next((node.get("description") for node in graph if node.get("@type") == "SoftwareApplication"), None)
    return {
        "<title>": html.unescape(title.group(1)) if title else None,
        "og:title": meta("property", "og:title"),
        "twitter:title": meta("name", "twitter:title"),
        "meta description": meta("name", "description"),
        "og:description": meta("property", "og:description"),
        "twitter:description": meta("name", "twitter:description"),
        "JSON-LD description": app,
    }


def _paragraphs(markdown: str) -> list[str]:
    return [_norm(p) for p in re.split(r"\n\s*\n", markdown) if p.strip()]


def readme_places(text: str) -> dict[str, str | None]:
    tagline = re.search(r"^### (.+)$", text, re.M)
    prose = [p for p in _paragraphs(text) if not p.startswith(("#", "[![", "<"))]
    return {"tagline": tagline.group(1).strip() if tagline else None, "first paragraph": prose[0] if prose else None}


def help_first_paragraph(text: str) -> str | None:
    body = re.sub(r"<!--.*?-->", "", text, count=1, flags=re.S)
    prose = [p for p in _paragraphs(body) if not p.startswith(("#", ":::"))]
    return prose[0] if prose else None


def github_description(repo: str) -> str:
    """The repository's description as GitHub serves it. Replaced in the tests."""
    try:
        out = subprocess.run(
            ["gh", "api", f"repos/{repo}", "--jq", ".description"],
            capture_output=True, text=True, timeout=60, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GithubUnreadable(str(exc)) from exc
    if out.returncode != 0:
        raise GithubUnreadable(out.stderr.strip() or f"gh exited {out.returncode}")
    return out.stdout.strip()


def sources(root: Path) -> dict[str, dict[str, str]]:
    """The core sentences per language: en and nl from the dictionaries, de from the landing."""
    out: dict[str, dict[str, str]] = {}
    for locale, rel in (("en", EN_JSON), ("nl", NL_JSON)):
        about = json.loads((root / rel).read_text(encoding="utf-8")).get("about", {})
        out[locale] = {key: about.get(key) or "" for key in KEYS}
    de = landing_copy((root / COPY_TS).read_text(encoding="utf-8"), "de")
    benefit, sub = de["hero head"] or "", _norm(de["founding subline"] or "")
    # The German tagline is what the founding subline says after the benefit; a subline in the
    # short form gets the clause it may drop back, so every other place is held to the whole.
    tagline = sub[len(benefit) + 1 :] if benefit and sub.startswith(benefit + " ") else ""
    if tagline and not tagline.endswith(DE_SUBLINE_MAY_DROP + "."):
        tagline = tagline.removesuffix(".") + DE_SUBLINE_MAY_DROP + "."
    out["de"] = {
        "benefit": benefit,
        "whatItIs": de["hero subline"] or "",
        "forWhom": de["founding first reader"] or "",
        "tagline": tagline,
    }
    return out


def _code(source: str) -> str:
    """TypeScript without its comments; a string is kept whole, so a `//` inside one stays."""
    return re.sub(
        r"(\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)|//[^\n]*|/\*.*?\*/",
        lambda m: m.group(1) or " ",
        source,
        flags=re.S,
    )


#: How many comparisons the last `check` made: each place held to a source read elsewhere.
COMPARED: list[str] = []


def check(root: Path) -> list[str]:
    """Every difference between a place and its source, as a line naming the file."""
    problems: list[str] = []
    COMPARED.clear()
    src = sources(root)
    for locale, rel in (("en", EN_JSON), ("nl", NL_JSON)):
        for key in KEYS:
            if not src[locale][key]:
                problems.append(f"{rel}: `about.{key}` is missing or empty — the source has nothing to hold the places to")
    if not src["de"]["tagline"]:
        problems.append(
            f"{COPY_TS}: the German founding subline does not open with the German hero head, so the German "
            "tagline (the rest of that subline) cannot be read"
        )
    if problems:
        return problems

    def same(rel: str, place: str, found: str | None, want: str, *, opens: bool = False) -> None:
        if rel == COPY_TS and place.startswith("de ") and place[3:] in DE_SOURCE_PLACES:
            return  # the German source itself: a comparison that cannot fail is not made
        COMPARED.append(f"{rel}: {place}")
        got = _norm(found) if found is not None else None
        ok = got is not None and ((got == want or got.startswith(want + " ")) if opens else got == want)
        if not ok:
            how = "open with" if opens else "say"
            problems.append(f"{rel}: {place} should {how} “{want}” — it says “{got if got is not None else '(nothing found)'}”")

    copy = (root / COPY_TS).read_text(encoding="utf-8")
    for locale in ("en", "nl", "de"):
        s = src[locale]
        landing = landing_copy(copy, locale)
        same(COPY_TS, f"{locale} hero head", landing["hero head"], s["benefit"])
        same(COPY_TS, f"{locale} hero subline", landing["hero subline"], s["whatItIs"])
        same(COPY_TS, f"{locale} share card head", landing["share card head"], s["benefit"])
        same(COPY_TS, f"{locale} og.sub", landing["og.sub"], s["whatItIs"])
        subline = f"{s['benefit']} {s['tagline']}"
        if locale == "de" and _norm(landing["founding subline"] or "") != subline:
            subline = f"{s['benefit']} {s['tagline'].removesuffix(DE_SUBLINE_MAY_DROP + '.')}."
        same(COPY_TS, f"{locale} founding subline", landing["founding subline"], subline)
        same(COPY_TS, f"{locale} founding meta description", landing["founding meta description"], s["tagline"], opens=True)
        same(COPY_TS, f"{locale} founding first reader", landing["founding first reader"], s["forWhom"])
        title = f"Balance — {s['benefit'].rstrip('.')}"
        for place, found in head_places((root / HEADS[locale]).read_text(encoding="utf-8")).items():
            same(HEADS[locale], place, found, title if "title" in place else s["whatItIs"])
        founding_head = head_places((root / FOUNDING_HEADS[locale]).read_text(encoding="utf-8"))
        for place in ("meta description", "og:description", "twitter:description"):
            same(FOUNDING_HEADS[locale], place, founding_head[place], s["tagline"], opens=True)

    en = src["en"]
    readme = readme_places((root / README).read_text(encoding="utf-8"))
    same(README, "the tagline", readme["tagline"], en["benefit"])
    same(README, "the first paragraph", readme["first paragraph"], en["whatItIs"], opens=True)
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    same(MANIFEST, "description", manifest.get("description"), en["whatItIs"])
    for rel in PACKAGES:
        same(rel, "description", json.loads((root / rel).read_text(encoding="utf-8")).get("description"), en["whatItIs"])
    pyproject = tomllib.loads((root / PYPROJECT).read_text(encoding="utf-8"))
    same(PYPROJECT, "[project] description", pyproject.get("project", {}).get("description"), en["whatItIs"])
    same(HELP, "the first paragraph", help_first_paragraph((root / HELP).read_text(encoding="utf-8")), en["whatItIs"], opens=True)

    layout = _code((root / LAYOUT).read_text(encoding="utf-8"))
    read = {m.group(1) for m in _READ_WHAT_IT_IS.finditer(layout)}
    if not read:
        problems.append(f"{LAYOUT}: the app's metadata no longer reads `about.whatItIs`")
    for m in _DESCRIPTION.finditer(layout):
        value = m.group(1).strip()
        COMPARED.append(f"{LAYOUT}: description")
        if value not in read:
            problems.append(f"{LAYOUT}: a description that is not `about.whatItIs` read (“{value}”) — read it instead")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=REPO, help="the tree to read (default: this checkout)")
    parser.add_argument("--github", action="store_true", help="compare the GitHub repository description instead")
    parser.add_argument("--repo", default=DEFAULT_GITHUB_REPO, help="OWNER/NAME for --github")
    args = parser.parse_args(argv)
    root: Path = args.root

    if args.github:
        want = sources(root)["en"]["whatItIs"]
        try:
            got = _norm(github_description(args.repo))
        except GithubUnreadable as exc:
            print(f"[core-sentences] could not read the description of {args.repo}: {exc}", file=sys.stderr)
            print("  A description nobody could read cannot be called the same; this is red, not skipped.", file=sys.stderr)
            return 1
        if got != want:
            print(f"[core-sentences] the GitHub description of {args.repo} differs from `about.whatItIs`:", file=sys.stderr)
            print(f"  it says:  “{got}”", file=sys.stderr)
            print(f"  source:   “{want}”", file=sys.stderr)
            print(f"  Set it:   gh repo edit {args.repo} --description \"{want}\"", file=sys.stderr)
            return 1
        print(f"[core-sentences] the GitHub description of {args.repo} is `about.whatItIs`.")
        return 0

    problems = check(root)
    if problems:
        print(f"[core-sentences] {len(problems)} place(s) differ from the source (`about` in {EN_JSON}):\n", file=sys.stderr)
        for line in problems:
            print(f"  - {line}", file=sys.stderr)
        print(
            "\nChange the source and the places together, or bring the place back to the source. For\n"
            "German the landing's own hero is the source (de.json is machine-filled).",
            file=sys.stderr,
        )
        return 1
    print(
        f"[core-sentences] {len(FILES)} file(s), {len(COMPARED)} place(s) held to a source read elsewhere: "
        "every place says what the source says (en, nl; de from the landing)."
    )
    print(
        "  NOT COVERED: the GitHub description (run --github, which public-smoke.yml does), the release\n"
        "  notes of a published tag, the translated help pages and the machine-filled dictionaries; and\n"
        "  the German landing's hero, founding subline and first reader, which ARE the German source —\n"
        "  the first reader stands nowhere else, so nothing holds the German for-whom sentence."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
