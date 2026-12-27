import { describe, expect, it } from "vitest";

import type { TransactionRead } from "@/lib/types";
import { candidateSearchText } from "./receipt-inbox";

/**
 * THE AMOUNT A RECEIPT IS SEARCHED BY, ON ITS CURRENCY'S GRID (#1906).
 *
 * The search text wrote every amount with `toFixed(2)`: a yen amount got cents it does not have,
 * and a dinar amount lost its last fil, so a reader typing the "12.345" printed on a Kuwaiti
 * receipt found no transaction at all.
 */
function tx(amount: number, currency: string): TransactionRead {
  return {
    id: "t1",
    booking_date: "2026-09-12",
    amount,
    currency,
    description: "Receipt",
    counterparty_name: "Shop",
  } as unknown as TransactionRead;
}

describe("the receipt search text", () => {
  it("writes a yen amount without cents", () => {
    const text = candidateSearchText(tx(-1200, "JPY"));
    expect(text.split(" ")).toContain("-1200");
    expect(text.split(" ")).toContain("1200");
    expect(text).not.toContain("1200.00");
  });

  it("keeps a dinar amount's third decimal, so the receipt's own figure finds it", () => {
    const text = candidateSearchText(tx(-12.345, "KWD"));
    expect(text.split(" ")).toContain("-12.345");
    expect(text).toContain("12.345");
  });

  it("writes a euro amount to the cent, as before", () => {
    const text = candidateSearchText(tx(-41.8, "EUR"));
    expect(text.split(" ")).toContain("-41.80");
    expect(text.split(" ")).toContain("41.80");
  });
});
