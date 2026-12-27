/**
 * THE GATE UNDER THE FIGURE ON UITGAVENPATROON.
 *
 * What is guarded here is one sentence: the amount the card prints is the amount the backend gives
 * over THAT period. Not "the card drew a number" and not "the endpoint answered 200" — the two
 * must be equal to each other.
 *
 * WHY THIS GATE EXISTS, with the measurement that proved it red (29 Aug 2026, review instance,
 * period "Alles" = 1 Mar 2025 – 29 Aug 2026, 547 days):
 *   · the card printed    € 44.206
 *   · the backend gave    € 59.277 over exactly the same period
 *   · difference          € 15.071 — the 88 days after the 400th
 * The fill ran FORWARD from the first day and stopped after 400. At 3 years and 5 years those
 * 400 days lay entirely before the first transaction, and then the card said "er is in deze
 * periode niets uitgegeven" (nothing was spent in this period) over a period holding € 59.277.
 *
 * The repair is not "take the brake off": a strip of 547 bars pushes its own column apart
 * (measured: the neighbouring Geldstroom card shrank from 631 to 397px). The brake stays, but it
 * now hangs on the NEWEST side, and the figures count over the whole period while only the
 * DRAWING is cut. That separation is what this gate pins down.
 *
 * What this does NOT see: whether the strip looks right, whether the bars are wide enough,
 * whether the designer's bucketing is there. That is `design:check` and her design.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  MAX_SPAN_DAYS,
  STRIP_DAYS,
  buildWindow,
  coveredDays,
  perElapsedDay,
  resolveBounds,
  spanDays,
  type DailySpendRow,
  type WindowDay,
} from "./spend-pulse-window";

/** What the card adds up from a window — one place, so every gate sums the same way. */
function sumOf(days: readonly WindowDay[]): number {
  // A withheld day (#1708) makes the sum NaN, so a fixture that carries one fails every compare.
  return days.reduce((s, d) => s + (d.total ?? Number.NaN), 0);
}

/**
 * The measured case, rebuilt: a ledger that starts on 1 Mar 2025 and runs to 27 Aug 2026, with
 * the period "Alles" around it. One row per fourteen days keeps the fixture small while the SPAN
 * is the real one — and the span is what the old brake hit, not the number of rows.
 */
const FIRST = "2025-03-01";
const LAST = "2026-08-27";
const PERIOD = { from_date: FIRST, to_date: "2026-08-29" };
const NOW = new Date(2026, 7, 29); // 29 Aug 2026, the day of the measurement

function ledger(): DailySpendRow[] {
  const rows: DailySpendRow[] = [];
  const cursor = new Date(2025, 2, 1);
  const end = new Date(2026, 7, 27);
  let n = 0;
  while (cursor <= end) {
    rows.push({
      day: `${cursor.getFullYear()}-${String(cursor.getMonth() + 1).padStart(2, "0")}-${String(cursor.getDate()).padStart(2, "0")}`,
      total: 100 + (n % 7) * 10,
      count: 1,
    });
    cursor.setDate(cursor.getDate() + 14);
    n += 1;
  }
  return rows;
}

const ROWS = ledger();

describe("the figure on the card is the backend's figure", () => {
  it("counts over the WHOLE period, even when it is longer than the strip can hold", () => {
    const bounds = resolveBounds(ROWS, PERIOD, NOW);
    const span = spanDays(bounds.from, bounds.to);
    // The case must really be longer than the strip, or this test tests nothing.
    expect(span, "the measured period is 547 days and so beyond the cap").toBeGreaterThan(
      STRIP_DAYS,
    );

    const figures = buildWindow(ROWS, bounds, NOW, MAX_SPAN_DAYS);
    const drawn = sumOf(figures.days);

    // THIS IS THE RULE. Under the old forward-running brake this was 44.206 against 59.277.
    expect(drawn, "the card's sum against the backend's sum").toBe(periodTotal(ROWS, bounds));
  });

  it("drops no euro that lies inside the period", () => {
    const bounds = resolveBounds(ROWS, PERIOD, NOW);
    const figures = buildWindow(ROWS, bounds, NOW, MAX_SPAN_DAYS);
    const seen = new Set(figures.days.map((d) => d.iso));
    const missed = ROWS.filter((r) => r.day >= FIRST && r.day <= LAST && !seen.has(r.day));
    expect(
      missed.map((m) => m.day),
      "days with money that did not make the window",
    ).toEqual([]);
  });
});

