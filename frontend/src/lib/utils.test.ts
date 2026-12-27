import { afterEach, beforeEach, describe, expect, it } from "vitest";

import {
  cn,
  formatDate,
  formatDateTime,
  formatEur,
  formatRelativeTime,
  formatSmartDate,
  formatMoney,
  formatWholeCurrency,
  formatDecimal,
  formatPercent,
  lastWholeMonths,
  missingRateCodes,
  seriesGapMs,
  withMeasuredGaps,
  withTimeGaps,
  NOT_MEASURED,
  groupIban,
  utcStamp,
} from "./utils";
import { installationToday } from "./dates";
import { parseBareStampsInAmsterdamSummer } from "@/test/reader-clock";

describe("formatEur", () => {
  it("formats a positive amount in EN locale", () => {
    expect(formatEur(1234.56)).toContain("1,234.56");
  });

  /**
   * REPLACES a test that pinned the defect. The old case read "coerces null/undefined/NaN to
   * zero" and asserted `formatEur(null) === formatEur(0)` — it did not merely tolerate the bug,
   * it guaranteed it, and any attempt to fix the formatter would have failed the suite and
   * looked like the fix was wrong.
   *
   * F1 regel 39: "nul is een meting." A balance of zero is a fact about an account; a figure that
   * was never computed is an absence. They may not render the same, and now they cannot.
   */
  it("distinguishes a measured zero from an amount that was never measured", () => {
    expect(formatEur(0)).toContain("0");
    expect(formatEur(0)).not.toBe(NOT_MEASURED);

    expect(formatEur(null)).toBe(NOT_MEASURED);
    expect(formatEur(undefined)).toBe(NOT_MEASURED);
    // NaN is not a measurement either — it is arithmetic that did not work out.
    expect(formatEur(Number.NaN)).toBe(NOT_MEASURED);
    expect(formatEur(Number.POSITIVE_INFINITY)).toBe(NOT_MEASURED);
  });

  it("holds for every money formatter, not just the one that was reported", () => {
    // The defect was identical in all three; fixing one and leaving two is how it comes back.
    for (const absent of [null, undefined, Number.NaN] as const) {
      expect(formatEur(absent)).toBe(NOT_MEASURED);
      expect(formatWholeCurrency(absent)).toBe(NOT_MEASURED);
      expect(formatMoney(absent)).toBe(NOT_MEASURED);
    }
    expect(formatWholeCurrency(0)).not.toBe(NOT_MEASURED);
    expect(formatMoney(0)).not.toBe(NOT_MEASURED);
  });

  // R12: cents belong to a measurement, not to a rollup.
  it("keeps cents on an exact amount and drops them on a sum", () => {
    expect(formatEur(1234.56, "exact")).toContain("1,234.56");
    expect(formatEur(1234.56, "sum")).not.toContain(".56");
    expect(formatEur(1234.56, "sum")).toContain("1,235");
  });

  // R12: a row abbreviates from 10.000 with one decimal, and not a cent below it. Intl's own
  // compact notation satisfies neither half — it abbreviated from 1.000 and emitted "€ 999.0".
  // A decimal that is zero is dropped (her A12 of 5 October 2026): never ",0K".
  it("abbreviates a row figure only from 10.000, with one decimal unless it is zero", () => {
    expect(formatEur(999, "row")).toBe(formatEur(999, "sum"));
    expect(formatEur(1_200, "row")).toContain("1,200");
    expect(formatEur(9_999, "row")).not.toContain("K");
    expect(formatEur(10_000, "row")).toContain("10K");
    expect(formatEur(10_000, "row")).not.toContain("10.0K");
    expect(formatEur(385_000, "row")).toContain("385K");
    expect(formatEur(385_040, "row")).toContain("385K");
    expect(formatEur(385_500, "row")).toContain("385.5K");
    expect(formatEur(-10_000, "row")).toMatch(/^−€\s?10K$/);
    expect(formatEur(48_200, "row")).toContain("48.2K");
    expect(formatEur(1_200_000, "row")).toContain("1.2M");
    expect(formatEur(2_000_000, "row")).toContain("2M");
    expect(formatEur(2_000_000, "row")).not.toContain("2.0M");
    expect(formatEur(1_200_000, "row")).not.toContain("1,200,000");
  });

  // Her pages put the minus in FRONT of the symbol, and Dutch is the only locale where Intl
  // does the opposite — following the platform would have given one language a different shape
  // from the other twenty-one.
  it("puts the sign in front of the whole amount, symbol included", () => {
    const neg = formatEur(-1902, "sum");
    expect(neg.indexOf("−")).toBe(0);
    expect(neg).not.toMatch(/[€$]\s*−/);
    expect(formatEur(-48_200, "row").indexOf("−")).toBe(0);
    expect(formatMoney(-12.5).indexOf("−")).toBe(0);
  });

  it("never abbreviates an answer, whichever kind it is", () => {
    expect(formatEur(5_523, "sum")).toContain("5,523");
    expect(formatEur(24_402, "exact")).toContain("24,402");
    expect(formatEur(24_402, "sum")).not.toContain("K");
  });
});

