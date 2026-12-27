/**
 * Her §26.4, case by case: "Vergelijken met nul heeft geen antwoord."
 *
 * The five rows of her own table in `Balance - cijfers die kloppen.dc.html` are the five tests
 * below, in her order and with her numbers. The three she forbids by name — ∞, +100%, "new" —
 * get a test of their own, because a rule stated as a prohibition is only kept if something asks
 * for the forbidden thing and is refused.
 */
import { describe, expect, it } from "vitest";

import { COMPARISON_FACTOR_FROM, comparisonOf } from "./utils";

describe("her five cases", () => {
  it("divides when there is something to divide by", () => {
    expect(comparisonOf(-12.4, 2480)).toEqual({ kind: "percent", value: -12.4 });
  });

  it("refuses the division when the previous period was zero", () => {
    /* The absolute difference is not invented here: with a previous of zero, this period's own
       amount IS the difference, and it already stands in the column beside this one. */
    expect(comparisonOf(null, 0)).toEqual({ kind: "undivided" });
  });

  it("says there is no comparison when the previous period is outside the data", () => {
    expect(comparisonOf(null, null)).toEqual({ kind: "none" });
    expect(comparisonOf(12, undefined)).toEqual({ kind: "none" });
  });

  it("refuses it again for zero to zero — nothing changed and nothing to divide", () => {
    expect(comparisonOf(null, 0)).toEqual({ kind: "undivided" });
  });

  it("becomes a factor above 999%: € 84,00 → € 1.260,00 is ×15", () => {
    const pct = ((1260 - 84) / 84) * 100; // 1400%
    expect(comparisonOf(pct, 84)).toEqual({ kind: "factor", times: 15 });
  });
});

describe("the three she forbids by name", () => {
  it("never returns infinity, whatever the backend hands it", () => {
    expect(comparisonOf(Number.POSITIVE_INFINITY, 0.001)).toEqual({ kind: "undivided" });
    expect(comparisonOf(Number.NaN, 100)).toEqual({ kind: "undivided" });
  });

  it("does not turn a first-ever value into +100%", () => {
    /* This is the shape that produces it: previous 0, current 250. A naive `delta / previous`
       is infinite and a naive `delta / current` is +100%, and both are answers to a question
       nobody asked. */
    expect(comparisonOf(null, 0)).toEqual({ kind: "undivided" });
  });

  it("has no 'new' state to fall into", () => {
    const kinds = new Set(
      [
        comparisonOf(5, 100),
        comparisonOf(null, 0),
        comparisonOf(null, null),
        comparisonOf(5000, 10),
      ].map((c) => c.kind),
    );
    expect([...kinds].sort()).toEqual(["factor", "none", "percent", "undivided"]);
  });
});

describe("the boundary of the factor", () => {
  it("keeps a percentage at exactly 999 and takes the factor just above it", () => {
    expect(comparisonOf(COMPARISON_FACTOR_FROM, 10).kind).toBe("percent");
    expect(comparisonOf(COMPARISON_FACTOR_FROM + 0.1, 10).kind).toBe("factor");
  });

  it("leaves a large DECREASE as a percentage — it can never pass the ceiling", () => {
    /* A fall bottoms out at −100%, so the factor rule is one-sided by arithmetic rather than by
       a condition somebody has to remember. */
    expect(comparisonOf(-100, 2480)).toEqual({ kind: "percent", value: -100 });
  });
});
