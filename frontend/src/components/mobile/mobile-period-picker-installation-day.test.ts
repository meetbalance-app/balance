/**
 * THE PHONE'S PERIOD IS THE INSTALLATION'S, NOT THE BROWSER'S (#1992).
 *
 * The picker read the month and the day off `new Date()`, so a reader in another zone than the
 * installation stood in another month around midnight at the turn of it. Here the installation is
 * in New York and the browser in Amsterdam summer time (and the runner in UTC): at 00:30 UTC on 1
 * October the browser's calendar already says October while New York still has 30 September.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { readInAmsterdamSummer } from "@/test/reader-clock";

import { defaultPeriod, resolvePeriod } from "./mobile-period-picker";

const t = (k: string) => k;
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

describe("the phone's period picker reads the installation's day (#1992)", () => {
  it("opens on the installation's month", () => {
    expect(defaultPeriod()).toEqual({ mode: "month", year: 2026, month: 8 });
  });

  it("runs this month to the installation's today", () => {
    const period = resolvePeriod({ mode: "preset", key: "this_month" }, t);
    expect([period.from_date, period.to_date]).toEqual(["2026-09-01", "2026-09-30"]);
  });

  it("takes last month from the installation's month", () => {
    const period = resolvePeriod({ mode: "preset", key: "last_month" }, t);
    expect([period.from_date, period.to_date]).toEqual(["2026-08-01", "2026-08-31"]);
  });
});
