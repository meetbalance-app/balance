/**
 * `daysUntil` COUNTS FROM THE INSTALLATION'S DAY, NOT THE BROWSER'S (#1834).
 *
 * Measured at #1799: it read "today" and the target's day off the browser's own calendar, so a
 * reader in another zone than the installation was a day off around midnight — a consent "ends in
 * 0 days" that has a day left, a sync "2 days ago" that was yesterday. Here the installation is in
 * New York and the browser in Amsterdam summer time (and the runner in UTC): at 00:30 UTC on 1
 * October the browser's calendar already says 1 October while New York still has 30 September.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { readInAmsterdamSummer } from "@/test/reader-clock";

import { syncAge, valueAge } from "./freshness";
import { DEFAULT_REGION, setInstallationRegion } from "./installation-region";
import { daysUntil } from "./utils";

let browserInAmsterdam: () => void = () => undefined;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-10-01T00:30:00Z"));
  setInstallationRegion({
    country: "US",
    timeZone: "America/New_York",
    firstWeekday: "sun",
    chosen: true,
  });
  browserInAmsterdam = readInAmsterdamSummer();
});

afterEach(() => {
  browserInAmsterdam();
  setInstallationRegion(DEFAULT_REGION);
  vi.useRealTimers();
});

describe("daysUntil reads the installation's day (#1834)", () => {
  it("counts a calendar date from the installation's today", () => {
    expect(daysUntil("2026-10-01")).toBe(1);
    expect(daysUntil("2026-09-30")).toBe(0);
  });

  it("dates an instant in the installation's zone: a consent ending at noon UTC", () => {
    // 1 October 12:00 UTC is 08:00 that morning in New York: tomorrow there, where the browser's
    // calendar already calls 1 October today.
    expect(daysUntil("2026-10-01T12:00:00Z")).toBe(1);
    // And its midnight is 20:00 the evening before: today.
    expect(daysUntil("2026-10-01T00:00:00Z")).toBe(0);
  });

  it("gives a sync its age in the installation's days, its naive stamp read as UTC", () => {
    // 29 September 12:00 UTC is 08:00 that morning in New York: yesterday, not two days ago.
    expect(syncAge("2026-09-29T12:00:00").days).toBe(1);
    expect(valueAge("2026-09-30T23:00:00").days).toBe(0);
  });
});
