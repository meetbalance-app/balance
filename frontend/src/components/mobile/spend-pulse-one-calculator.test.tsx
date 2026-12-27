/**
 * One calculator for "per day" — the phone card is measured against the desktop's rule.
 *
 * MEASURED ON A REAL INSTANCE, 30 August 2026, and this is the number that made the rule a rule:
 * one account, six transactions over three calendar days, default period = the current month
 * (30 days elapsed of 31). The desktop card printed **€ 5/day**; the phone printed **€ 52/day**.
 * Same ledger, same day, same reader — a factor of ten, because the phone divided by the days
 * that carried a charge and the desktop by the days that had elapsed.
 *
 * A CALLER TEST, NOT A HELPER TEST. `perElapsedDay` has its own unit test in
 * `spend-pulse-window.test.ts`; that one would stay green if this card stopped calling it, which
 * is exactly how the divergence happened in the first place. So this renders the card and reads
 * the sentence a reader sees.
 */
import { renderWithI18n as render } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import {
  STRIP_DAYS,
  buildWindow,
  perElapsedDay,
  resolveBounds,
  type DailySpendRow,
} from "@/components/dashboard/spend-pulse-window";

/** The measured fresh-install shape: three days with a charge inside a thirty-day window. */
const ROWS: DailySpendRow[] = [
  { day: "2026-08-28", total: 65.61, count: 2 },
  { day: "2026-08-29", total: 62.79, count: 2 },
  { day: "2026-08-30", total: 28.5, count: 1 },
];
const PERIOD = { from_date: "2026-08-01", to_date: "2026-08-30", label: "August 2026" };

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useDailySpend: () => ({ data: { days: ROWS }, isLoading: false, isError: false }),
  };
});

import { SpendPulseCard } from "./mobile-dashboard-cards";

describe("the phone's spending pulse divides the way the desktop does", () => {
  it("reports spend per ELAPSED day, not per day that carried a charge", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-30T12:00:00"));
    try {
      const total = ROWS.reduce((s, r) => s + (r.total ?? Number.NaN), 0); // 156.90
      const perActiveDay = total / ROWS.length; // 52.30 — the figure this card used to print
      const window = buildWindow(
        ROWS,
        resolveBounds(ROWS, { from_date: PERIOD.from_date, to_date: PERIOD.to_date }, new Date()),
        new Date(),
        STRIP_DAYS,
      );
      const perDay = perElapsedDay(window.days) ?? Number.NaN; // 5.23

      // The premise, asserted rather than assumed: the two rules really are far apart here, so a
      // card that happened to print either one would not accidentally satisfy this test.
      expect(perActiveDay / perDay).toBeGreaterThan(9);

      render(<SpendPulseCard period={PERIOD} />);
      const text = document.body.textContent ?? "";

      // Read through the same rounding the card uses (whole euros in a "row" amount), so this
      // asserts WHICH figure reached the formatter and not the locale's grouping.
      expect(text).toContain(String(Math.round(perDay)));
      expect(text).not.toContain(String(Math.round(perActiveDay)));
    } finally {
      vi.useRealTimers();
    }
  });
});
