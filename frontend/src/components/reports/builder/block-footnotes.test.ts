/**
 * The conditions under her §26.1 and §26.2 sentences.
 *
 * Both sentences are claims a report makes about its own arithmetic, and the dangerous version of
 * each is the one that fires when it is not true. So most of these tests assert SILENCE: the
 * majority of blocks owe neither line, and a footnote that appears on the wrong block is worse
 * than no footnote at all — it reassures a reader about exactly the figure they should check.
 */
import { describe, expect, it } from "vitest";

import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";
import {
  appendixPrintsNotMeasured,
  flowCut,
  owesTransferFootnote,
  roundingGap,
} from "./block-footnotes";

function answer(
  totals: Record<string, number> | undefined,
  totalRows: number | undefined,
): ReportResolvedWidget {
  return {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "top_categories_by_spend",
    total_rows: totalRows,
    question: {
      datasource_key: "top_categories_by_spend",
      dimensions: ["category"],
      metrics: ["amount"],
      filters: {},
      from_date: "2026-08-01",
      to_date: "2026-08-31",
      totals,
    },
    dataset: [],
  } as unknown as ReportResolvedWidget;
}

/* Her own worked example (§26.2): three parts of 333,33 under a total of 1.000,00. */
const THIRDS = [{ amount: 333.33 }, { amount: 333.33 }, { amount: 333.33 }];

describe("the rounding line", () => {
  it("says the difference her own example produces", () => {
    const gap = roundingGap(answer({ amount: 1000 }, 3), THIRDS, "amount");
    expect(gap).not.toBeNull();
    expect(gap?.shown).toBeCloseTo(999.99, 2);
    expect(gap?.difference).toBeCloseTo(0.01, 2);
  });

  it("says the same thing when the rows arrive UNROUNDED, which is how they arrive", () => {
    /* THE SHAPE THE PLANNER ACTUALLY SENDS. `THIRDS` above is three rows of 333.33 — already
       rounded, which no datasource returns. On the real payload the raw values sum to exactly the
       stamped total, so a function adding raw values can never find a gap: measured on :3010
       against a ledger planted for her own case, the sheet printed 333,33 three times under a
       total of 1.000,00 and no footnote appeared. The parts are added AS PRINTED now. */
    const raw = [{ amount: 333.33333333 }, { amount: 333.33333333 }, { amount: 333.33333334 }];
    const gap = roundingGap(answer({ amount: 1000 }, 3), raw, "amount");
    expect(gap, "the case her own example describes, in the payload's own shape").not.toBeNull();
    expect(gap?.shown).toBeCloseTo(999.99, 2);
    expect(gap?.difference).toBeCloseTo(0.01, 2);
  });

  it("stays silent when the parts do add up", () => {
    const rows = [{ amount: 400 }, { amount: 600 }];
    expect(roundingGap(answer({ amount: 1000 }, 2), rows, "amount")).toBeNull();
  });

  it("stays silent when the rows were CUT, which is the one that matters", () => {
    /* THE FAILURE THIS FUNCTION EXISTS TO PREVENT. Three of twenty-five rows also fail to add up
       to the total — by 3200, not by a cent — and calling that "afronding" puts a reassuring word
       under the largest unexplained difference on the page. The stamp knows the set is bigger. */
    expect(roundingGap(answer({ amount: 4200 }, 25), THIRDS, "amount")).toBeNull();
  });

  it("stays silent when the gap is too big to be rounding", () => {
    // Complete rows, but 40 cents adrift over three rows. Whatever that is, it is not rounding.
    expect(roundingGap(answer({ amount: 1000.4 }, 3), THIRDS, "amount")).toBeNull();
  });

  it("stays silent when a row could not be measured", () => {
    /* The planner keeps a line it could not convert, with a null amount. Treating that as zero
       would invent a difference and then explain it as rounding — two wrong claims in one line. */
    const rows = [{ amount: 333.33 }, { amount: null }, { amount: 333.33 }];
    expect(roundingGap(answer({ amount: 1000 }, 3), rows, "amount")).toBeNull();
  });

  it("stays silent without a stamped total", () => {
    // Nothing to compare against. Adding the rows up to make one measures the page against itself.
    expect(roundingGap(answer(undefined, 3), THIRDS, "amount")).toBeNull();
    expect(roundingGap(answer({ other: 1000 }, 3), THIRDS, "amount")).toBeNull();
  });

  it("stays silent without a metric to add", () => {
    expect(roundingGap(answer({ amount: 1000 }, 3), THIRDS, undefined)).toBeNull();
  });

  it("allows a bigger gap when there are more rows to have rounded", () => {
    // Twenty rows can be off by up to ten cents between them; four cents is inside that.
    const rows = Array.from({ length: 20 }, () => ({ amount: 10 }));
    const gap = roundingGap(answer({ amount: 200.04 }, 20), rows, "amount");
    expect(gap?.difference).toBeCloseTo(0.04, 2);
  });
});