describe("formatDate", () => {
  it("renders an em dash for empty or invalid input", () => {
    expect(formatDate(null)).toBe("—");
    expect(formatDate(undefined)).toBe("—");
    expect(formatDate("not-a-date")).toBe("—");
  });

  // R13: the year is information only when it is a surprise. Anchored to the machine's own
  // year so it keeps meaning in 2027 — a test pinned to 2026 would start asserting the
  // opposite rule the moment the year turned.
  it("drops the year inside the current year and keeps it outside", () => {
    const thisYear = new Date().getFullYear();
    const inYear = formatDate(`${thisYear}-05-30`);
    expect(inYear).toMatch(/May/);
    expect(inYear).not.toMatch(String(thisYear));

    const otherYear = formatDate(`${thisYear - 2}-05-30`);
    expect(otherYear).toMatch(/May/);
    expect(otherYear).toMatch(String(thisYear - 2));
  });

  // R13: a month is a NAME, never a digit — spelled out in a heading, abbreviated in a row.
  it("spells the month out in a heading and abbreviates it in a row", () => {
    const y = new Date().getFullYear();
    expect(formatDate(`${y}-05-30`, "heading")).toMatch(/May/);
    expect(formatDate(`${y}-01-30`, "heading")).toMatch(/January/);
    expect(formatDate(`${y}-01-30`, "row")).toMatch(/Jan\b/);
    expect(formatDate(`${y}-01-30`)).not.toMatch(/January/);
  });
});

describe("formatSmartDate — R13's ladder", () => {
  const iso = (d: Date) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  // From the installation's day, as formatSmartDate reads it (#1799), not the test process's clock
  // (#1862).
  const shift = (days: number) => {
    const d = installationToday();
    d.setDate(d.getDate() - days);
    return iso(d);
  };

  it("is relative for the last seven days", () => {
    expect(formatSmartDate(shift(0))).toMatch(/today/i);
    expect(formatSmartDate(shift(1))).toMatch(/yesterday/i);
    expect(formatSmartDate(shift(3))).toMatch(/3/);
    expect(formatSmartDate(shift(7))).toMatch(/7/);
  });

  it("goes absolute past seven days — '97 days ago' is not a date", () => {
    const old = shift(97);
    expect(formatSmartDate(old)).toBe(formatDate(old));
    expect(formatSmartDate(old)).not.toMatch(/ago/i);
  });

  // The future is always absolute: on a bill you want "31 Jul", not "in 2 days".
  it("never renders a future date relatively", () => {
    const soon = shift(-2);
    expect(formatSmartDate(soon)).toBe(formatDate(soon));
    expect(formatSmartDate(soon)).not.toMatch(/in \d/i);
  });
});

