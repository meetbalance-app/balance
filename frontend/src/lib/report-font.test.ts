/**
 * A face the PDF stylesheet NAMES must travel with the document (#260).
 *
 * The headless renderer aborts all network egress — only `data:`, `blob:` and `about:blank`
 * pass — and the renderer host has no per-user font directory, so `fc-match` answers DejaVu
 * Sans for every family it is asked for. A font-family that is named but not embedded is
 * therefore not a fallback risk: it is a guaranteed DejaVu, which loses the column alignment
 * `check-amount-tabular` exists to protect, silently and only in the exported file.
 *
 * WHAT THIS CANNOT SEE, and it is the open half of #260: a face reached through a UTILITY
 * CLASS rather than a family name. `.font-amount` resolves to Newsreader in `globals.css`, so
 * wiring the print document to the figure utilities would ask for a face this scan never reads.
 * Embedding Newsreader is what closes that, and it needs a vendored woff2.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import {
  REPORT_AMOUNT_FONT_STACK,
  REPORT_FONT_FACE,
  REPORT_FONT_STACK,
  REPORT_WORDMARK_FONT_STACK,
} from "./report-font";

const LIB = join(process.cwd(), "src/lib");
const PRINT_CSS_SOURCE = readFileSync(join(LIB, "report-pdf-finish.ts"), "utf8");

/** Families a headless page resolves without a file: the CSS generics and the system stack. */
const NEEDS_NO_FILE = new Set([
  "serif",
  "sans-serif",
  "monospace",
  "cursive",
  "fantasy",
  "system-ui",
  "ui-sans-serif",
  "-apple-system",
  "BlinkMacSystemFont",
]);

/** Every quoted family name in a piece of CSS or of the module that emits it. */
function namedFamilies(text: string): string[] {
  const found = new Set<string>();
  for (const match of text.matchAll(/font-family:\s*([^;{}`]+)/g)) {
    for (const part of match[1]!.split(",")) {
      const family = part.trim().replace(/^["']|["']$/g, "");
      if (family && !family.startsWith("$") && !family.startsWith("var(")) found.add(family);
    }
  }
  return [...found];
}

describe("the report's embedded faces", () => {
  it("reads a stylesheet that names something", () => {
    /* Without this the sweep below passes on an empty list, which is the shape of failure this
       whole file is about. THREE faces now: the sans the document is set in, the serif its money and
       headings are set in (#260's open half, closed on her paper answer of 27 August), and — since
       her cover ruling of 4 September — Lora 600, for the wordmark on the cover and nothing else.
       Asserted as a set rather than a count, so adding a fourth face is a deliberate edit here and
       not a number that quietly goes up. */
    expect(new Set(namedFamilies(REPORT_FONT_FACE))).toEqual(
      new Set(["Instrument Sans PDF", "Newsreader PDF", "Lora PDF"]),
    );
    expect(REPORT_FONT_STACK).toContain("Instrument Sans");
    expect(REPORT_AMOUNT_FONT_STACK).toContain("Newsreader");
    expect(REPORT_WORDMARK_FONT_STACK).toContain("Lora");
  });

  it("embeds every face the stylesheet asks for", () => {
    const named = [
      ...namedFamilies(PRINT_CSS_SOURCE),
      ...REPORT_FONT_STACK.split(",").map((f) => f.trim().replace(/^["']|["']$/g, "")),
      ...REPORT_AMOUNT_FONT_STACK.split(",").map((f) => f.trim().replace(/^["']|["']$/g, "")),
    ].filter((family) => !NEEDS_NO_FILE.has(family));

    const embedded = new Set(
      [...REPORT_FONT_FACE.matchAll(/font-family:\s*["']([^"']+)["']/g)].map((m) => m[1]!),
    );
    expect(REPORT_FONT_FACE, "the @font-face carries no data: URI").toContain("url(data:font/");

    const requested = [...new Set(named)].filter((family) => !embedded.has(family));
    expect(
      requested,
      "these faces are named for a page that cannot fetch them, so they render as DejaVu",
    ).toEqual([]);
  });
});
