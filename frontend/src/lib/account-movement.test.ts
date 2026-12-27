import { describe, expect, it } from "vitest";

import { largestMovements, type MovementRow } from "./account-movement";

/**
 * The order behind "why this balance moved" (#556). Its three terms and their net are the server's
 * since #1850 (`GET /accounts/{id}/flows`, `test_an_accounts_flows_are_three_terms_in_the_base`);
 * what the browser still decides is which rows are the largest.
 */

const row = (amount: number): MovementRow => ({ amount });

/** Her own example: €2.180 in, €1.960 out, €562 to your own savings. */
const HER_MONTH = [row(2180), row(-1100), row(-860), row(-562)];

describe("the largest movements", () => {
  it("orders by magnitude, not by sign", () => {
    expect(largestMovements(HER_MONTH, 3).map((r) => r.amount)).toEqual([2180, -1100, -860]);
  });

  it("does not let an amount that is not a figure decide the order", () => {
    // NaN fails every comparison; a sort that lets it through leaves an order that looks sorted.
    const rows = [row(50), row(Number.NaN), row(-900), row(-100)];
    expect(largestMovements(rows, 4).map((r) => r.amount)).toEqual([-900, -100, 50, Number.NaN]);
  });

  it("answers nothing for an empty period rather than throwing", () => {
    expect(largestMovements([])).toEqual([]);
  });
});
