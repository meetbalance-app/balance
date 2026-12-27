/**
 * THE ANSWER NAMES ITS OWN WINDOW.
 *
 * Measured on the day-one instance (30 August 2026, one account, six transactions over three
 * days, € 156,90): the same total printed as € 52 / € 22 / € 5 / € 2 / € 0 "gemiddeld per dag"
 * across the five periods in the picker, and at twelve months the card told the reader they spend
 * nothing per day. The axis under the strip named the window; the figure above it did not.
 *
 * `spend-pulse-window.test.ts` pins the arithmetic. This file pins the two things only a render
 * can show: that the figure the reader sees is the covered one, and that the label says which
 * window it covers when that window is narrower than the period they chose.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeAll, describe, expect, it, vi } from "vitest";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

/** The measured day-one ledger: 65,61 + 62,79 + 28,50 = 156,90 over 28-30 August. */
const DAYS = [
  { day: "2026-08-28", total: 65.61, count: 2 },
  { day: "2026-08-29", total: 62.79, count: 2 },
  { day: "2026-08-30", total: 28.5, count: 2 },
];

const daily = { days: DAYS };
let earliest: string | undefined = "2026-08-28";

vi.mock("@/hooks/queries/dashboard", () => ({
  useDailySpend: () => ({
    data: daily,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: 1,
  }),
}));

vi.mock("@/hooks/use-api", () => ({
  useFirstWholeMonth: () => ({ data: earliest ? { cashflow_first_day: earliest } : undefined }),
}));

import { SpendPulse } from "./spend-pulse";

/** The twelve-month preset, the window where the old figure collapsed to zero. */
const TWELVE_MONTHS = { from_date: "2025-09-01", to_date: "2026-08-30" };

describe("a window wider than the ledger", () => {
  it("prints the figure over the days that exist, not over the calendar", () => {
    render(<SpendPulse period={TWELVE_MONTHS} periodLabel="12M" />);
    // 156,90 / 3 = 52,30, rounded to whole euros by formatEur's "row" kind.
    expect(screen.getByText(/€\s*52/), "the covered average").toBeInTheDocument();
    expect(screen.queryByText(/^€\s*0$/), "and not the division by 364 days").toBeNull();
  });

  it("says which window the figure covers", () => {
    render(<SpendPulse period={TWELVE_MONTHS} periodLabel="12M" />);
    // Her rule from the income-vs-expenditure repair: name the DATE, not the condition.
    expect(screen.getByText(/sinds|since/i)).toBeInTheDocument();
  });

  it("stops counting days the account did not exist for as days without spending", () => {
    render(<SpendPulse period={TWELVE_MONTHS} periodLabel="12M" />);
    expect(
      screen.queryByText(/361|dagen zonder uitgave|days without spending/i),
      "361 quiet days is 361 days before the first transaction",
    ).toBeNull();
  });

  it("keeps the period's total, which was never the part that was wrong", () => {
    render(<SpendPulse period={TWELVE_MONTHS} periodLabel="12M" />);
    expect(screen.getByText(/€\s*157/), "the sum stays").toBeInTheDocument();
  });
});

describe("a window the ledger fills", () => {
  it("leaves the label alone — there is nothing to name", () => {
    // "Alles" on the same install: the window IS the data, so the ordinary label stands and the
    // repair is invisible. Without this the fix could be "always say since {date}", which would
    // put a date on every card in the app from the second month onwards.
    render(
      <SpendPulse
        period={{ from_date: "2026-08-28", to_date: "2026-08-30" }}
        periodLabel="Alles"
      />,
    );
    expect(screen.getByText(/€\s*52/)).toBeInTheDocument();
    expect(screen.queryByText(/sinds|since/i)).toBeNull();
  });
});

describe("a ledger whose start is not known yet", () => {
  it("filters nothing, rather than dropping days on a guess", () => {
    earliest = undefined;
    try {
      render(<SpendPulse period={TWELVE_MONTHS} periodLabel="12M" />);
      // Back to the uncovered division — honest about what it does not know, and the state a
      // reader only sees for the moment before the query lands.
      expect(screen.queryByText(/sinds|since/i)).toBeNull();
    } finally {
      earliest = "2026-08-28";
    }
  });
});
