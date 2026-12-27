import { describe, expect, it } from "vitest";

import { isSubtotalRow } from "./report-column-kinds";

/**
 * The client half of the one skip the planner's `_metric_totals` makes: a row whose `kind` is
 * "total" is the datasource's own subtotal, never a part of a sum (#788, rule 41).
 */
describe("a statement's own subtotal", () => {
  it("is the row whose kind is total, and only that row", () => {
    expect(isSubtotalRow({ group: "income", kind: "total", label: "Total income" })).toBe(true);
    /* The other way round is the case that would pass by accident: a predicate answering true for
       every row would pass the line above too. */
    expect(isSubtotalRow({ group: "income", kind: "line", label: "Salary" })).toBe(false);
    expect(isSubtotalRow({ category: "Rent", expense: 1840 }), "a row with no kind").toBe(false);
  });
});
