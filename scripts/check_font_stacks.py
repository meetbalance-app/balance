#!/usr/bin/env python3
"""The face a font stack ASKS FOR first is one the app actually ships.

THE DEFECT THIS EXISTS FOR, and it stood for months. `tailwind.config.js` read
`mono: ["JetBrains Mono", "Menlo", "monospace"]` while `layout.tsx` loaded only Instrument Sans,
Newsreader and Lora. Ten `font-mono` sites — API keys, Enable Banking identifiers, system paths,
category ids, rule patterns — plus every inline `code` span in the help therefore asked for a face
the app never delivered, and fell through to Menlo (Apple only) and then to the generic monospace,
which is Courier on a great many systems.

IT RENDERED PERFECTLY ON THE MACHINE THAT WROTE IT, which is the whole difficulty. A developer
box with JetBrains Mono installed shows exactly what the config promises; `document.fonts.check`
even answers yes, because it answers about the SYSTEM and not about what the page delivered. The
fault is only visible to a reader who does not have the font — that is, to almost everybody.

WHY THE TYPE GATE CANNOT SEE IT, and the two are worth keeping apart in the reader's head.
`frontend/scripts/check-type-ladder.mjs` reads the class names in the source and asks whether a
SIZE is on R23's ladder. It has no opinion about families and no way to form one: a family is not
in a class name, it is in a variable, in a CSS custom property, in an `@font-face`, and in
whether the stylesheet that declares them is imported at all. None of that is where it looks.

THE RULE, and it is one sentence: **the FIRST entry of every font stack must be a `var(--x)` that
`fonts.css` declares on `:root` for a family it serves itself, and `layout.tsx` imports
`fonts.css`.** (Until #1961 the faces came through `next/font/google`, which fetched them from
Google at every build; `fonts.css` serves the same bytes from `frontend/public/fonts/`.) Everything after the first entry
is a fallback and may name whatever it likes — that is what a fallback is for. A literal family
name in FIRST position is the bug, because it says "use this face" to a browser that has no way to
fetch it.

Two hops are allowed and both are in use: Tailwind's `sans` points at `--font-sans`, which
`globals.css` defines as `var(--font-instrument), "Instrument Sans", system-ui, sans-serif`. The
chain resolves; the first entry at every step is a variable. Tailwind's `serif` and `mono` point
straight at the face's own variable, which is one hop. Both shapes pass.

THE LICENCE HALF, added for #1374, reads the same faces for a second question: may we
serve the face at all. Every font the app or the landing serves from our origin is OFL 1.1, and
the OFL's condition 2 is that each copy carries the family's copyright notice and the licence.
JetBrains Mono went out through `next/font` with neither a row in `THIRD-PARTY-NOTICES.md` nor its
text in the tree, and nothing noticed — `check_dependency_licenses.py` verifies four named notices
and no font, and this gate was already parsing the import that proved the face shipped. Per face:

  * a family `fonts.css` serves needs a row in the `## Fonts` table whose "Where" names
    `frontend/public/fonts/`, and a licence file there carrying its copyright line;
  * a vendored `*.woff2` under `frontend/public/fonts/` or `landing/public/fonts/` belongs to the
    row whose family, lower-cased and hyphenated, begins its file name; that row's "Where" must
    name the file's directory, and a licence file in that same directory must carry the line.

WHAT IT CANNOT SEE, and the list is the honest half:

  * **Whether the face is the RIGHT one.** It checks delivery, never design. A stack that loads a
    face nobody asked for passes here.
  * **A `font-family` written in a component's inline style with a literal first entry.** Those
    are scanned too, but only in `.tsx` — a family assembled at runtime, or one that arrives from
    a third-party stylesheet, is outside it.
  * **The landing page's font stacks.** It has its own build, its own fonts and its own gates;
    the stack rule reads the app. The landing's vendored FILES are read by the licence half,
    because they are served from our origin all the same.
  * **Whether a licence file is the right TEXT.** The licence half checks that the file carries
    the family's `Copyright` line, not that the OFL beneath it is unaltered.
  * **Whether a loaded face actually ARRIVED in the browser.** That needs a browser, a running
    instance and a session, which is why it is the manual sweep in `frontend/harness/design/` and
    not this. This gate reads the source and says the source is honest.

Run: python3 scripts/check_font_stacks.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LAYOUT = REPO / "frontend" / "src" / "app" / "layout.tsx"
FONTS = REPO / "frontend" / "src" / "app" / "fonts.css"
TAILWIND = REPO / "frontend" / "tailwind.config.js"
GLOBALS = REPO / "frontend" / "src" / "app" / "globals.css"
TSX_ROOT = REPO / "frontend" / "src"
NOTICES = REPO / "THIRD-PARTY-NOTICES.md"
#: Where the vendored faces are served from, as repo-relative prefixes.
APP_FONT_DIR = "frontend/public/fonts/"
LANDING_FONT_DIR = "landing/public/fonts/"

#: Names a browser resolves on its own. A stack may end in these; none of them needs delivering.
GENERIC = {
    "serif",
    "sans-serif",
    "monospace",
    "cursive",
    "fantasy",
    "system-ui",
    "ui-serif",
    "ui-sans-serif",
    "ui-monospace",
    "ui-rounded",
    "inherit",
    "initial",
    "unset",
    "revert",
}


def served_families(fonts_css: str) -> set[str]:
    """The families `fonts.css` serves: an `@font-face` whose `src` is a file of ours, not `local()`."""
    css = re.sub(r"/\*.*?\*/", "", fonts_css, flags=re.S)
    families: set[str] = set()
    for block in re.findall(r"@font-face\s*\{(.*?)\}", css, re.S):
        family = re.search(r"font-family:\s*[\"']([^\"']+)[\"']", block)
        if family and "url(" in block:
            families.add(family.group(1))
    return families


def loaded_variables(fonts_css: str) -> set[str]:
    """The `--x` that `fonts.css` declares on `:root` whose first family it serves itself."""
    css = re.sub(r"/\*.*?\*/", "", fonts_css, flags=re.S)
    served = served_families(fonts_css)
    return {
        name
        for root in re.findall(r":root\s*\{(.*?)\}", css, re.S)
        for name, value in re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", root)
        if first_entry(value) in served
    }


def first_entry(stack: str) -> str:
    """The first family in a CSS font stack, unquoted and stripped."""
    return stack.split(",")[0].strip().strip("\"'")


def css_font_tokens(source: str) -> dict[str, str]:
    """Custom properties in globals.css whose value is a font stack.

    Recognised by the value rather than by the name: a stack either starts with a `var()` or names
    a family and ends in something generic. Keying on the name would miss `--f-wordmark`, which is
    a font stack under a name that does not say so.
    """
    # COMMENTS COME OUT FIRST, and the gate reported nonsense until they did. `globals.css` is
    # heavily commented and one of those comments QUOTES a token — `sets \x60--f-serif:
    # Newsreader\x60 exactly as Middernacht does` — so a declaration pattern reading raw source
    # matched inside prose and printed two paragraphs of it as a font stack.
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    tokens: dict[str, str] = {}
    for name, value in re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", source):
        text = value.strip()
        low = text.lower()
        looks_like_stack = ("var(--font-" in low) or (
            "," in text and first_entry(text) and low.rsplit(",", 1)[-1].strip() in GENERIC
        )
        if looks_like_stack:
            tokens[name] = text
    return tokens


def resolve(entry: str, css_tokens: dict[str, str], loaded: set[str], depth: int = 0) -> str | None:
    """Follow `var(--x)` through globals.css. Returns the loaded variable, or None with a reason.

    Depth is capped at three because the tree's longest real chain is two — Tailwind to
    `--font-sans` to `--font-instrument` — and a cycle would otherwise hang the gate.
    """
    if depth > 3:
        return None
    var = re.fullmatch(r"var\((--[a-z0-9-]+)\)", entry.strip())
    if not var:
        return None
    name = var.group(1)
    if name in loaded:
        return name
    if name in css_tokens:
        return resolve(f"var({first_entry(css_tokens[name])})", css_tokens, loaded, depth + 1) or (
            resolve(first_entry(css_tokens[name]), css_tokens, loaded, depth + 1)
        )
    return None


def audit(  # noqa: C901 — one short loop per source
    *,
    fonts_css: str,
    layout: str,
    tailwind: str,
    globals_css: str,
    inline: list[tuple[str, str]] | None = None,
) -> tuple[list[str], int]:
    """The whole reading, over STRINGS rather than over the tree.

    Split out so the self-test can drive it: a gate whose only exercise is the repository it
    guards is one nobody has seen fail, and this one printed two paragraphs of a CSS comment as a
    font stack on its first run.

    `inline` is a list of (path, font-family value) pairs — what `main` finds by walking the tsx.
    """
    loaded = loaded_variables(fonts_css)
    css_tokens = css_font_tokens(globals_css)

    findings: list[str] = []

    # A stylesheet nobody imports declares its faces and variables for no page at all.
    if loaded and not re.search(r"""^import\s+["']\./fonts\.css["'];""", layout, re.M):
        findings.append("  layout.tsx does not import fonts.css — its faces and variables never ship")

    # 1 · Tailwind's own families.
    block = re.search(r"fontFamily:\s*\{(.*?)\n\s*\},", tailwind, re.S)
    if not block:
        return (["  could not find fontFamily in tailwind.config.js"], 0)
    families = re.findall(r"^\s*([a-zA-Z]+):\s*\[(.*?)\],", block.group(1), re.M)
    checked = 0
    for key, arr in families:
        entries = re.findall(r'"([^"]+)"', arr)
        if not entries:
            continue
        checked += 1
        head = entries[0]
        if not head.startswith("var("):
            findings.append(
                f"  tailwind fontFamily.{key} asks for {head!r} first — a literal family the "
                f"browser can only use if the reader already has it. Put the loaded variable first."
            )
        elif resolve(head, css_tokens, loaded) is None:
            findings.append(
                f"  tailwind fontFamily.{key} starts with {head}, which fonts.css does not "
                f"declare for a face it serves"
            )

    # 2 · The CSS tokens themselves.
    for name, value in sorted(css_tokens.items()):
        head = first_entry(value)
        checked += 1
        if head.lower() in GENERIC:
            continue
        if not head.startswith("var("):
            findings.append(
                f"  globals.css {name} asks for {head!r} first — a literal family with no loaded "
                f"variable in front of it"
            )
        elif resolve(head, css_tokens, loaded) is None:
            findings.append(f"  globals.css {name} starts with {head}, which nothing loads")

    # 3 · Inline `fontFamily:` in components.
    for rel, raw in inline or []:
        head = first_entry(raw)
        if head.lower() in GENERIC:
            continue
        checked += 1
        if not head.startswith("var("):
            findings.append(f"  {rel} sets fontFamily starting at {head!r}, not at a variable")

    return findings, checked


def font_rows(notices: str) -> dict[str, tuple[str, list[str]]]:
    """The `## Fonts` table of THIRD-PARTY-NOTICES.md: family -> (where, licence files)."""
    section = re.search(r"^## Fonts\n(.*?)(?=^## |^---)", notices, re.S | re.M)
    rows: dict[str, tuple[str, list[str]]] = {}
    for line in section.group(1).splitlines() if section else []:
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 3 or cells[0] == "Family" or not cells[0].strip("-"):
            continue
        rows[cells[0]] = (cells[1], re.findall(r"`([^`]+\.txt)`", cells[2]))
    return rows


def carries_copyright(text: str, family: str) -> bool:
    """Whether a licence file carries the family's own copyright line, as OFL condition 2 asks."""
    return any(line.startswith("Copyright") and family in line for line in text.splitlines())


def licence_gaps(
    *,
    families: set[str],
    woff2: list[str],
    notices: str,
    licence_texts: dict[str, str],
) -> list[str]:
    """Every face served from our origin has a row, and the row a licence file beside the face.

    Over STRINGS for the same reason as `audit`. `woff2` holds repo-relative paths;
    `licence_texts` maps each licence file the table names AND the tree holds to its text, so a
    file the table names but nobody committed is simply absent from it.
    """
    rows = font_rows(notices)
    if not rows:
        return ["  THIRD-PARTY-NOTICES.md has no ## Fonts table to check the served faces against"]
    findings: list[str] = []

    def check(family: str, what: str, served_as: str, directory: str) -> None:
        where, licences = rows[family]
        if served_as not in where:
            findings.append(f"  {what}: the {family} row's Where column does not say {served_as}")
        beside = [rel for rel in licences if rel.startswith(directory)]
        if not beside:
            findings.append(f"  {what}: the {family} row names no licence text under {directory}")
        elif not any(carries_copyright(licence_texts.get(rel, ""), family) for rel in beside):
            findings.append(
                f"  {what}: no licence file the {family} row names under {directory} exists "
                f"and carries {family}'s copyright line"
            )

    for family in sorted(families):
        if family not in rows:
            findings.append(f"  fonts.css serves {family}, which has no row in the Fonts table")
        else:
            check(family, f"fonts.css {family}", APP_FONT_DIR, APP_FONT_DIR)

    for rel in woff2:
        directory, _, name = rel.rpartition("/")
        directory += "/"
        # The longest family whose slug begins the name, so a shorter family can never claim a
        # file that belongs to a longer one sharing its first word.
        owners = [f for f in rows if name.startswith(f.lower().replace(" ", "-") + "-")]
        if not owners:
            findings.append(f"  {rel} belongs to no family in the Fonts table")
        else:
            check(max(owners, key=len), rel, directory, directory)

    return findings


def main() -> int:
    layout = LAYOUT.read_text(encoding="utf-8")
    fonts_css = FONTS.read_text(encoding="utf-8")
    inline: list[tuple[str, str]] = []
    for path in sorted(TSX_ROOT.rglob("*.tsx")):
        if path.name.endswith(".test.tsx"):
            continue
        for raw in re.findall(
            r"fontFamily:\s*[\"'`]([^\"'`]+)[\"'`]", path.read_text(encoding="utf-8")
        ):
            inline.append((path.relative_to(REPO).as_posix(), raw))

    findings, checked = audit(
        fonts_css=fonts_css,
        layout=layout,
        tailwind=TAILWIND.read_text(encoding="utf-8"),
        globals_css=GLOBALS.read_text(encoding="utf-8"),
        inline=inline,
    )
    loaded = loaded_variables(fonts_css)

    print(
        f"[font-stacks] {checked} stack(s) checked · {len(loaded)} face(s) served by fonts.css "
        f"({', '.join(sorted(loaded))})"
    )
    print("[font-stacks] NOT MEASURED: whether the face is the RIGHT one, and whether it actually")
    print("[font-stacks] arrived in a browser — that needs a running instance, see harness/design.")
    if findings:
        print(f"[font-stacks] {len(findings)} stack(s) ask for a face this app does not deliver:")
        for line in findings:
            print(line)
        print(
            "\nServe it from fonts.css and put its variable FIRST, or, if the "
            "fallback was the intent, say so by starting the stack with a generic."
        )
    else:
        print("[font-stacks] OK — every stack asks first for a face the app itself ships.")

    notices = NOTICES.read_text(encoding="utf-8")
    woff2 = [
        path.relative_to(REPO).as_posix()
        for directory in (APP_FONT_DIR, LANDING_FONT_DIR)
        for pattern in ("*.woff2", "*.woff", "*.ttf", "*.otf")
        for path in sorted((REPO / directory).glob(pattern))
    ]
    licence_texts = {
        rel: (REPO / rel).read_text(encoding="utf-8")
        for _, licences in font_rows(notices).values()
        for rel in licences
        if (REPO / rel).is_file()
    }
    families = served_families(fonts_css)
    gaps = licence_gaps(
        families=families, woff2=woff2, notices=notices, licence_texts=licence_texts
    )
    print(
        f"[font-licences] {len(families)} family(ies) fonts.css serves and {len(woff2)} vendored woff2 "
        f"file(s) checked against the THIRD-PARTY-NOTICES.md Fonts table"
    )
    if gaps:
        print(f"[font-licences] {len(gaps)} served face(s) without a licence the table points to:")
        for line in gaps:
            print(line)
        print(
            "\nAdd the family's row to the Fonts table in THIRD-PARTY-NOTICES.md, naming where it "
            "is served, and put its OFL text, its own copyright line first, in that directory."
        )
    else:
        print("[font-licences] OK — every face we serve has a row and its licence text beside it.")
    return 1 if findings or gaps else 0


if __name__ == "__main__":
    sys.exit(main())
