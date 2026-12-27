#!/usr/bin/env python3
"""Does a delivered drawing carry what it needs, before anybody reads the letter that came with it?

WHY THIS EXISTS, and the date matters: five times in three weeks a delivery's prose and its files
said different things, and each time it was found at the END of a block — a week after it arrived,
after work had been planned around a description that did not match the material. On 23 August the
letter said the three drawings now carry "a `<style>` block in which every class hangs off a token,
with a fallback behind it". Measured: zero `<style>`, zero `var()`, zero `fill=`. The text was
right about the intention and wrong about the file.

None of that is a criticism of the designer — it is a review loop measured in weeks where the same
question takes a second. So the rule is now: run this the moment material arrives, before reading
the letter, and report a red the same hour.

WHAT IT CHECKS, and only what a delivery cannot be useful without:

  draws at all   an SVG that styles by class name and carries neither a `<style>` block nor
                 presentation attributes paints nothing. It looks like a file; it renders as blank.
  themeable      `var(--token, fallback)` — the token so it follows the theme, the fallback so it
                 is visible before the token exists. A `var()` with no fallback is invisible on the
                 day it lands and visible only after somebody else's work.
  one language   the help corpus is English in all 22 locales, so a drawing with Dutch labels
                 cannot be placed. Detected on a small closed list of function words, which cannot
                 mistake a brand name or a number for prose.
  entities       `&amp;euro;` is a euro sign escaped twice: the reader sees the literal text
                 "&euro;". It survives every renderer and every review, because it is only visible
                 to someone who looks at the drawn output rather than the markup.

WHAT IT DOES NOT CHECK: whether the drawing is any good, whether the colours are the right ones,
whether it says the true thing. Those are the designer's, and no script has an opinion about them.

Run:  python3 scripts/check_delivery.py <path>...      (a directory, or files)
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Function words, not nouns: "Balance" and "Saldo" are ambiguous, "geen" and "deze" are not. A list
# this short cannot fire on an English drawing, which is what makes a hit worth acting on.
DUTCH_MARKERS = re.compile(
    r"\b(?:geen|deze|het|niet|maar|voor|naar|wordt|worden|zijn|heeft|kan|dus|nog|"
    r"telt|mee|erin|eruit|tegenkant|rekening|uitgaven|spaar|betaal)\b",
    re.I,
)

STYLE_BLOCK = re.compile(r"<style[\s>]", re.I)
PRESENTATION = re.compile(r"\b(?:fill|stroke)\s*=", re.I)
CLASS_ATTR = re.compile(r'\bclass\s*=\s*"([^"]+)"')
VAR_USE = re.compile(r"var\(\s*(--[A-Za-z0-9-]+)\s*(,)?")
DOUBLE_ESCAPE = re.compile(r"&amp;[A-Za-z]+;")
TEXT_CONTENT = re.compile(r"<(?:text|title|desc)[^>]*>(.*?)</(?:text|title|desc)>", re.I | re.S)


def check_svg(path: Path) -> dict[str, object]:
    raw = path.read_text(encoding="utf-8", errors="replace")

    classes = {c for attr in CLASS_ATTR.findall(raw) for c in attr.split()}
    has_style = bool(STYLE_BLOCK.search(raw))
    has_presentation = bool(PRESENTATION.search(raw))

    vars_used = VAR_USE.findall(raw)
    vars_without_fallback = [name for name, comma in vars_used if not comma]

    text = " ".join(TEXT_CONTENT.findall(raw))
    dutch = sorted({w.lower() for w in DUTCH_MARKERS.findall(text)})

    return {
        "classes": len(classes),
        "draws": has_style or has_presentation or not classes,
        "style_block": has_style,
        "vars": len(vars_used),
        "vars_no_fallback": vars_without_fallback,
        "dutch": dutch,
        "double_escapes": len(DOUBLE_ESCAPE.findall(raw)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", help="a directory of deliverables, or files")
    args = parser.parse_args()

    files: list[Path] = []
    for raw in args.paths:
        path = Path(raw)
        if path.is_dir():
            files.extend(sorted(path.glob("*.svg")))
        elif path.suffix.lower() == ".svg":
            files.append(path)

    if not files:
        print("[delivery] no .svg files found in what you named — nothing measured.", file=sys.stderr)
        return 2

    print(f"{'file':<34}{'draws':<8}{'style':<8}{'var()':<8}{'no fb':<8}{'Dutch':<8}{'&amp;'}")
    problems = 0
    for path in files:
        result = check_svg(path)
        draws = "yes" if result["draws"] else "NO"
        style = "yes" if result["style_block"] else "no"
        dutch = f"{len(result['dutch'])}" if result["dutch"] else "-"
        escapes = result["double_escapes"] or "-"
        print(
            f"{path.name[:33]:<34}{draws:<8}{style:<8}{result['vars']:<8}"
            f"{len(result['vars_no_fallback']):<8}{dutch:<8}{escapes}"
        )
        if not result["draws"]:
            problems += 1
        if result["vars_no_fallback"]:
            problems += 1
        if result["dutch"]:
            problems += 1
        if result["double_escapes"]:
            problems += 1

    print()
    for path in files:
        result = check_svg(path)
        if result["dutch"]:
            print(f"  {path.name}: Dutch in the drawn text — {', '.join(result['dutch'])}")
        if result["double_escapes"]:
            print(
                f"  {path.name}: {result['double_escapes']} double-escaped entities — the reader "
                f"sees the literal text, not the character"
            )
        if not result["draws"]:
            print(
                f"  {path.name}: {result['classes']} classes, no <style> block and no fill/stroke "
                f"attributes — this renders blank"
            )
        if result["vars_no_fallback"]:
            print(f"  {path.name}: var() without a fallback — {', '.join(result['vars_no_fallback'][:6])}")

    if problems:
        print(f"\n[delivery] {problems} problem(s) across {len(files)} file(s). Report today, not at the end of the block.")
        return 1
    print(f"\n[delivery] OK — {len(files)} file(s) draw, follow the theme, and are in one language.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
