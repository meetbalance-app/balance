import { describe, expect, it } from "vitest";

import { columnKind, polarityInk } from "./report-column-kinds";

/**
 * The client half of the designer's decision 2 of 10 September 2026 — age of money as a report
 * block, and the three things about it that are not money.
 *
 * The arithmetic lives on the server and is measured there. What can go wrong HERE is notation: a
 * printed report puts a euro sign on anything it has not been told otherwise about, so a household
 * spending thirty-four-day-old money would read "€ 34,00" under its own line. That defect has
 * happened once already, to `utilization_pct`, and it is what `report-column-kinds.ts` exists for.
 */
describe("age of money is not money", () => {
  it("is a count of days rather than an amount", () => {
    expect(columnKind("age_days")).toBe("count");
    /* The other way round is the case that would pass by accident: money is the DEFAULT, so a key
       nobody listed is money. Asserting only the line above would also pass on a file where every
       key returned "count". */
    expect(columnKind("net_worth")).toBe("money");
  });

  it("claims no direction, because it has none", () => {
    /* Twenty days is not "good" and ten is not "bad" — a household saving for a house and one
       living on last week's pay are two households, not a score. Painting it green because the
       number is positive would be the polarity defect the module's own header describes. */
    expect(polarityInk("age_days", 34)).toBe("");
    expect(polarityInk("age_days", 3)).toBe("");
    // One-directional money columns take no ink either (her F5); only a signed column colours.
    expect(polarityInk("expense", 3415.37)).toBe("");
    expect(polarityInk("expenses", 120)).toBe("");
    expect(polarityInk("income", 120)).toBe("");
    expect(polarityInk("net", -120)).toBe("text-expense");
    expect(polarityInk("net", 120)).toBe("text-income");
  });
});
