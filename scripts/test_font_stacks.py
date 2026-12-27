#!/usr/bin/env python3
"""The font-stack gate fires on an undelivered face, and stays quiet on the shapes this app uses.

FOUR OF THE NINE FONT-STACK CASES DEMAND SILENCE, and one of them is a defect this gate shipped with for
about a minute: `globals.css` is heavily commented and one comment QUOTES a token — *"sets
`--f-serif: Newsreader` exactly as Middernacht does"* — so a declaration pattern reading raw
source matched inside prose and printed two paragraphs of it as a font stack. A gate that reports
a comment is a gate whose next real finding gets skipped.

The others cover the shapes actually in the tree: a two-hop chain (Tailwind → `--font-sans` →
`--font-instrument`), a one-hop chain (Tailwind → `--font-newsreader`), and a stack that starts
with a generic on purpose, which the crash screen has to do because none of the app's font
variables exist by the time it renders.

THE LAST SEVEN ARE THE LICENCE HALF (#1374): a face served from our origin needs a row in the
notices table and an OFL beside it carrying its copyright line. Each shape it claims to catch fails
once — JetBrains Mono shipped as the first of them, the landing's Newsreader as the second — and a
table that is right stays quiet.

Run: python3 scripts/test_font_stacks.py
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from check_font_stacks import audit, licence_gaps, served_families  # noqa: E402

FAILED: list[str] = []

# Two faces served and their variables declared, and a layout that imports them — the shape
# `fonts.css` and `layout.tsx` really have (#1961). A fallback face is `local()`, not served.
FONTS_OK = """
@font-face { font-family: "Instrument Sans"; src: url("../../public/fonts/instrument-sans-v4-latin.woff2"); }
@font-face { font-family: "Newsreader"; src: url("../../public/fonts/newsreader-v26-latin.woff2"); }
@font-face { font-family: "Instrument Sans Fallback"; src: local("Arial"); }
:root {
  --font-instrument: "Instrument Sans", "Instrument Sans Fallback";
  --font-newsreader: "Newsreader", "Newsreader Fallback";
}
"""
LAYOUT_OK = 'import "./fonts.css";\nimport "./globals.css";\n'

GLOBALS_OK = """
:root {
  --font-sans: var(--font-instrument), "Instrument Sans", system-ui, sans-serif;
}
"""


def case(name: str, *, expect: int, fonts_css: str = FONTS_OK, layout: str = LAYOUT_OK, tailwind: str = "", globals_css: str = GLOBALS_OK, inline=None) -> None:
    found, _ = audit(fonts_css=fonts_css, layout=layout, tailwind=tailwind, globals_css=globals_css, inline=inline or [])
    if len(found) != expect:
        FAILED.append(f"{name}: expected {expect}, got {len(found)} — {found}")
        print(f"  FAIL  {name}")
    else:
        print(f"  ok    {name}")


TW = "  fontFamily: {\n%s\n      },"

case(
    "a two-hop chain that resolves is silent — Tailwind to --font-sans to --font-instrument",
    tailwind=TW % '        sans: ["var(--font-sans)"],',
    expect=0,
)

case(
    "a one-hop chain straight to the face's variable is silent",
    tailwind=TW % '        serif: ["var(--font-newsreader)", "Newsreader", "Georgia", "serif"],',
    expect=0,
)

case(
    "A LITERAL FAMILY FIRST IS REPORTED — the defect this gate exists for",
    tailwind=TW % '        mono: ["JetBrains Mono", "Menlo", "monospace"],',
    expect=1,
)

case(
    "a variable nothing loads is reported",
    tailwind=TW % '        mono: ["var(--font-nowhere)", "monospace"],',
    expect=1,
)

case(
    "faces served by a stylesheet the layout never imports are reported",
    layout='import "./globals.css";\n',
    tailwind=TW % '        sans: ["var(--font-sans)"],',
    expect=1,
)

case(
    "a variable whose first family fonts.css does not serve is reported",
    fonts_css=FONTS_OK.replace('--font-newsreader: "Newsreader"', '--font-newsreader: "Georgia"'),
    tailwind=TW % '        serif: ["var(--font-newsreader)", "Newsreader", "Georgia", "serif"],',
    expect=1,
)

case(
    "A COMMENT THAT QUOTES A TOKEN IS NOT A DECLARATION — the false positive this shipped with",
    globals_css="""
