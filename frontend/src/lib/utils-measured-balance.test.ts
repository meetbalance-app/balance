/**
 * Which stored balances this build may render as a figure (#412, #594).
 *
 * `measuredBalance` is one half of a claim two files make about each other: it says it carries
 * "the same set the server calls COUNTABLE_BALANCE_SOURCES", and nothing compares the two. When
 * `transfers` was added server-side and this list did not move, the fail-closed branch turned every
 * hand-kept savings account the transfer pass had ever topped up into a NaN — an em-dash on the
 * accounts panel, the accounts bar, Safe to spend, the mobile dashboard and two card surfaces, for
 * a balance that had moved by a real payment.
 *
 * So the set is asserted here by NAME rather than by count. A count passes the moment a wrong value
 * replaces a right one, and "length is 4" is exactly the assertion that would have stayed green
 * through the defect above.
 *
 * NOT COVERED, said plainly: that the two lists agree. That needs a check reading both files, and
 * it does not exist — adding a source value still means editing both by hand.
 */
import { describe, expect, it } from "vitest";

import { measuredBalance } from "./utils";

const BALANCE = 1234.56;

describe("measuredBalance", () => {
  it.each(["provider", "transactions", "user", "transfers"] as const)(
    "counts a balance stated by %s",
    (source) => {
      expect(measuredBalance({ balance: BALANCE, balance_source: source })).toBe(BALANCE);
    },
  );

  it("withholds a balance nobody stated", () => {
    expect(measuredBalance({ balance: BALANCE, balance_source: "absent" })).toBeNaN();
  });

  it("counts a row that predates the column", () => {
    // The upgrade rule: an install must not have its net worth blanked by a deploy.
    expect(measuredBalance({ balance: BALANCE, balance_source: null })).toBe(BALANCE);
    expect(measuredBalance({ balance: BALANCE })).toBe(BALANCE);
  });

  it("withholds a positive balance on a card or debt the sync typed, as the server does (#1338)", () => {
    // `card_balance.measured_money`: the wire never established the sign, so the figure is not summed.
    for (const kind of ["card", "debt"]) {
      expect(
        measuredBalance({
          balance: 250,
          balance_source: "provider",
          manual_account_kind: kind,
          is_manual: false,
        }),
      ).toBeNaN();
      // The controls the server keeps too: a negative balance, and an account kept by hand.
      expect(
        measuredBalance({
          balance: -250,
          balance_source: "provider",
          manual_account_kind: kind,
          is_manual: false,
        }),
      ).toBe(-250);
      expect(
        measuredBalance({
          balance: 250,
          balance_source: "user",
          manual_account_kind: kind,
          is_manual: true,
        }),
      ).toBe(250);
    }
    // A settled card sits at a rounding residue, not at zero, and is still counted.
    expect(
      measuredBalance({
        balance: 0.004,
        balance_source: "provider",
        manual_account_kind: "card",
        is_manual: false,
      }),
    ).toBe(0.004);
  });

  it("withholds a source this build has never been taught", () => {
    // Fail-closed is the whole design: a later 'stale' or 'estimated' is refused the day it is
    // first written rather than summed until somebody notices the total drifted.
    expect(
      measuredBalance({
        balance: BALANCE,
        balance_source: "estimated" as unknown as "provider",
      }),
    ).toBeNaN();
  });
});
