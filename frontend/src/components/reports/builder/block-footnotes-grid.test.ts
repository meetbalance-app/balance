/**
 * HER §26.2 LINE ON THE GRID OF THE REPORT'S CURRENCY (#1906).
 *
 * `roundingGap` added the printed parts to the cent whatever the currency: on a yen report three
 * thirds of ¥1,000 print as ¥333 each, and the line said the parts add up to ¥999.99 with a
 * difference of ¥0.01 — two figures no yen page can print. On a dinar report the parts print to the
 * fil, 333.333, and the line said 999.99 with 0.01 where the page shows 999.999 and 0.001.
 */
import { afterEach, describe, expect, it } from "vitest";

import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import type { ReportResolvedWidget } from "@/lib/types";
import { roundingGap } from "./block-footnotes";

afterEach(() => {
  setInstallationRegion(DEFAULT_REGION);
});

function answer(total: number, rows: number): ReportResolvedWidget {
  return {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "top_categories_by_spend",
    total_rows: rows,
    question: {
      datasource_key: "top_categories_by_spend",
      dimensions: ["category"],
      metrics: ["amount"],
      filters: {},
      from_date: "2026-08-01",
      to_date: "2026-08-31",
      totals: { amount: total },
    },
    dataset: [],
  } as unknown as ReportResolvedWidget;
}

/* Her own worked example, in the shape the planner sends: three unrounded thirds of 1,000. */
const THIRDS = [{ amount: 333.33333333 }, { amount: 333.33333333 }, { amount: 333.33333334 }];

describe("the rounding line on the currency's grid", () => {
  it("adds a yen report's parts in whole yen", () => {
    const gap = roundingGap(answer(1000, 3), THIRDS, "amount", "JPY");
    expect(gap?.shown).toBe(999);
    expect(gap?.difference).toBe(1);
  });

  it("adds a dinar report's parts to the fil", () => {
    const gap = roundingGap(answer(1000, 3), THIRDS, "amount", "KWD");
    expect(gap?.shown).toBeCloseTo(999.999, 3);
    expect(gap?.difference).toBeCloseTo(0.001, 3);
  });

  it("stays silent on a yen report whose parts are whole yen, a cent apart from nothing", () => {
    /* Parts that print as whole yen and add up to the total owe no line, even when the raw values
       carry a stray hundredth: ¥400.004 prints as ¥400. */
    const rows = [{ amount: 400.004 }, { amount: 599.996 }];
    expect(roundingGap(answer(1000, 2), rows, "amount", "JPY")).toBeNull();
  });

  it("says nothing on a yen report for a gap a yen page cannot print", () => {
    // Two whole-yen parts under a total a hundredth off: not a yen the reader could ever see.
    const rows = [{ amount: 400 }, { amount: 600 }];
    expect(roundingGap(answer(1000.01, 2), rows, "amount", "JPY")).toBeNull();
  });

  it("reads the installation's base when no currency is named", () => {
    setInstallationRegion({ ...DEFAULT_REGION, country: "JP", chosen: true, baseCurrency: "JPY" });
    const gap = roundingGap(answer(1000, 3), THIRDS, "amount");
    expect(gap?.shown).toBe(999);
  });

  it("adds each part as the page prints it, half a cent rounding away from zero", () => {
    /* `formatEur` prints 1.045 as €1.05: `Intl` rounds the shortest decimal half away from zero.
       `toFixed(2)` rounds the binary value, 1.04499…, to 1.04, and the line then said the parts
       add up to €3.08 under rows that read €1.05, €1.05 and €1.00. */
    const rows = [{ amount: 1.045 }, { amount: 1.045 }, { amount: 1.0 }];
    const gap = roundingGap(answer(3.09, 3), rows, "amount", "EUR");
    expect(gap?.shown).toBeCloseTo(3.1, 2);
    expect(gap?.difference).toBeCloseTo(-0.01, 2);
    const negative = roundingGap(
      answer(-3.09, 3),
      rows.map((row) => ({ amount: -row.amount })),
      "amount",
      "EUR",
    );
    expect(negative?.shown).toBeCloseTo(-3.1, 2);
  });

  it("keeps the euro report to the cent, as before", () => {
    const gap = roundingGap(answer(1000, 3), THIRDS, "amount", "EUR");
    expect(gap?.shown).toBeCloseTo(999.99, 2);
    expect(gap?.difference).toBeCloseTo(0.01, 2);
  });
});
