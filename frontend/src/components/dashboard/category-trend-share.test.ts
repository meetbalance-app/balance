/**
 * #762 · "Boodschappen alleen is 40%" waits for a second month.
 *
 * THE DEFECT, measured on a day-one instance (30 August 2026): one account, six transactions, three
 * days. The card printed a share of the YEAR out of a single receipt of € 62, beside the word for
 * the year. The share is not wrong arithmetic — it is a claim the ledger cannot carry yet.
 *
 * AND THE FLOOR DOES NOT BUY WHAT IT LOOKS LIKE IT BUYS, which is why it is tested with the
 * measurement beside it rather than as a bare number: 20,000 simulated ledgers say the share still
 * moves 4.1 percentage points on average at two months (worst 19.3; a third of them move more than
 * 5 points). It settles around six. Two months removes the day-one untruth, not the imprecision —
 * so if this floor is ever raised, this file is where the reason already is.
 */
import { describe, expect, it } from "vitest";

import { SHARE_MIN_MONTHS, topShareClaim } from "./category-trend-share";

describe("the share waits for a second month", () => {
  it("holds the floor the card already keeps for the ribbon's direction", () => {
    expect(SHARE_MIN_MONTHS).toBe(2);
  });

  it("says nothing on a ledger of one month, however large the numbers are", () => {
    expect(topShareClaim(62, 157, 1)).toBeNull();
    expect(topShareClaim(9_000, 20_000, 1)).toBeNull();
  });

  it("speaks from the second month on", () => {
    expect(topShareClaim(62, 157, 2)).toBe(39);
    expect(topShareClaim(9_000, 20_000, 6)).toBe(45);
  });

  /**
   * A SHARE OF NOTHING IS NOT "0%". It is no share, and "alone is 0%" beside a category name is an
   * answer where the card has none — the same class of sentence this issue is about, one size
   * smaller.
   */
  it("returns nothing rather than zero when there is nothing to take a share of", () => {
    expect(topShareClaim(0, 157, 6)).toBeNull();
    expect(topShareClaim(62, 0, 6)).toBeNull();
    expect(topShareClaim(62, -100, 6)).toBeNull();
    expect(topShareClaim(null, 157, 6)).toBeNull();
    expect(topShareClaim(undefined, 157, 6)).toBeNull();
  });

  it("refuses a figure that is not a number at all, rather than printing NaN%", () => {
    expect(topShareClaim(Number.NaN, 157, 6)).toBeNull();
    expect(topShareClaim(62, Number.NaN, 6)).toBeNull();
    expect(topShareClaim(62, Number.POSITIVE_INFINITY, 6)).toBeNull();
  });
});