describe("formatRelativeTime — her F7 ladder, the owner's one way to say time (21 September 2026)", () => {
  const ago = (seconds: number) => new Date(Date.now() - seconds * 1000).toISOString();

  it("says 'just now' for anything under an hour — the exact figure is noise a poll re-reads", () => {
    expect(formatRelativeTime(ago(30))).toBe("just now");
    expect(formatRelativeTime(ago(5 * 60))).toBe("just now");
    expect(formatRelativeTime(ago(59 * 60))).toBe("just now");
    expect(formatRelativeTime(ago(59 * 60))).not.toMatch(/minute/i);
  });

  it("counts whole hours under a day, and never says '24 hours ago'", () => {
    expect(formatRelativeTime(ago(2 * 3600))).toMatch(/^2 hours ago$/);
    expect(formatRelativeTime(ago(1.9 * 3600))).toMatch(/^1 hour ago$/);
    expect(formatRelativeTime(ago(23.9 * 3600))).toMatch(/^23 hours ago$/);
  });

  it("says yesterday, then counts days, and goes absolute at seven (F7: '≥ 7 dagen absoluut')", () => {
    expect(formatRelativeTime(ago(26 * 3600))).toMatch(/yesterday/i);
    expect(formatRelativeTime(ago(3 * 86400))).toMatch(/^3 days ago$/);
    expect(formatRelativeTime(ago(6.5 * 86400))).toMatch(/^6 days ago$/);
    const week = ago(7 * 86400);
    expect(formatRelativeTime(week)).toBe(formatDate(week));
    expect(formatRelativeTime(week)).not.toMatch(/ago/i);
  });

  it("keeps the future absolute (R13), with an hour of grace for a clock that runs ahead", () => {
    expect(
      formatRelativeTime(ago(-20 * 60)),
      "a server twenty minutes ahead is still 'just now'",
    ).toBe("just now");
    const soon = ago(-2 * 86400);
    expect(formatRelativeTime(soon)).toBe(formatDate(soon));
    expect(formatRelativeTime(soon)).not.toMatch(/in \d/i);
  });

  it("answers null for nothing and for a stamp it cannot read", () => {
    expect(formatRelativeTime(null)).toBeNull();
    expect(formatRelativeTime("")).toBeNull();
    expect(formatRelativeTime("not a date")).toBeNull();
  });
});

describe("cn", () => {
  it("joins truthy class names and drops falsy ones", () => {
    expect(cn("a", false, undefined, null, "b")).toBe("a b");
  });
});

describe("a category id no longer comes from its name", () => {
  /* Her point 4 of 13 August. `slugifyCategory` turned every non-alphanumeric run into one
     underscore, so "Wonen & Overig" and "Wonen Overig" both gave `cat_wonen_overig` — two names
     that differ only in punctuation, one id. The server refuses the second with a 409, so no
     money ever merged; what the reader got was an error for something that is not wrong.

     The deeper half is the one that made it a deletion rather than a repair: an id derived from
     the name is an abbreviation of the name at the moment of creation, and it stops being true
     the first time somebody corrects a typo. The server has always had a `default_factory` that
     makes `cat_<uuid8>`; the client now sends no id at all, and the function is gone with its
     two call sites. Existing categories keep the ids the transactions hang on. */
  it("is not exported any more — the server names its own keys", async () => {
    const utils = await import("./utils");
    expect("slugifyCategory" in utils).toBe(false);
  });
});

describe("formatEur — negative zero", () => {
  it("renders a negated zero as zero, not '-0'", () => {
    // The KPI row negates the month's expense total (`value={-expenses}`). With no
    // expenses that is -0, which is finite, so it reached Intl and rendered "€ -0".
    expect(formatEur(-0)).toBe(formatEur(0));
    expect(formatEur(-0)).not.toMatch(/-\s?0/);
    expect(formatEur(-0, "row")).toBe(formatEur(0, "row"));
  });

  it("leaves every other value alone", () => {
    // Written out, not read back from the formatter: `formatEur(x)` equals `formatEur(x)` whatever
    // it prints, so a normalisation that took the sign off every amount passed (#1726).
    expect(formatEur(-0.01)).toBe("−€0.01");
    expect(formatEur(-1234.5)).toBe("−€1,234.50");
    expect(formatEur(0.0)).toBe("€0.00");
  });

  it("decides the sign on what prints: a value that rounds to zero carries no minus (her F1)", () => {
    /* Measured 13 September (rang1 row 8): `−0.004` printed `−€ 0,00` — a minus in front of
       nothing, which a reader takes for a debt. The rounded figure is zero, so the sign goes. */
    expect(formatEur(-0.004)).toBe(formatEur(0));
    expect(formatEur(-0.004)).not.toContain("−");
    expect(formatEur(-0.004, "row")).not.toContain("−");
    expect(formatMoney(-0.004)).not.toContain("−");
    // And the `+` of a signed figure follows the same rule.
    expect(formatEur(0.004, "exact", "EUR", true)).not.toContain("+");
    // A value that survives the rounding keeps its sign.
    expect(formatEur(-0.005)).toContain("−");
  });
});

