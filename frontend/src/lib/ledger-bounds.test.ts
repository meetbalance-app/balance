/**
 * AN EMPTY LEDGER BEGINS TODAY — #765 §4. Measured on a fresh install (30 August 2026): the *All*
 * chip opened a window from 2000, both date fields took `min="2000-01-01"`, and ← stepped back
 * through empty months forever, because "no earliest month" was read as "no bound".
 */
import { describe, expect, it } from "vitest";

import { isWholeMonth, ledgerBounds } from "./ledger-bounds";

describe("where the ledger begins", () => {
  it("stops at today when the ledger is empty: no window into 2000, no step back", () => {
    const bounds = ledgerBounds({ earliest: null }, "2026-09", "2026-09-21");
    expect(bounds.earliestMonth).toBeNull();
    expect(bounds.earliestDate).toBe("2026-09-21");
    expect(bounds.canGoPrevMonth).toBe(false);
  });

  it("reads the ledger's own first day, and steps back to its month and no further", () => {
    const at = (month: string) => ledgerBounds({ earliest: "2024-03-12" }, month, "2026-09-21");
    expect(at("2026-09").earliestMonth).toBe("2024-03");
    expect(at("2026-09").earliestDate).toBe("2024-03-12");
    expect(at("2026-09").canGoPrevMonth).toBe(true);
    expect(at("2024-03").canGoPrevMonth).toBe(false);
  });

  it("does not disable the stepper while the range is still loading", () => {
    expect(ledgerBounds(undefined, "2026-09", "2026-09-21").canGoPrevMonth).toBe(true);
  });
});

describe("a whole month, as the server names it (#1744)", () => {
  it("is whole from the first whole month on, by month or by any day of it", () => {
    expect(isWholeMonth("2025-04-01", "2025-03")).toBe(false);
    expect(isWholeMonth("2025-04-01", "2025-04")).toBe(true);
    expect(isWholeMonth("2025-04-01", "2025-04-30")).toBe(true);
    expect(isWholeMonth("2025-04-01", "2026-01")).toBe(true);
  });

  it("proves no month without an answer or without a booking", () => {
    expect(isWholeMonth(undefined, "2026-09")).toBe(false);
    expect(isWholeMonth(null, "2026-09")).toBe(false);
  });
});
