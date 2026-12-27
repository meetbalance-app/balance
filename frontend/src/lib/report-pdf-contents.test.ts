/**
 * THE COVER STAYS BARE, AND THERE IS NO CONTENTS PAGE ON EITHER ROUTE.
 *
 * HER SENTENCE, `spec/NALOOPLIJST-bouwer.md`, under "Gesloten zonder tekenwerk":
 *
 *   "**Niets extra op het voorblad.** Geen inhoudsopgave, geen logo, geen makersnaam. Dat sluit ook
 *    het punt over het voorblad bij een lang rapport: bij tien pagina's ziet het er precies zo uit
 *    als bij drie."
 *
 * THIS FILE USED TO READ THAT AS A RULE ABOUT THE COVER ONLY and kept the mailed route's contents
 * page on the strength of the owner's letter of August ("een rapport van tien pagina's zonder
 * ingang is geen document"). Two things settled it the other way. Her §24 of 4 September: "De
 * bijlage is hetzelfde document als de PDF-stap maakt … Eén lade, ongeacht de route" — and the
 * PDF step, which scrapes the sheets, has never had a contents page. And the owner's answer of
 * 14 September, on the status rerun that found the two routes still differing: remove it.
 *
 * So both halves are asserted here: no contents page anywhere in the finisher, and a cover that
 * adds nothing — the failure this file guards against is now the page coming BACK on one route.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const SOURCE = readFileSync(join(__dirname, "report-pdf-finish.ts"), "utf8");

function bodyOf(name: string): string {
  const start = SOURCE.indexOf(`function ${name}`);
  expect(start, `${name} is gone — this file is measuring nothing`).toBeGreaterThan(-1);
  const end = SOURCE.indexOf("\n}", start);
  return SOURCE.slice(start, end);
}

describe("the cover, and no page after it", () => {
  it("builds no contents page on any route", () => {
    expect(SOURCE).not.toMatch(/function buildTocHtml/);
    expect(SOURCE).not.toMatch(/rpt-toc|toc-list|tocHtml/);
  });

  it("adds nothing to the cover — no contents, no maker, and one mark", () => {
    const cover = bodyOf("buildCoverHtml");
    expect(cover).not.toMatch(/toc|contents/i);
    // "geen makersnaam": no author, no generated-by line, no timestamp of its own.
    expect(cover).not.toMatch(/author|generatedBy|makersnaam/i);
    // "geen logo" reads as no SECOND mark: her own cover drawing opens with the wordmark top-left,
    // which is what `brandMark()` is, and that is the one she drew.
    expect(cover.match(/brandMark\(\)/g) ?? []).toHaveLength(1);
  });

  it("does not grow with the report — the cover reads no widget list", () => {
    /* The mechanical form of "bij tien pagina's ziet het er precies zo uit als bij drie": a cover
       that never touches `meta.widgets` cannot lengthen with one. */
    expect(bodyOf("buildCoverHtml")).not.toContain("meta.widgets");
  });
});