describe("formatEur / formatMoney — the negative sign", () => {
  // check-amount-sign.mjs requires U+2212 because only that glyph is drawn to the digit
  // width, and tabular alignment is what carries the sign for a red/green-blind reader.
  // The gate reads source, so it never saw this: the hyphen came out of Intl, which is not
  // even consistent about it (nl/en/de/fr emit U+002D, sv/fi emit U+2212). The glyph
  // silently depended on the reader's language.
  it("uses U+2212 MINUS, never an ASCII hyphen", () => {
    for (const value of [-1900, -0.01, -1234.56, -1_000_000]) {
      expect(formatEur(value)).toContain("−");
      expect(formatEur(value)).not.toContain("-");
      expect(formatEur(value, "row")).not.toContain("-");
      expect(formatMoney(value)).toContain("−");
      expect(formatMoney(value)).not.toContain("-");
    }
  });

  it("leaves positive amounts without a sign", () => {
    expect(formatEur(1900)).not.toContain("−");
    expect(formatMoney(1900)).not.toContain("−");
  });
});

describe("lastWholeMonths — one definition of a span, for the whole board", () => {
  /* Her ruling of 13 August. Four spellings of "the last twelve months" sat on the board and
     landed on three different lengths; the label on two of them said months about a window that
     could not be said in months. These cases are the three lengths, so a fifth spelling cannot
     come back without one of them going red. */

  it("starts on the FIRST of the month, so the span is made of whole months", () => {
    expect(lastWholeMonths(12, new Date(2026, 7, 13))).toBe("2025-09-01");
    expect(lastWholeMonths(3, new Date(2026, 7, 13))).toBe("2026-06-01");
    expect(lastWholeMonths(1, new Date(2026, 7, 13))).toBe("2026-08-01");
  });

  it("counts the current month as one of them — twelve names, not thirteen", () => {
    const from = lastWholeMonths(12, new Date(2026, 7, 13));
    const [y, m] = from.split("-").map(Number);
    const names = (2026 - y!) * 12 + (8 - m!) + 1;
    expect(names).toBe(12);
  });

  it("is not the anniversary form, which is eleven whole months and two halves", () => {
    // What Vermogen's drawer used to compute, and what the label could never be true about.
    expect(lastWholeMonths(12, new Date(2026, 7, 13))).not.toBe("2025-08-13");
  });

  it("is not the first-of-this-month-a-year-back form, which is thirteen months", () => {
    // What both phone cards used to compute, under a head reading "Laatste 12 maanden".
    expect(lastWholeMonths(12, new Date(2026, 7, 13))).not.toBe("2025-08-01");
  });

  it("crosses the year boundary by month arithmetic, not by subtracting a year", () => {
    expect(lastWholeMonths(12, new Date(2026, 0, 5))).toBe("2025-02-01");
    expect(lastWholeMonths(3, new Date(2026, 0, 5))).toBe("2025-11-01");
  });

  it("reads the LOCAL date — the window may not shift a day west of Greenwich", () => {
    // Three of the sites this replaced ended in `toISOString().slice(0, 10)`, which is UTC: at
    // 2026-09-01 00:30 in Amsterdam that returns 2026-08-31, so the first of the month became
    // the last of the one before and the span quietly grew a month.
    expect(lastWholeMonths(1, new Date(2026, 8, 1, 0, 30))).toBe("2026-09-01");
  });
});

