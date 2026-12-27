/**
 * The file is the paper, and the finisher stops building a second report on top of it.
 *
 * WHAT THIS IS FOR. Measured on :3010 on 2 September, one report and one period, the canvas
 * photographed sheet by sheet against a PDF rendered by the same build from the payload the
 * builder itself posts: the canvas drew four sheets and the file came back with seven pages. A
 * contents page the canvas never draws (and which her own checklist refuses outright — "Niets
 * extra op het voorblad. Geen inhoudsopgave, geen logo, geen makersnaam"), two data-appendix pages
 * it never draws, no report head on the first content page, no scope word beside a block title, a
 * different running head, a different footer, and the cover counted.
 *
 * None of that was drift. The export scraped `ReportPrintDocument` — a second renderer of the same
 * report — and `buildPrintCss` then re-styled it into something paper-shaped. `buildPaperCss` is
 * what replaces both when the payload IS the paper, and this file states what that means: a page
 * per sheet, no margin of its own, and nothing added.
 *
 * THE PAGE SIZE IS MEASURED FROM THE SHEET, which is the one thing here that is a repair of a
 * repair: `size: A4` lays out at 1122.52px in Chromium, so a 1123px sheet is half a pixel too tall
 * and every sheet pushed a blank page after it — four sheets, five pages, the fifth empty.
 */
import { describe, expect, it } from "vitest";

import { buildPaperCss } from "./report-pdf-finish";

const A4 = { width: 794, height: 1123 };

describe("buildPaperCss", () => {
  it("makes the page the sheet, to the pixel, with no margin of its own", () => {
    const css = buildPaperCss(A4);
    expect(css).toContain("size: 794px 1123px;");
    /* Her 20mm is drawn BY the sheet; a second margin here would inset the sheet inside the page
       and lose 20mm off every edge. */
    expect(css).toMatch(/@page[\s\S]*?\{[^}]*margin:\s*0;/);
  });

  it("takes the size it is given rather than a name", () => {
    const letter = buildPaperCss({ width: 816, height: 1056 });
    expect(letter).toContain("size: 816px 1056px;");
    expect(letter).toContain("--paper-sheet-height: 1056px;");
    /* THE DECLARATIONS, NOT THE PROSE. `not.toContain("794px")` was true until a note beside the
       rule quoted the A4 measurement that made it necessary, and then the test failed on a comment.
       What must not carry a hard-coded sheet is the CSS the browser reads. */
    const declarations = letter.replace(/\/\*[\s\S]*?\*\//g, "");
    expect(declarations).not.toContain("794px");
    expect(declarations).not.toContain("1123px");
  });

  it("breaks BEFORE every sheet but the first, so nothing trails the last one", () => {
    const css = buildPaperCss(A4);
    /* A break AFTER each sheet needs an exception for whichever one is last, and that exception is
       a selector about position — which dnd-kit's two 1x1 live regions defeated by being appended
       after the final sheet. Four sheets came out as five pages, twice. A break BEFORE needs no
       exception at all. */
    const declarations = css.replace(/\/\*[\s\S]*?\*\//g, "");
    expect(declarations).toContain("break-before: page;");
    expect(declarations, "a break after a sheet trails a blank page").not.toContain("break-after:");
    expect(declarations).toMatch(/> \* \+ \* \[data-paper-page\]/);
  });

  it("gives an appendix sheet every rule it gives a content sheet", () => {
    /* THE APPENDIX SHEETS CARRY THEIR OWN ATTRIBUTE (see the report-appendix module), and every
       rule here was written when there were two kinds of sheet. A rule that names only the other
       two lets four appendix sheets run together into one long page with no height, no break and
       nothing clipped — which is what the canvas-is-the-paper promise cannot survive. */
    const css = buildPaperCss(A4);
    const declarations = css.replace(/\/\*[\s\S]*?\*\//g, "");
    for (const rule of declarations.split("}")) {
      if (!rule.includes("[data-paper-page]")) continue;
      expect(
        rule,
        `a sheet rule that leaves the appendix out:\n${rule.trim().slice(0, 180)}`,
      ).toContain("[data-paper-appendix]");
    }
  });

  it("adds nothing to the report", () => {
    const css = buildPaperCss(A4);
    /* The three shapes the other path injects. A cover the canvas already drew would be the second
       one; the contents page is refused by her checklist; the running head and the footer are
       drawn by every sheet, in the words the reader was looking at. */
    for (const shape of [
      "rpt-cover",
      "cover-title",
      "rpt-toc",
      "toc-list",
      "@top-left",
      "@bottom-right",
    ]) {
      expect(css, `buildPaperCss still carries ${shape}`).not.toContain(shape);
    }
  });

  it("takes the screen's furniture off the sheet without touching what is printed", () => {
    const css = buildPaperCss(A4);
    /* The sheet's edge and lift are what make it read as paper lying on a table; printed, the page
       IS the paper. The selection tint and ring are states rather than elements, so the payload
       cannot have stripped them at the source. */
    expect(css).toMatch(/\[data-paper-page\][^{]*\{[^}]*box-shadow: none/);
    expect(css).toContain("[data-widget-id] {");
    expect(css).toContain('[role="menu"]');
    /* And nothing that would re-draw the report: no heading scale, no table rule, no card reset. */
    expect(css).not.toContain("report-print-widget");
    expect(css).not.toContain("report-print-table-scroll");
  });
});