describe("the cap falls on the OLD side, never on the new one", () => {
  it("keeps the last day of the period", () => {
    const bounds = resolveBounds(ROWS, PERIOD, NOW);
    const strip = buildWindow(ROWS, bounds, NOW, STRIP_DAYS);
    expect(strip.days.length).toBe(STRIP_DAYS);
    expect(strip.days[strip.days.length - 1]?.iso, "the newest day stays").toBe("2026-08-29");
  });

  it("says how much was not drawn, so the card can say so", () => {
    const bounds = resolveBounds(ROWS, PERIOD, NOW);
    const strip = buildWindow(ROWS, bounds, NOW, STRIP_DAYS);
    expect(strip.truncated).toBe(true);
    expect(strip.spanDays).toBe(547);
    expect(strip.shownDays).toBe(STRIP_DAYS);
  });

  it("does not cut what fits", () => {
    const bounds = resolveBounds(ROWS, { from_date: "2026-08-01", to_date: "2026-08-29" }, NOW);
    const strip = buildWindow(ROWS, bounds, NOW, STRIP_DAYS);
    expect(strip.truncated).toBe(false);
    expect(strip.shownDays).toBe(29);
  });
});

describe("a period wider than the ledger shows what IS there", () => {
  /**
   * 3 years and 5 years were the two that said "er is in deze periode niets uitgegeven" over a
   * period holding € 59.277: the fill began in 2023 and ran out 400 days later, well before the
   * first transaction. This is the same case, and it may never be empty again.
   */
  for (const [name, from] of [
    ["3 years", "2023-09-01"],
    ["5 years", "2021-09-01"],
  ] as const) {
    it(`${name} shows the ledger instead of an empty state`, () => {
      const bounds = resolveBounds(ROWS, { from_date: from, to_date: "2026-08-29" }, NOW);
      const figures = buildWindow(ROWS, bounds, NOW, MAX_SPAN_DAYS);
      const drawn = sumOf(figures.days);
      expect(drawn, "the card may not print a zero here").toBe(periodTotal(ROWS, bounds));
      expect(drawn).toBeGreaterThan(0);

      const strip = buildWindow(ROWS, bounds, NOW, STRIP_DAYS);
      expect(
        strip.days.some((d) => (d.total ?? 0) > 0),
        "and the strip may not be entirely empty",
      ).toBe(true);
    });
  }
});

describe("the hard stop survives the move", () => {
  it("never loops more often than the cap, however broken the range is", () => {
    const corrupt = resolveBounds(ROWS, { from_date: "0001-01-01", to_date: "9999-12-31" }, NOW);
    expect(buildWindow(ROWS, corrupt, NOW, STRIP_DAYS).days.length).toBe(STRIP_DAYS);
    expect(buildWindow(ROWS, corrupt, NOW, MAX_SPAN_DAYS).days.length).toBe(MAX_SPAN_DAYS);
  });

  it("returns nothing for a reversed range instead of looping forever", () => {
    const back = resolveBounds(ROWS, { from_date: "2026-08-29", to_date: "2025-03-01" }, NOW);
    expect(buildWindow(ROWS, back, NOW, STRIP_DAYS).days).toEqual([]);
  });

  it("the drawing cap and the counting cap are two numbers, not one", () => {
    // Letting them coincide is exactly the mistake that made the amount wrong.
    expect(MAX_SPAN_DAYS).toBeGreaterThan(STRIP_DAYS);
  });
});