describe("one parse rule for one date shape", () => {
  /* Her point 2, and the measurement that redirected it. A bare "YYYY-MM-DD" through
     `new Date()` is UTC midnight; `daysAgo` then reads it with LOCAL getters. She expected it to
     bite "west of Greenwich" and named London, Lisbon and Reykjavik — measured, none of the
     three moves: London and Lisbon are +1h in August and Reykjavik is 0h year-round. It is the
     SIGN of the offset that decides, so it bites at −4h (New York) and −3h (São Paulo). */

  it("reads a bare date as LOCAL midnight, not UTC midnight", () => {
    // Both formatters take the same shape; neither may drift to `new Date(iso)` again.
    const iso = "2026-08-13";
    const local = new Date(`${iso}T00:00:00`);
    expect(formatDate(iso)).toBe(formatDate(local.toISOString().slice(0, 10)));
  });

  it("a timestamp keeps its own time and zone", () => {
    // The other half of `parseIsoDate`: appending "T00:00:00" to a full timestamp yields
    // Invalid Date, which is how one parse rule for two shapes becomes two rules again.
    expect(formatSmartDate("2026-08-13T14:30:00Z")).not.toBe(NOT_MEASURED);
  });
});

describe("R13's month-name guard is one check", () => {
  /* Her point 5. Two tests for one rule, quoting two different counts. Measured across all
     twenty-two locales: `formatDate`'s test catches five (cs, sk, lt, bg, fi) and `monthLabel`'s
     caught two (lt, bg) — a strict subset. These pin the three the weaker one missed. */
  it.each(["cs", "sk", "fi"])("%s gets a month NAME, not a number", (locale) => {
    const numeric = new Intl.DateTimeFormat(locale, { day: "numeric", month: "short" }).format(
      new Date(2026, 7, 13),
    );
    // The rendered short form is all digits and punctuation — this is the case the weaker test
    // let through, and the reason the guard checks for letters rather than for digits.
    expect(/\p{L}{2,}/u.test(numeric.replace(/\d/g, ""))).toBe(false);
  });
});

describe("every unmeasured figure is the same dash", () => {
  // Her point 6: NOT_MEASURED was declared with the rule beside it and nine functions still
  // wrote the character by hand. Same glyph today; one of them changing is the whole risk.
  it.each([
    formatDecimal(Number.NaN),
    formatPercent(Number.NaN),
    formatEur(Number.NaN),
    formatMoney(Number.NaN, "EUR"),
    formatWholeCurrency(Number.NaN, "EUR"),
    formatSmartDate(null),
    formatDate(""),
  ])("is NOT_MEASURED, not a literal", (rendered) => {
    expect(rendered).toBe(NOT_MEASURED);
  });
});

describe("a conversion without a rate is not a conversion", () => {
  /* Her point 1 of 13 August. The server converts since #1850 and withholds a figure without a
     rate; the browser still names the currency beside the dash. */
  const RATES = { EUR: 1, GBP: 1.17, USD: 0.92 };

  it("names the currencies it could not convert — the reason beside the dash", () => {
    expect(missingRateCodes(["EUR", "CHF", "GBP", "chf"], RATES)).toEqual(["CHF"]);
    expect(missingRateCodes(["EUR", "GBP"], RATES)).toEqual([]);
  });

  it("names nothing while the rates are still on their way — that is waiting, not missing", () => {
    // The loading case belongs to `useFxReady` and the skeleton gate; this function must not
    // claim a currency is unconvertible when it simply has not been told yet.
    expect(missingRateCodes(["GBP"], undefined)).toEqual([]);
  });

  it("names a currency whose rate was typed without an ECB quote, which the server converts at nothing (#1850)", () => {
    expect(missingRateCodes(["EUR", "CHF", "GBP"], { ...RATES, CHF: 1.05 }, ["CHF"])).toEqual([
      "CHF",
    ]);
    expect(missingRateCodes(["EUR", "GBP"], RATES, ["CHF"])).toEqual([]);
  });
});

