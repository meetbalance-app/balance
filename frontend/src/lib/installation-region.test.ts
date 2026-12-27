/**
 * NOTATION FOLLOWS THE COUNTRY, THE LANGUAGE CHOOSES THE WORDS (#1799, the owner's decision of 30
 * September 2026), and the day is the installation's.
 *
 * The grid the issue names — nl+NL, en+NL, en+US, en+GB, de+DE, nl+US — measured through the house
 * formatters themselves, so what is asserted is what a screen prints: a US installation writes
 * 9/30/2026, Sep 30, 2026 and 1,842.50 and starts its week on Sunday; a British one day-first and
 * Monday; a Dutch one exactly what it wrote before the country was a setting.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  DEFAULT_REGION,
  firstDayOfWeek,
  getBaseCurrency,
  getInstallationCountry,
  getInstallationTimeZone,
  intlTagFor,
  setInstallationRegion,
  type InstallationRegionState,
} from "./installation-region";
import {
  getActiveBcp47,
  getActiveLanguageTag,
  getWeekStartDay,
  setActiveLocale,
} from "./i18n/runtime";
import type { Locale } from "./i18n/locales";
import { todayIso } from "./dates";
import { formatCount, formatDate, formatDateTime, formatEur } from "./utils";

const US: InstallationRegionState = {
  country: "US",
  timeZone: "America/New_York",
  firstWeekday: "sun",
  chosen: true,
};
const GB: InstallationRegionState = {
  country: "GB",
  timeZone: "Europe/London",
  firstWeekday: "mon",
  chosen: true,
};
const DE: InstallationRegionState = {
  country: "DE",
  timeZone: "Europe/Berlin",
  firstWeekday: "mon",
  chosen: true,
};
const NL: InstallationRegionState = { ...DEFAULT_REGION, chosen: true };

function reader(language: Locale, region: InstallationRegionState): void {
  setActiveLocale(language);
  setInstallationRegion(region);
}

/** The short numeric date and the medium date, as `Intl` writes them with the active tag. */
function numeric(iso: string): string {
  return new Intl.DateTimeFormat(getActiveBcp47(), { timeZone: "UTC" }).format(
    new Date(`${iso}T12:00:00Z`),
  );
}
function medium(iso: string): string {
  return new Intl.DateTimeFormat(getActiveBcp47(), { timeZone: "UTC", dateStyle: "medium" }).format(
    new Date(`${iso}T12:00:00Z`),
  );
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-09-30T12:00:00Z"));
});

afterEach(() => {
  setInstallationRegion(DEFAULT_REGION);
  setActiveLocale("en");
  vi.useRealTimers();
});

describe("the tag a language writes with in a country", () => {
  it.each([
    ["nl", "NL", "nl-NL"],
    ["en", "NL", "en-NL"],
    ["en", "US", "en-US"],
    ["en", "GB", "en-GB"],
    ["de", "DE", "de-DE"],
    // CLDR has no Dutch of the United States: the country's own locale writes the notation.
    ["nl", "US", "en-US"],
    ["de", "US", "en-US"],
  ])("%s in %s writes as %s", (language, country, tag) => {
    expect(intlTagFor(language, country)).toBe(tag);
  });
});