describe("the card reads the full window and draws the tail", () => {
  /**
   * A source assertion, for the same reason as `cashflow-bar-invariants.test.ts`: the card hangs
   * on six hooks, and a render test would start with a mock list that breaks with every new hook.
   * What is pinned here is which ARRAY feeds the figures — because the whole bug was that the
   * figures came from the drawn, cut range.
   */
  const src = readFileSync(join(process.cwd(), "src/components/dashboard/spend-pulse.tsx"), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");

  it("builds the window for the FIGURES with the wide cap", () => {
    // `[\s\S]*?` and not `[^)]*`: the call carries a pair of parentheses of its own
    // (`resolveBounds(...)`), and a class that may not pass the `)` never gets past it.
    expect(src).toMatch(/buildWindow\([\s\S]*?MAX_SPAN_DAYS\s*\)/);
  });

  it("computes `stats` over that window and not over the strip", () => {
    /* `allDays` MUST BE THE FIRST DEPENDENCY, and more may follow it. On 30 Aug 2026 the list grew
       to `[allDays, ledgerStart]` when the denominator started stopping at the first transaction,
       and a pattern that stood on exactly one name turned red with nothing wrong. What this
       assertion guards is the bug that produced it: the figures came from the DRAWN, cut range.
       So `days` is left out on purpose. */
    expect(src, "the statistics hang on the full window").toMatch(
      /const stats = useMemo\([\s\S]{0,5000}?\}, \[allDays(?:, \w+)*\]\)/,
    );
    expect(src, "and not on the strip").not.toMatch(
      /const stats = useMemo\([\s\S]{0,5000}?\}, \[[^\]]*\bdays\b[^\]]*\]\)/,
    );
  });

  /* THE CAP WAS REPLACED BY A GRAIN, and these two assertions pinned the cap down.
     Measured why (demo instance, 30 Aug 2026): a flex row cannot be narrower than `gap × (n−1)`,
     so at a 2px gap a strip of 564px stops fitting at around 283 bars. The cap stood at 400 —
     past that point, not before it — and at 12M/3Y/Alles the card measured 768/840px wide with
     bars of 0px: it grew and went empty at the same time. A cap could not repair that; fewer bars
     could. */
  it("draws the WHOLE window, in coarser bars once it no longer fits", () => {
    expect(src, "no cap on the drawing any more").not.toMatch(/slice\(-STRIP_DAYS\)/);
    expect(src, "the bars come from the full window").toMatch(
      /const \{ bars, bucketSpan \} = useMemo\(/,
    );
    expect(src, "and the grain is a calendar measure, not a division").toMatch(
      /BUCKET_STEPS = \[1, 7, 14, 28, 91, 182, 365\]/,
    );
  });

  it("says so when a bar is no longer a day", () => {
    expect(src, "the card names the grain").toMatch(/spendPulse\.barSpan/);
  });
});

/**
 * THE WINDOW IS WIDER THAN THE DATA — and then "average per day" is a division.
 *
 * Measured on the day-one instance (30 Aug 2026, one account, six transactions over three days,
 * € 156.90 in total). The same six transactions, the five periods from the picker:
 *
 *   "Alles" (28–30 Aug)          € 52 per day
 *   "Deze week" (24–30 Aug)      € 22        · "4 dagen zonder uitgave"
 *   "Huidige maand" (1–30)       €  5        · "27 dagen zonder uitgave"
 *   3M (1 Jun – 30 Aug)          €  2
 *   12M (1 Sep 25 – 30 Aug)      €  0        · "361 dagen zonder uitgave"
 *
 * A factor of fifty from the choice of window alone, and at twelve months the card said you spend
 * zero euro a day. The axis under the strip did name the window; the answer figure did not.
 *
 * The denominator must stop where the ledger begins. This gate pins down both halves: the daily
 * amount becomes the same in all five, and the SUM does not move with it.
 */
