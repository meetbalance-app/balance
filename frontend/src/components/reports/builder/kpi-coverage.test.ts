/**
 * The condition under her coverage sentence, case by case. As with the two lines in
 * `block-footnotes.test.ts`, most of these assert SILENCE: the sentence that fires when it is not
 * true reassures a reader about exactly the figure they should check.
 */
import { describe, expect, it } from "vitest";

import type { ReportResolvedWidget } from "@/lib/types";
import { coverageOfLargest } from "./kpi-coverage";

function answer(
  totals: Record<string, number> | undefined,
  totalRows: number | undefined,
): ReportResolvedWidget {
  return {
    widget_id: "w1",
    widget_type: "custom_kpi",
    datasource_key: "top_merchants_by_volume",
    total_rows: totalRows,
    question: {
      datasource_key: "top_merchants_by_volume",
      dimensions: ["merchant"],
      metrics: ["amount"],
      filters: { limit: 500 },
      from_date: "2026-08-01",
      to_date: "2026-08-31",
      totals,
    },
    dataset: [],
  } as unknown as ReportResolvedWidget;
}

/* Four counterparties, 1.000 in all; the largest two hold 800 of it. Deliberately NOT in rank
   order: the planner applies the reader's sort before it cuts, so the rows arrive however she
   sorted them. */
const ROWS = [
  { merchant: "Albert Heijn", amount: 300 },
  { merchant: "Bol", amount: 50 },
  { merchant: "Jumbo", amount: 500 },
  { merchant: "NS", amount: 150 },
];

describe("coverageOfLargest", () => {
  it("says what the largest N hold of the stamped whole, ranked here rather than trusted", () => {
    const coverage = coverageOfLargest(answer({ amount: 1000 }, 4), ROWS, "amount", 2);
    expect(coverage?.n).toBe(2);
    expect(coverage?.share).toBeCloseTo(80, 6);
  });

  it("says nothing without a stamped whole — the page cannot make one from the rows", () => {
    expect(coverageOfLargest(answer(undefined, 4), ROWS, "amount", 2)).toBeNull();
    expect(coverageOfLargest(answer({ amount: 0 }, 4), ROWS, "amount", 2)).toBeNull();
  });

  it("says nothing when the planner cut rows: the largest of a slice are not the largest", () => {
    expect(coverageOfLargest(answer({ amount: 4000 }, 312), ROWS, "amount", 2)).toBeNull();
  });

  it("says nothing when N reaches the count: 'the largest 4 cover 100%' is not a finding", () => {
    expect(coverageOfLargest(answer({ amount: 1000 }, 4), ROWS, "amount", 4)).toBeNull();
    expect(coverageOfLargest(answer({ amount: 1000 }, 4), ROWS, "amount", 20)).toBeNull();
  });

  it("takes no N that is not a whole number above zero", () => {
    for (const top of [0, -1, 2.5, "2", undefined, null]) {
      expect(coverageOfLargest(answer({ amount: 1000 }, 4), ROWS, "amount", top)).toBeNull();
    }
  });

  it("refuses a hole, a column that crosses zero, and a ratio", () => {
    const withHole = [...ROWS.slice(0, 3), { merchant: "NS", amount: null }];
    expect(coverageOfLargest(answer({ amount: 1000 }, 4), withHole, "amount", 2)).toBeNull();
    const signed = [...ROWS.slice(0, 3), { merchant: "NS", amount: -150 }];
    expect(coverageOfLargest(answer({ amount: 700 }, 4), signed, "amount", 2)).toBeNull();
    const ratios = ROWS.map((row) => ({ merchant: row.merchant, utilization_pct: row.amount }));
    expect(
      coverageOfLargest(answer({ utilization_pct: 1000 }, 4), ratios, "utilization_pct", 2),
    ).toBeNull();
  });
});