describe("the grid, through the formatters", () => {
  it("nl + NL is what a Dutch installation always wrote", () => {
    reader("nl", NL);
    expect(getActiveBcp47()).toBe("nl-NL");
    expect(numeric("2026-09-30")).toBe("30-9-2026");
    expect(formatDate("2026-09-30")).toBe("30 sep");
    expect(formatCount(1842)).toBe("1.842");
    expect(formatEur(1842.5, "exact")).toBe("€ 1.842,50");
    expect(getWeekStartDay()).toBe(1);
  });

  it("en + NL writes English in the Netherlands, CLDR's en-NL", () => {
    reader("en", NL);
    expect(getActiveBcp47()).toBe("en-NL");
    expect(numeric("2026-09-30")).toBe("30/09/2026");
    expect(formatCount(1842)).toBe("1.842");
    expect(getWeekStartDay()).toBe(1);
  });

  it("en + US writes 9/30/2026, Sep 30, 2026 and $1,842.50, and starts on Sunday", () => {
    reader("en", US);
    expect(getActiveBcp47()).toBe("en-US");
    expect(numeric("2026-09-30")).toBe("9/30/2026");
    expect(medium("2026-09-30")).toBe("Sep 30, 2026");
    expect(formatDate("2026-09-30")).toBe("Sep 30");
    expect(formatCount(1842)).toBe("1,842");
    expect(formatEur(1842.5, "exact", "USD")).toBe("$1,842.50");
    expect(getWeekStartDay()).toBe(0);
  });

  it("en + GB writes day first and starts on Monday", () => {
    reader("en", GB);
    expect(getActiveBcp47()).toBe("en-GB");
    expect(numeric("2026-09-30")).toBe("30/09/2026");
    expect(formatCount(1842)).toBe("1,842");
    expect(formatEur(1842.5, "exact", "GBP")).toBe("£1,842.50");
    expect(getWeekStartDay()).toBe(1);
  });

  it("de + DE writes German", () => {
    reader("de", DE);
    expect(getActiveBcp47()).toBe("de-DE");
    expect(numeric("2026-09-30")).toBe("30.9.2026");
    expect(formatCount(1842)).toBe("1.842");
    expect(formatEur(1842.5, "exact")).toBe("1.842,50 €");
  });

  it("nl + US writes American notation and keeps Dutch for the words the platform writes", () => {
    reader("nl", US);
    expect(getActiveBcp47()).toBe("en-US");
    expect(numeric("2026-09-30")).toBe("9/30/2026");
    expect(formatCount(1842)).toBe("1,842");
    expect(getWeekStartDay()).toBe(0);
    expect(getActiveLanguageTag()).toBe("nl-US");
    expect(
      new Intl.RelativeTimeFormat(getActiveLanguageTag(), { numeric: "auto" }).format(-1, "day"),
    ).toBe("gisteren");
  });
});

describe("an installation that never chose its country", () => {
  it("writes exactly what it wrote before the setting: the language's own tag", () => {
    reader("en", DEFAULT_REGION);
    expect(getActiveBcp47()).toBe("en-GB");
    expect(numeric("2026-09-30")).toBe("30/09/2026");
    expect(formatCount(1842)).toBe("1,842");
    expect(getWeekStartDay()).toBe(1);
    reader("nl", DEFAULT_REGION);
    expect(getActiveBcp47()).toBe("nl-NL");
    expect(formatEur(1842.5, "exact")).toBe("€\u00a01.842,50");
  });
});

describe("a zone this browser does not know (#2004)", () => {
  it("is refused alone: the country and the base currency still arrive", () => {
    // An unknown zone refused the whole answer, so a dollar installation printed euros.
    reader("en", { ...US, timeZone: "Mars/Olympus_Mons", baseCurrency: "USD" });
    expect(getBaseCurrency()).toBe("USD");
    expect(getInstallationCountry()).toBe("US");
    expect(getInstallationTimeZone()).toBe(DEFAULT_REGION.timeZone);
    expect(numeric("2026-09-30")).toBe("9/30/2026");
  });
});

describe("the first day of the week", () => {
  it("comes from Intl where the runtime has week data", () => {
    expect(firstDayOfWeek("en-US")).toBe(7);
    expect(firstDayOfWeek("en-GB")).toBe(1);
  });

  it("comes from the day the backend served where the runtime has none (Firefox)", () => {
    const proto = Intl.Locale.prototype;
    const saved = ["getWeekInfo", "weekInfo"].map(
      (name) => [name, Object.getOwnPropertyDescriptor(proto, name)] as const,
    );
    for (const [name] of saved) {
      Object.defineProperty(proto, name, { value: undefined, configurable: true });
    }
    try {
      setInstallationRegion(US);
      expect(firstDayOfWeek("en-US")).toBe(7);
      setInstallationRegion(GB);
      expect(firstDayOfWeek("en-GB")).toBe(1);
    } finally {
      for (const [name, descriptor] of saved) {
        if (descriptor) Object.defineProperty(proto, name, descriptor);
        else delete (proto as unknown as Record<string, unknown>)[name];
      }
    }
    expect(firstDayOfWeek("en-US")).toBe(7);
  });
});

describe("the day is the installation's", () => {
  it("names New York's day in a New York installation, whatever the browser's zone", () => {
    vi.setSystemTime(new Date("2026-10-01T02:00:00Z")); // 04:00 in Amsterdam, 22:00 in New York
    expect(todayIso()).toBe("2026-10-01");
    reader("en", US);
    expect(todayIso()).toBe("2026-09-30");
  });

  it("writes a server stamp on the installation's clock", () => {
    reader("en", US);
    // Naive UTC, like every stamp column: 02:00 UTC on 1 October is 22:00 on 30 September there.
    expect(formatDateTime("2026-10-01T02:00:00")).toBe("Sep 30, 10:00 PM");
  });
});