:root {
  --font-sans: var(--font-instrument), "Instrument Sans", system-ui, sans-serif;
  /* Middernacht sets `--f-serif: Newsreader` exactly as the mock does; the mock was
     unreachable in light by construction, so the value below is the only live one. */
}
""",
    tailwind=TW % '        sans: ["var(--font-sans)"],',
    expect=0,
)

case(
    "a stack that starts with a generic on purpose is silent — the crash screen has to",
    tailwind=TW % '        sans: ["var(--font-sans)"],',
    inline=[("src/app/global-error.tsx", "system-ui, -apple-system, sans-serif")],
    expect=0,
)

case(
    "an inline family that names an unloaded face IS reported",
    tailwind=TW % '        sans: ["var(--font-sans)"],',
    inline=[("src/app/global-error.tsx", "Inter, -apple-system, sans-serif")],
    expect=1,
)

# THE LICENCE HALF. A Fonts table as it should read, and the licence texts it names.
JETBRAINS_ROW = (
    "| JetBrains Mono | `frontend/public/fonts/`, served by the app "
    "| `frontend/public/fonts/OFL-jetbrains-mono.txt` |\n"
)
NEWSREADER_ROW = (
    "| Newsreader | `frontend/public/fonts/`; also `landing/public/fonts/` "
    "| `frontend/public/fonts/OFL-newsreader.txt`, `landing/public/fonts/OFL-newsreader.txt` |\n"
)
NOTICES_OK = (
    "## Fonts\n\n| Family | Where | Licence text |\n|---|---|---|\n"
    + JETBRAINS_ROW
    + NEWSREADER_ROW
    + "\n---\n\n## Apache License 2.0\n"
)
TEXTS_OK = {
    "frontend/public/fonts/OFL-jetbrains-mono.txt": "Copyright 2020 The JetBrains Mono Project Authors\n",
    "frontend/public/fonts/OFL-newsreader.txt": "Copyright 2020 The Newsreader Project Authors\n",
    "landing/public/fonts/OFL-newsreader.txt": "Copyright 2020 The Newsreader Project Authors\n",
}
FAMILIES_OK = {"JetBrains Mono", "Newsreader"}
WOFF2_OK = ["landing/public/fonts/newsreader-latin-opsz72-400-normal.woff2"]


def licence_case(name: str, *, expect: int, families=FAMILIES_OK, woff2=WOFF2_OK, notices: str = NOTICES_OK, texts=TEXTS_OK) -> None:
    found = licence_gaps(families=families, woff2=woff2, notices=notices, licence_texts=texts)
    if len(found) != expect:
        FAILED.append(f"{name}: expected {expect}, got {len(found)} — {found}")
        print(f"  FAIL  {name}")
    else:
        print(f"  ok    {name}")


licence_case("a row and a licence beside every served face is silent", expect=0)

licence_case(
    "A SERVED FAMILY WITH NO ROW IS REPORTED — JetBrains Mono shipped exactly so",
    notices=NOTICES_OK.replace(JETBRAINS_ROW, ""),
    expect=1,
)

licence_case(
    "a vendored file whose row does not name its directory is reported — the landing's Newsreader",
    notices=NOTICES_OK.replace("; also `landing/public/fonts/`", ""),
    expect=1,
)

licence_case(
    "a licence file that carries another family's copyright line is reported",
    texts={**TEXTS_OK, "frontend/public/fonts/OFL-jetbrains-mono.txt": "Copyright 2011 The Lora Project Authors\n"},
    expect=1,
)

licence_case(
    "a licence file the table names but the tree does not hold is reported",
    texts={k: v for k, v in TEXTS_OK.items() if not k.endswith("OFL-jetbrains-mono.txt")},
    expect=1,
)

licence_case(
    "a vendored file no family in the table owns is reported",
    woff2=[*WOFF2_OK, "landing/public/fonts/hanken-grotesk-latin-wght-normal.woff2"],
    expect=1,
)

licence_case(
    "a served family whose row does not name the app's font directory is reported",
    notices=NOTICES_OK.replace("`frontend/public/fonts/`, served by the app", "elsewhere"),
    expect=1,
)

# The parser, not only the table: the route by which JetBrains Mono shipped with no row at all.
_parsed = served_families(FONTS_OK)
if _parsed != {"Instrument Sans", "Newsreader"}:
    FAILED.append(f"served_families read {sorted(_parsed)} from fonts.css (a local() face is not served)")
licence_case(
    "a family fonts.css serves and the table does not name is reported, through the parser",
    families=_parsed,  # this fixture's table has no Instrument Sans row
    expect=1,
)

if FAILED:
    print(f"\n[test-font-stacks] {len(FAILED)} case(s) failed:")
    for line in FAILED:
        print(f"  {line}")
    sys.exit(1)

print("\n[test-font-stacks] OK — it names a face the app does not deliver and stays quiet on a")
print("[test-font-stacks] resolving chain, a deliberate generic, and a comment that quotes a token.")
print("[test-font-stacks] It names a served face with no row, no licence beside it, or the wrong one.")