function widget(type: string, filters: Record<string, unknown> = {}): ReportTemplateWidget {
  return {
    id: "w1",
    type,
    datasource: { key: "profit_loss", dimensions: ["line"], metrics: ["amount"], filters },
    style: {},
  } as unknown as ReportTemplateWidget;
}

describe("the transfer footnote", () => {
  it("is owed by a statement, which leaves the transfer out silently", () => {
    expect(owesTransferFootnote(widget("statement"))).toBe(true);
  });

  it("is owed by a flow that drew the branch", () => {
    expect(owesTransferFootnote(widget("sankey"), { flowShowsOwnAccounts: true })).toBe(true);
  });

  it("is not owed by a flow with no such branch", () => {
    expect(owesTransferFootnote(widget("sankey"), { flowShowsOwnAccounts: false })).toBe(false);
  });

  it("is not owed by a block that includes internal transfers", () => {
    /* The sentence says transfers do NOT count. On a block that counts them it would be false —
       and a false footnote is a worse defect than a missing one, because it is read as a promise. */
    expect(owesTransferFootnote(widget("statement", { exclude_internal: false }))).toBe(false);
  });

  it("is not owed by an ordinary chart", () => {
    expect(owesTransferFootnote(widget("bar"))).toBe(false);
    expect(owesTransferFootnote(widget("table"))).toBe(false);
  });
});

describe("the appendix's F13 line", () => {
  const widget = {
    id: "w1",
    type: "table",
    datasource: { key: "top_categories_by_spend", dimensions: ["category"], metrics: ["expense"] },
  } as unknown as ReportTemplateWidget;
  const columns = ["category", "expense"];

  it("is owed when an asked-for figure is a hole in one of the six printed rows", () => {
    const rows = [
      { category: "Groceries", expense: 120 },
      { category: "Abroad", expense: null },
    ];
    expect(appendixPrintsNotMeasured([{ widget, rows, columns }])).toBe(true);
  });

  it("stays silent when every printed figure is a figure — a zero is a measurement", () => {
    const rows = [{ category: "Groceries", expense: 0 }];
    expect(appendixPrintsNotMeasured([{ widget, rows, columns }])).toBe(false);
  });

  it("stays silent for a hole in a row the appendix does not print (the seventh)", () => {
    const rows = [
      ...Array.from({ length: 6 }, (_, index) => ({ category: `c${index}`, expense: index })),
      { category: "Abroad", expense: null },
    ];
    expect(appendixPrintsNotMeasured([{ widget, rows, columns }])).toBe(false);
  });

  it("stays silent for a missing LABEL, which prints a hyphen and not the mark", () => {
    const rows = [{ category: null, expense: 120 }];
    expect(appendixPrintsNotMeasured([{ widget, rows, columns }])).toBe(false);
  });
});

describe("the flow's slice line", () => {
  const rows = (count: number) => Array.from({ length: count }, () => ({}));

  it("names the slice when the datasource held more rows than the page was given", () => {
    /* 480 rows of month × category cut to the 200 the properties panel stamps on a source switch
       — the case #737 measured. The stamp is deliberately present and deliberately unread: on a
       flow it is not the income side (see `flowCut`). */
    const cut = flowCut(answer({ amount: 15600 }, 480), rows(200));
    expect(cut).toEqual({ shown: 200, total: 480 });
  });

  it("stays silent when every row arrived", () => {
    expect(flowCut(answer({ amount: 15600 }, 17), rows(17))).toBeNull();
  });

  it("stays silent on a payload that predates the count, rather than guessing", () => {
    expect(flowCut(answer({ amount: 15600 }, undefined), rows(17))).toBeNull();
    expect(flowCut(undefined, rows(17))).toBeNull();
  });
});
