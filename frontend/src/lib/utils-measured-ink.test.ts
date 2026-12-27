/**
 * The ink of a figure that may print as the not-measured dash — her F13 (#1458).
 *
 * A withheld figure has no direction, so its dash stands in the muted ink whatever ink its caller
 * would give the figure; a measured one keeps the caller's ink, zero included, because zero is a
 * measurement. The third case ties the ink to the formatter: muted exactly where the dash prints.
 */
import { describe, expect, it } from "vitest";

import { NOT_MEASURED, formatEur, measuredInk } from "./utils";

const WITHHELD = [null, undefined, Number.NaN, Number.POSITIVE_INFINITY];

describe("measuredInk", () => {
  it("gives a withheld figure the muted ink, whichever ink the caller chose", () => {
    for (const value of WITHHELD) {
      expect(measuredInk(value, "text-expense")).toBe("text-text-muted");
      expect(measuredInk(value, "text-income")).toBe("text-text-muted");
    }
  });

  it("keeps the caller's ink on a measured figure, zero included", () => {
    expect(measuredInk(-120, "text-expense")).toBe("text-expense");
    expect(measuredInk(0, "text-text-primary")).toBe("text-text-primary");
    expect(measuredInk(1_230, "text-income")).toBe("text-income");
  });

  it("turns muted exactly where the formatter prints the dash", () => {
    for (const value of [...WITHHELD, 0, -1, 42]) {
      const dash = formatEur(value) === NOT_MEASURED;
      expect(measuredInk(value, "text-expense")).toBe(dash ? "text-text-muted" : "text-expense");
    }
  });
});