describe("the denominator stops where the ledger begins", () => {
  const DAY_ONE: DailySpendRow[] = [
    { day: "2026-08-28", total: 65.61, count: 2 },
    { day: "2026-08-29", total: 62.79, count: 2 },
    { day: "2026-08-30", total: 28.5, count: 2 },
  ];
  const TOTAL = 156.9;
  const TODAY = new Date(2026, 7, 30);
  const LEDGER = new Date(2026, 7, 28);

  /** The five windows as the picker builds them, with the daily amounts that were measured. */
  const PERIODS: [string, { from_date: string; to_date: string }, number][] = [
    ["Alles", { from_date: "2026-08-28", to_date: "2026-08-30" }, 52],
    ["Deze week", { from_date: "2026-08-24", to_date: "2026-08-30" }, 22],
    ["Huidige maand", { from_date: "2026-08-01", to_date: "2026-08-30" }, 5],
    ["3M", { from_date: "2026-06-01", to_date: "2026-08-30" }, 2],
    ["12M", { from_date: "2025-09-01", to_date: "2026-08-30" }, 0],
  ];

  const windowFor = (filter: { from_date: string; to_date: string }) =>
    buildWindow(DAY_ONE, resolveBounds(DAY_ONE, filter, TODAY), TODAY, MAX_SPAN_DAYS);

  it("first reproduces the measured spread, or the rest tests nothing", () => {
    for (const [name, filter, expected] of PERIODS) {
      const raw = perElapsedDay(windowFor(filter).days);
      expect(Math.round(raw ?? Number.NaN), `${name}: the old denominator`).toBe(expected);
    }
  });

  it("gives the same daily amount in all five through the filter", () => {
    for (const [name, filter] of PERIODS) {
      const covered = coveredDays(windowFor(filter).days, LEDGER);
      // 156.90 over the three days that exist.
      expect(perElapsedDay(covered), `${name}: daily amount`).toBeCloseTo(TOTAL / 3, 6);
    }
  });

  it("leaves the SUM alone — the days that drop out carry zero", () => {
    for (const [name, filter] of PERIODS) {
      const covered = coveredDays(windowFor(filter).days, LEDGER);
      expect(sumOf(covered), `${name}: sum`).toBeCloseTo(TOTAL, 6);
    }
  });

  it("no longer counts an empty day that lies before the ledger", () => {
    const covered = coveredDays(windowFor(PERIODS[4]![1]).days, LEDGER);
    const past = covered.filter((d) => !d.future);
    expect(past.length, "three days, not 364").toBe(3);
    expect(past.filter((d) => d.total === 0).length, "and so no 361 quiet days").toBe(0);
  });

  it("filters nothing out while the start of the ledger is unknown", () => {
    // The query has not arrived yet, or holds nothing. Throwing days away on a guess is the same
    // mistake the other way round.
    const all = windowFor(PERIODS[4]![1]).days;
    expect(coveredDays(all, null)).toHaveLength(all.length);
  });

  it("leaves a window that falls entirely inside the ledger untouched", () => {
    // The ordinary case, and the reason this is a boundary and not a threshold: with history
    // nothing changes, so this repair is invisible once a month is on the books.
    const bounds = resolveBounds(ROWS, PERIOD, NOW);
    const full = buildWindow(ROWS, bounds, NOW, MAX_SPAN_DAYS).days;
    const covered = coveredDays(full, new Date(2025, 2, 1));
    expect(covered).toHaveLength(full.length);
    expect(sumOf(covered)).toBeCloseTo(sumOf(full), 6);
  });
});

describe("a day no exchange rate converts is withheld, not a day without spending (#1708)", () => {
  // 1-5 September, the 5th running: 10 spent on the 1st, the 3rd withheld, nothing on the others.
  const rows: DailySpendRow[] = [
    { day: "2026-09-01", total: 10, count: 1 },
    { day: "2026-09-03", total: null, count: 1 },
  ];
  const bounds = { from: new Date(2026, 8, 1), to: new Date(2026, 8, 5) };
  const now = new Date(2026, 8, 5, 12);

  it("keeps the withheld day null and fills a day without a row as a measured zero", () => {
    const days = buildWindow(rows, bounds, now, MAX_SPAN_DAYS).days;
    expect(days.map((d) => d.total)).toEqual([10, 0, null, 0, 0]);
  });

  it("has no per-day figure while an elapsed day is withheld", () => {
    expect(perElapsedDay(buildWindow(rows, bounds, now, MAX_SPAN_DAYS).days)).toBeNull();
  });

  it("still divides when every elapsed day is measured", () => {
    const measured = rows.filter((r) => r.total !== null);
    expect(perElapsedDay(buildWindow(measured, bounds, now, MAX_SPAN_DAYS).days)).toBe(2);
  });

  it("has no period total while a day inside it is withheld", () => {
    expect(periodTotal(rows, bounds)).toBeNull();
    expect(periodTotal(rows, { from: bounds.from, to: new Date(2026, 8, 2) })).toBe(10);
  });
});

/** What the backend holds over the whole period — the figure the card's total must match. Null
 *  when a day inside the period was withheld (#1708). The reference sum, so it lives here. */
function periodTotal(
  rows: readonly DailySpendRow[],
  bounds: { from: Date; to: Date },
): number | null {
  const iso = (d: Date) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const from = iso(bounds.from);
  const to = iso(bounds.to);
  let sum = 0;
  for (const r of rows) {
    if (r.day < from || r.day > to) continue;
    if (r.total === null) return null;
    sum += Math.max(0, r.total);
  }
  return sum;
}
