/**
 * The phone's over-budget boundary, at every point that matters (#532, #1255).
 *
 * Two faults in one expression once pointed opposite ways: `Math.round` before the comparison
 * sent 99.5% over the line, and `>= 100` marked a budget spent to the cent as overspent. Since
 * #1255 the decision is the BOARD's — the envelope's own available below zero — and no percentage
 * is asked at all; the source-read below is what pins that, since no value passed to the helper
 * can see how the screen computed it.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { isOverEnvelope } from "@/lib/budget-boundary";

const SOURCE = readFileSync(
  join(process.cwd(), "src/components/mobile/screens/mobile-dashboard.tsx"),
  "utf8",
);

describe("the phone's budget boundary", () => {
  it("calls an envelope spent to the cent spent, not overspent", () => {
    // #459's ruling, one screen further out.
    expect(isOverEnvelope(0)).toBe(false);
  });

  it("leaves half a cent of room, as the board does", () => {
    expect(isOverEnvelope(-0.004)).toBe(false);
    expect(isOverEnvelope(0.004)).toBe(false);
  });

  it("marks what went past the ceiling", () => {
    expect(isOverEnvelope(-0.01)).toBe(true);
  });

  it("does not call a figure the server withheld over", () => {
    expect(isOverEnvelope(null)).toBe(false);
    expect(isOverEnvelope(undefined)).toBe(false);
  });

  it("hands the decision the envelope's available, never a percentage", () => {
    // The rounded percentage is what the reader sees; it must not be what the decision reads.
    // A value test cannot catch this — the helper answers correctly for whatever it is given.
    expect(SOURCE).toContain("isOverEnvelope(e.available_amount)");
    expect(
      SOURCE.includes("budget_used_pct"),
      "the phone reads the board's rows; the breakdown's percentage has no place on it",
    ).toBe(false);
  });
});
