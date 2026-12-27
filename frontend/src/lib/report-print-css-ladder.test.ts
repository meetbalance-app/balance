/**
 * THE MAILED ROUTE'S STYLESHEET IS ON HER LADDER.
 *
 * `check-type-ladder.mjs` sweeps `.tsx`, where type is written; the stylesheet the scheduled send
 * is printed with lives in a template literal in a `.ts` file and was seen by no gate. Measured 13
 * September (status readers, rang1 row 81, TOETS M6c): a 20px heading and 8pt / 7.5pt / 35pt /
 * 10.5pt / 8.5pt / 18pt / 12pt — eleven sizes, none a rung of her twelve (A15). This is the gate
 * for that file, the way `report-print-css-cascade.test.ts` is for shadowing: every `font-size`
 * the finisher writes is a rung, with the one exception M6c registers — the cover's wordmark is a
 * mark and not a rung (16px Lora 600).
 */
import { describe, expect, it } from "vitest";

import { BUILDER_LADDER } from "../../scripts/check-type-ladder.mjs";
import { buildPrintCss, parseLabels, type ReportMeta } from "./report-pdf-finish";

const META: ReportMeta = {
  template: "Household cashflow",
  generatedAt: "2026-08-29 09:00",
  title: "Household cashflow",
  subtitle: "A test fixture",
  period: "1 – 31 January 2026",
  domain: "balance.local",
  fxEstimate: "CHF",
  cover: "on",
  paper: "a4",
  widgets: [{ title: "Money flow" }],
  labels: {},
  filterLine: "Filter: without Business account",
  filtered: "filtered",
  accounts: "Current account",
  accountsLabel: "Accounts in this report",
};

const WORDMARK = /\.rpt-cover\s+\.bm-word/;

function toPx(value: number, unit: string): number {
  if (unit === "pt") return Math.round((value * 96) / 72 / 0.01) * 0.01;
  if (unit === "mm") return Math.round((value * 96) / 25.4 / 0.01) * 0.01;
  return value;
}

describe("the mailed route's type", () => {
  it("writes every font-size as a rung of her twelve, the wordmark aside", () => {
    const css = buildPrintCss(META, parseLabels({}));
    const found: { selector: string; px: number }[] = [];
    const rule = /([^{}]+)\{([^}]*)\}/g;
    let block: RegExpExecArray | null;
    while ((block = rule.exec(css)) !== null) {
      const selector = block[1]!.trim();
      const size = /font-size:\s*([\d.]+)(px|pt|mm)/g;
      let hit: RegExpExecArray | null;
      while ((hit = size.exec(block[2]!)) !== null) {
        found.push({ selector, px: toPx(Number(hit[1]), hit[2]!) });
      }
    }
    // An empty scan would be green for the wrong reason ("lege vervanging leest als gedaan").
    expect(found.length, "the stylesheet sets type in at least ten places").toBeGreaterThanOrEqual(
      10,
    );
    const offLadder = found.filter(
      ({ selector, px }) => !BUILDER_LADDER.has(px) && !(WORDMARK.test(selector) && px === 16),
    );
    expect(
      offLadder.map(({ selector, px }) => `${selector.replace(/\s+/g, " ")} → ${px}px`),
      "every size on the mailed route is a rung (A15), the cover's wordmark aside (M6c)",
    ).toEqual([]);
    // And the exception is really the wordmark: the scan saw it.
    expect(found.some(({ selector, px }) => WORDMARK.test(selector) && px === 16)).toBe(true);
  });
});
