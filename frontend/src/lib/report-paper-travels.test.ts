/**
 * PAPER TRAVELS WITH THE REPORT (her §4, §13) — the mailed route's half.
 *
 * Measured 14 September 2026: the studio held the paper size in its own state, so a scheduled
 * send of a Letter report printed A4 — the finisher read `data-report-paper` off the print
 * target, which the mailed route never set, and the cover was hard-coded to 210 × 297 mm. Now
 * the config carries `paper` and `cover`, the render wrapper writes them above the document, the
 * finisher reads them off the nearest carrier, and the cover takes the page's own size.
 */
import { describe, expect, it } from "vitest";

import { buildPrintCss, parseLabels, readReportMeta, type ReportMeta } from "./report-pdf-finish";

const META: ReportMeta = {
  template: "Household cashflow",
  generatedAt: "2026-08-29 09:00",
  title: "Household cashflow",
  subtitle: "",
  period: "1 – 31 January 2026",
  domain: "balance.local",
  fxEstimate: "",
  cover: "on",
  paper: "letter",
  widgets: [{ title: "Money flow" }],
  labels: {},
  filterLine: "",
  filtered: "",
  accounts: "",
  accountsLabel: "",
};

describe("paper on the mailed route", () => {
  it("sizes the page AND the cover to Letter when the report says Letter", () => {
    const css = buildPrintCss(META, parseLabels({}));
    expect(css).toMatch(/size:\s*Letter;/);
    const cover = css.match(/\.rpt-cover\s*\{[^}]*\}/)?.[0] ?? "";
    // 8.5 × 11 in — never the A4 millimetres under a Letter page rule.
    expect(cover).toMatch(/width:\s*215\.9mm/);
    expect(cover).toMatch(/height:\s*279\.4mm/);
    expect(cover).not.toMatch(/297mm/);
  });

  it("keeps A4 for a report that never chose", () => {
    const css = buildPrintCss({ ...META, paper: "" }, parseLabels({}));
    expect(css).toMatch(/size:\s*A4;/);
    const cover = css.match(/\.rpt-cover\s*\{[^}]*\}/)?.[0] ?? "";
    expect(cover).toMatch(/width:\s*210mm/);
    expect(cover).toMatch(/height:\s*297mm/);
  });

  it("reads paper and cover off the nearest carrier above the print target", () => {
    /* The render wrapper (`report-template-print.tsx`) owns the attributes on the mailed route;
       the studio's export sets them on the clone's root. One reader serves both. */
    document.body.innerHTML = `<main data-report-paper="letter" data-report-cover="off">
         <div id="report-builder-print-target" data-report-template="T"></div>
       </main>`;
    const meta = readReportMeta();
    expect(meta?.paper).toBe("letter");
    expect(meta?.cover).toBe("off");
  });
});