describe("a series whose cadence is not one day", () => {
  /* A net-worth snapshot is written when a SYNC RUNS, so a history can be monthly, or daily, or
     monthly and then daily. Both charts assumed one day and drew a year of monthly readings as a
     3.6px stub against the right edge. */
  const DAY = 86_400_000;

  it("reads a daily habit as the two days the charts used to hard-code", () => {
    expect(seriesGapMs(["2026-08-01", "2026-08-02", "2026-08-03", "2026-08-04"])).toBe(2 * DAY);
  });

  it("reads a monthly habit as a month, so a month is not a hole", () => {
    const monthly = ["2026-01-31", "2026-02-28", "2026-03-31", "2026-04-30", "2026-05-31"];
    expect(seriesGapMs(monthly)).toBeGreaterThan(50 * DAY);
    // The whole defect in one assertion: 30 days apart is the habit, not an absence.
    expect(30 * DAY).toBeLessThan(seriesGapMs(monthly));
  });

  it("takes the MEDIAN, so a tail of daily readings does not redefine a monthly year", () => {
    // Twelve monthly points and then four consecutive days: the mean sits between the two
    // habits and would call every month a hole. The median names the habit.
    const mixed = [
      "2025-09-01",
      "2025-10-01",
      "2025-11-01",
      "2025-12-01",
      "2026-01-01",
      "2026-02-01",
      "2026-03-01",
      "2026-04-01",
      "2026-05-01",
      "2026-06-01",
      "2026-07-01",
      "2026-08-01",
      "2026-08-21",
      "2026-08-22",
      "2026-08-23",
      "2026-08-24",
    ];
    expect(seriesGapMs(mixed)).toBeGreaterThan(30 * DAY);
  });

  it("falls back to a day when there is no habit to read", () => {
    expect(seriesGapMs([])).toBe(2 * DAY);
    expect(seriesGapMs(["2026-08-01"])).toBe(2 * DAY);
    expect(seriesGapMs(["2026-08-01", "2026-08-01"])).toBe(2 * DAY);
  });

  it("leaves a series with no hole exactly as it found it", () => {
    const monthly = [
      { date: "2026-01-31", v: 1 },
      { date: "2026-02-28", v: 2 },
      { date: "2026-03-31", v: 3 },
    ];
    const drawn = withMeasuredGaps(monthly);
    expect(drawn).toHaveLength(3);
    expect(drawn.map((p) => p.v)).toEqual([1, 2, 3]);
  });

  it("breaks a daily series where a day was never written, and only there", () => {
    /* A RUN, not three points. Two spacings cannot name a habit — ask this rule which of
       [1 day, 18 days] is the cadence and either answer is a guess. Six days of daily readings
       can, and that is also the shape a real history has. */
    const daily = Array.from({ length: 6 }, (_, i) => ({
      date: `2026-08-0${i + 1}`,
      v: i + 1,
    }));
    const drawn = withMeasuredGaps([...daily, { date: "2026-08-20", v: 20 }]);
    // One entry inside the hole, not fourteen: on a time axis the width comes from the
    // timestamps, so the entry is there to break the line and nothing else.
    expect(drawn).toHaveLength(8);
    const hole = drawn[6]!;
    expect(hole.v).toBeUndefined();
    expect(hole.ts).toBeGreaterThan(drawn[5]!.ts);
    expect(hole.ts).toBeLessThan(drawn[7]!.ts);
    expect(hole.date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("draws calculated month ends before daily readings as one line (#1559)", () => {
    // Four calculated month ends, then two weeks of daily readings: the median spacing is a day,
    // so without the rule every step between month ends was a hole and the stretch drew nothing.
    const calculated = ["2026-03-31", "2026-04-30", "2026-05-31", "2026-06-30"].map((date, i) => ({
      date,
      v: i,
      computed: true,
    }));
    const daily = Array.from({ length: 14 }, (_, i) => ({
      date: `2026-07-${String(i + 1).padStart(2, "0")}`,
      v: 10 + i,
      computed: false,
    }));
    const drawn = withMeasuredGaps([...calculated, ...daily]);
    expect(drawn).toHaveLength(18);
    expect(drawn.every((p) => p.v !== undefined)).toBe(true);
    // A reading that is not calculated still breaks where a day is missing.
    const broken = withMeasuredGaps([...daily, { date: "2026-08-20", v: 99, computed: false }]);
    expect(broken).toHaveLength(16);
  });

  it("does not break a monthly series — the whole of what the card was showing", () => {
    // The review instance's own shape: monthly for a year, then consecutive days.
    const monthly = Array.from({ length: 12 }, (_, i) => ({
      date: `2025-${String(i + 1).padStart(2, "0")}-01`,
      v: i,
    }));
    const drawn = withMeasuredGaps(monthly);
    expect(drawn.filter((p) => p.v === undefined)).toHaveLength(0);
  });
});

describe("a dated series is drawn on time, and breaks where nothing was measured", () => {
  /* Her ruling of 14 August: the axis was the defect and the line only the symptom. On a category
     axis, seventy-six days with a five-day hole are drawn exactly as wide as seventy-one
     consecutive ones — so every distance between two readings is equal, and on a net-worth line
     the time between two points is half of what you are reading. */

  it("gives every day of the window its own place on the axis", () => {
    const measured = [
      { date: "2026-08-01", v: 1 },
      { date: "2026-08-05", v: 5 },
    ];
    const drawn = withTimeGaps(measured, "day");
    expect(drawn).toHaveLength(5); // 1..5 inclusive, not 2
    expect(drawn.map((p) => p.date)).toEqual([
      "2026-08-01",
      "2026-08-02",
      "2026-08-03",
      "2026-08-04",
      "2026-08-05",
    ]);
  });

  it("leaves the unmeasured days valueless, which is what breaks the line", () => {
    // recharts leaves a null unconnected unless asked otherwise, and `connectNulls` appears
    // nowhere in this app. Anything drawn INSIDE the gap would suggest what happened there.
    const drawn = withTimeGaps(
      [
        { date: "2026-08-01", v: 1 },
        { date: "2026-08-04", v: 4 },
      ],
      "day",
    );
    expect(drawn[1]!.v).toBeUndefined();
    expect(drawn[2]!.v).toBeUndefined();
    expect(drawn[0]!.v).toBe(1);
    expect(drawn[3]!.v).toBe(4);
  });

  it("spaces the points by TIME, so a gap takes the width it earned", () => {
    const drawn = withTimeGaps(
      [
        { date: "2026-08-01", v: 1 },
        { date: "2026-08-09", v: 9 },
      ],
      "day",
    );
    const first = drawn[0]!.ts;
    const last = drawn[drawn.length - 1]!.ts;
    expect(last - first).toBe(8 * 86_400_000);
  });

  it("carries the same rule for a monthly series", () => {
    // `/dashboard/cashflow` builds its buckets from months that HAVE transactions, so a month
    // with none produces no bucket at all.
    const drawn = withTimeGaps(
      [
        { date: "2026-01", v: 1 },
        { date: "2026-04", v: 4 },
      ],
      "month",
    );
    expect(drawn.map((p) => p.date)).toEqual(["2026-01", "2026-02", "2026-03", "2026-04"]);
    expect(drawn[1]!.v).toBeUndefined();
  });

  it("leaves a complete series exactly as it was", () => {
    const measured = [
      { date: "2026-08-01", v: 1 },
      { date: "2026-08-02", v: 2 },
      { date: "2026-08-03", v: 3 },
    ];
    const drawn = withTimeGaps(measured, "day");
    expect(drawn).toHaveLength(3);
    expect(drawn.map((p) => p.v)).toEqual([1, 2, 3]);
  });

  it("is empty for an empty series rather than throwing", () => {
    expect(withTimeGaps([], "day")).toEqual([]);
  });
});

describe("an account number nobody has is not an account number", () => {
  /* The sync writes the provider's own uid into `iban` when the bank sends none, and every reader
     prints it through this one helper — which chunked any string by four, so a uid arrived on the
     card looking like an account number nobody could check against a statement. */
  it("refuses a provider uid instead of dressing it as an IBAN", () => {
    expect(groupIban("11111111-2222-4333-8444-666666666666")).toBe(NOT_MEASURED);
  });

  it("still groups a real IBAN, spaces or none", () => {
    expect(groupIban("NL02ABNA0123456789")).toBe("NL02 ABNA 0123 4567 89");
    expect(groupIban("NL02 ABNA 0123 4567 89")).toBe("NL02 ABNA 0123 4567 89");
  });

  it("leaves a half-typed value alone, so the manual-account field keeps working", () => {
    expect(groupIban("NL45-ABNA-0830")).toBe("NL45 -ABN A-08 30");
    expect(groupIban("")).toBe("");
  });
});

describe("a server stamp says its zone (#1534)", () => {
  /* `last_synced` and `updated_at` arrive naive UTC, and `new Date` takes a bare date-time for
     LOCAL time. On a runner in UTC the two readings are the same moment, so the moment cannot
     show the difference there; the string can. */
  it("gives a bare date-time its Z", () => {
    expect(utcStamp("2026-09-24T22:30:00")).toBe("2026-09-24T22:30:00Z");
    expect(utcStamp("2026-09-24T22:30:00.123456")).toBe("2026-09-24T22:30:00.123456Z");
    expect(utcStamp("2026-09-24T22:30")).toBe("2026-09-24T22:30Z");
  });

  it("leaves a stamp that names its zone, and a bare date, as they are", () => {
    expect(utcStamp("2026-09-24T22:30:00Z")).toBe("2026-09-24T22:30:00Z");
    expect(utcStamp("2026-09-24T22:30:00+02:00")).toBe("2026-09-24T22:30:00+02:00");
    expect(utcStamp("2026-09-24")).toBe("2026-09-24");
  });
});

describe("the shared formatters read a naive server stamp as UTC (#1379)", () => {
  /* Sessions, passkeys, API keys and the report archive hand these formatters naive UTC stamps,
     and both parsed them with a bare `new Date`, which a browser takes for LOCAL time: in Amsterdam
     summer time the device in use read "2 hours ago". A runner in UTC cannot show that, so the
     parse is moved to Amsterdam for these tests, and a naive stamp must format exactly like the
     same stamp written with its `Z`. */
  let undo: () => void = () => undefined;
  beforeEach(() => {
    undo = parseBareStampsInAmsterdamSummer();
  });
  afterEach(() => undo());

  it("formatRelativeTime: a session seen a minute ago is 'just now', not two hours ago", () => {
    const naive = new Date(Date.now() - 60_000).toISOString().slice(0, 19);
    expect(formatRelativeTime(naive)).toBe("just now");
    expect(formatRelativeTime(naive)).toBe(formatRelativeTime(`${naive}Z`));
  });

  it("formatRelativeTime: three hours ago stays three hours ago", () => {
    const naive = new Date(Date.now() - 3 * 3_600_000 - 60_000).toISOString().slice(0, 19);
    expect(formatRelativeTime(naive)).toBe(formatRelativeTime(`${naive}Z`));
  });

  it("formatDateTime: a naive stamp is the same moment as its Z form", () => {
    expect(formatDateTime("2026-09-24T22:30:00")).toBe(formatDateTime("2026-09-24T22:30:00Z"));
    expect(formatDateTime("2026-09-24T22:30:00.123456")).toBe(
      formatDateTime("2026-09-24T22:30:00.123456Z"),
    );
  });

  it("formatDateTime: a stamp that names its zone, and a Date, are read as they are", () => {
    const zoned = "2026-09-24T22:30:00+02:00";
    expect(formatDateTime(zoned)).toBe(formatDateTime(new Date(Date.parse(zoned))));
    // A caller holding a LOCAL wall-time stamp parses it itself and hands over the Date.
    const local = new Date("2026-09-24T10:00:00");
    expect(formatDateTime(local)).toBe(formatDateTime(local.getTime()));
  });
});
