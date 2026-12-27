/**
 * What stands under a series name in the caption, and where that figure comes from.
 *
 * Her §12 makes the legend carry the value, and her §25 makes the legend the caption — so the
 * figure here is read twice: once by a reader looking at the sheet and once by a screen reader
 * being told what the chart says. A legend figure that is the sum of the drawn rows, on a chart
 * whose rows were cut, is therefore wrong in both readings at once and looks right in neither.
 */
import { describe, expect, it } from "vitest";

import type { ReportResolvedWidget } from "@/lib/types";
import { legendSeries } from "./series-legend";

const upper = (key: string) => key.toUpperCase();

function answer(
  totals: Record<string, number> | undefined,
  totalRows: number | undefined,
): ReportResolvedWidget {
  return {
    widget_id: "w1",
    widget_type: "bar",
    datasource_key: "income_vs_expense_trend",
    total_rows: totalRows,
    question: {
      datasource_key: "income_vs_expense_trend",
      dimensions: ["month"],
      metrics: ["income", "expense"],
      filters: {},
      from_date: "2026-01-01",
      to_date: "2026-12-31",
      totals,
    },
    dataset: [],
  } as unknown as ReportResolvedWidget;
}

const THREE_MONTHS = [
  { month: "2026-01", income: 100, expense: 60 },
  { month: "2026-02", income: 120, expense: 70 },
  { month: "2026-03", income: 130, expense: 80 },
];

describe("the caption's figures", () => {
  it("prefers the stamped total, which is measured over the whole set", () => {
    /* The three drawn months come to 350, but the stamp says the year came to 1400. Under a
       series name on a chart of twelve months showing three, 350 is a number about a slice. */
    const legend = legendSeries(
      answer({ income: 1400, expense: 900 }, 12),
      THREE_MONTHS,
      ["income", "expense"],
      upper,
    );
    expect(legend.map((e) => e.value)).toEqual([1400, 900]);
    expect(legend.map((e) => e.label)).toEqual(["INCOME", "EXPENSE"]);
  });

  it("adds the rows up when nothing was cut and no stamp came back", () => {
    const legend = legendSeries(answer(undefined, 3), THREE_MONTHS, ["income"], upper);
    expect(legend[0]?.value).toBe(350);
  });

  it("refuses rather than adding up a slice", () => {
    /* THE ONE THIS FILE EXISTS FOR. Twelve months in the set, three on the page, no stamp: there
       is no honest figure for the series, and 350 under a name that means the year is a lie a
       reader has no way of catching. The mark for "nobody measured this" is the answer. */
    const legend = legendSeries(answer(undefined, 12), THREE_MONTHS, ["income"], upper);
    expect(legend[0]?.value).toBeNull();
  });

  it("refuses when one row could not be measured", () => {
    const rows = [{ income: 100 }, { income: null }, { income: 130 }];
    expect(legendSeries(answer(undefined, 3), rows, ["income"], upper)[0]?.value).toBeNull();
  });

  it("refuses on an empty dataset rather than claiming a zero", () => {
    // Zero is a measurement; "there were no rows to add" is not one, and they print differently.
    expect(legendSeries(answer(undefined, 0), [], ["income"], upper)[0]?.value).toBeNull();
  });

  /* MEASURED ON :3010, 2 September. `net_worth_history` answers with `totals: {}` — the planner
     will not total a stock, because a run of month-end balances has no sum — and this function
     added its eighteen rows together, so the sheet printed `Vermogen  € 934.321,27` under a chart
     whose last point is € 289.764,93. The repair then was the mark; her ruling of 10 September
     ("met de huidige waarde eruit gelicht") is the last point, and from 2 to 13 September the
     sheet printed `Vermogen —` on every preset with the line — measured, fourteen of fourteen. */
  it("reads a stock series at its last point, never as a sum and never as a mark", () => {
    const rows = [{ net_worth: 27624.19 }, { net_worth: 158000 }, { net_worth: 289764.93 }];
    const stock = legendSeries(answer({}, 3), rows, ["net_worth"], upper);
    expect(stock[0]?.value).toBe(289764.93);
    // A stamp cannot overrule a reading: the planner stamps none, and one that did would be a sum.
    expect(
      legendSeries(answer({ net_worth: 475389.12 }, 3), rows, ["net_worth"], upper)[0]?.value,
    ).toBe(289764.93);
  });

  it("keeps the mark on a stock series whose run was cut — the last drawn row is not the latest", () => {
    const rows = [{ net_worth: 27624.19 }, { net_worth: 158000 }, { net_worth: 289764.93 }];
    expect(legendSeries(answer({}, 12), rows, ["net_worth"], upper)[0]?.value).toBeNull();
  });

  it("still adds up a payload from before the planner stamped anything", () => {
    // `totals: undefined` is an archived answer with no opinion, and the sum is all anyone has.
    const rows = [{ income: 100 }, { income: 30 }];
    expect(legendSeries(answer(undefined, 2), rows, ["income"], upper)[0]?.value).toBe(130);
  });

  /* A stamp that names OTHER keys still refuses this one: the object is the planner's whole
     answer, so a key missing from it was left out on purpose. */
  it("refuses a key the stamp leaves out even when it stamps its siblings", () => {
    const rows = [
      { income: 100, ratio: 2 },
      { income: 30, ratio: 3 },
    ];
    const legend = legendSeries(answer({ income: 130 }, 2), rows, ["income", "ratio"], upper);
    expect(legend[0]?.value).toBe(130);
    expect(legend[1]?.value).toBeNull();
  });

  it("keeps the caller's order, which is the order the chart draws", () => {
    const legend = legendSeries(
      answer({ income: 1400, expense: 900 }, 12),
      THREE_MONTHS,
      ["expense", "income"],
      upper,
    );
    expect(legend.map((e) => e.key)).toEqual(["expense", "income"]);
  });
});
