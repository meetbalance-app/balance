/**
 * `formatSmartDate` DATES A STAMP ON THE INSTALLATION'S CLOCK, NOT THE BROWSER'S (#2169, item 6).
 *
 * It compared the installation's today (`installationToday`) with the stamp's day read off the
 * browser's own calendar (local getters), while the time beside it was the installation's
 * (`formatTimeOfDay`). Here the installation is in New York and the browser, as the runner, in
 * UTC: at 02:00 UTC on 7 October New York still has the evening of 6 October, so a job that ran
 * then read "today 22:00" on the morning of the 7th. The day is now the installation's, as
 * `daysUntil` dates a stamp (#1834), a naive stamp read as UTC.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { parseBareStampsInAmsterdamSummer } from "@/test/reader-clock";

import { DEFAULT_REGION, setInstallationRegion } from "./installation-region";
import { formatDate, formatSmartDate } from "./utils";

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  // 10:00 on 7 October in New York.
  vi.setSystemTime(new Date("2026-10-07T14:00:00Z"));
  setInstallationRegion({
    country: "US",
    timeZone: "America/New_York",
    firstWeekday: "sun",
    chosen: true,
  });
});

afterEach(() => {
  setInstallationRegion(DEFAULT_REGION);
  vi.useRealTimers();
});

describe("formatSmartDate reads a stamp's day in the installation's zone", () => {
  it("calls the installation's yesterday evening yesterday, not today 22:00", () => {
    // 02:00 UTC on the 7th is 22:00 on the 6th in New York.
    expect(formatSmartDate("2026-10-07T02:00:00Z")).toBe("yesterday");
  });

  it("calls this morning today, at the installation's time", () => {
    // 13:00 UTC is 09:00 in New York (an American installation writes "AM" after it).
    expect(formatSmartDate("2026-10-07T13:00:00Z")).toMatch(/^today 09:00\b/);
  });

  it("writes an older stamp as the installation's date", () => {
    // 02:00 UTC on 1 September is 22:00 on 31 August in New York.
    expect(formatSmartDate("2026-09-01T02:00:00Z")).toBe(formatDate("2026-08-31"));
  });

  it("leaves a bare date the day it names", () => {
    expect(formatSmartDate("2026-10-06")).toBe("yesterday");
    expect(formatSmartDate("2026-10-07")).toBe("today");
  });

  it("reads a naive server stamp as UTC, as the same stamp with its Z", () => {
    const undo = parseBareStampsInAmsterdamSummer();
    try {
      expect(formatSmartDate("2026-10-07T02:00:00")).toBe(formatSmartDate("2026-10-07T02:00:00Z"));
      expect(formatSmartDate("2026-10-07T13:00:00")).toBe(formatSmartDate("2026-10-07T13:00:00Z"));
    } finally {
      undo();
    }
  });
});
