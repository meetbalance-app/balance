/**
 * The average per day begins where the server begins (#1975).
 *
 * A linked account whose history starts on 17 June, and one hand-kept booking of 10 May. The
 * card's days come from `/dashboard/daily-spend`, which counts the cashflow filter: the linked
 * account only. It stopped its denominator at `/transactions/date-range`, which counts every
 * account, so the cash tin's May row stretched the average over 38 days the figures never saw.
 * The server names the cashflow's own first day beside its first whole month
 * (`/dashboard/first-whole-month`), and the card divides from there.
 *
 * 500 + 300 + 210 = 1010 over 17 June to 25 September, 101 days: 10 a day. From the date range's
 * 10 May it was 139 days and 7 a day.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { formatDate, formatEur } from "@/lib/utils";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const daily = {
  days: [
    { day: "2026-06-17", total: 500, count: 1 },
    { day: "2026-08-01", total: 300, count: 1 },
    { day: "2026-09-25", total: 210, count: 1 },
  ],
};
/** What the server answers for this ledger: the cashflow filter starts on 17 June. */
const firstWholeMonth = {
  cashflow: "2026-07-01",
  spend: "2026-06-01",
  cashflow_first_day: "2026-06-17",
};
/** Every account, the cash tin included. */
const dateRange = { earliest: "2026-05-10", latest: "2026-09-25" };

vi.mock("@/hooks/queries/dashboard", () => ({
  useDailySpend: () => ({
    data: daily,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: 1,
  }),
  useFirstWholeMonth: () => ({ data: firstWholeMonth }),
}));

vi.mock("@/hooks/use-api", () => ({
  useTransactionsDateRange: () => ({ data: dateRange }),
  useFirstWholeMonth: () => ({ data: firstWholeMonth }),
}));

import { SpendPulse } from "./spend-pulse";

const YEAR_TO_DATE = { from_date: "2026-01-01", to_date: "2026-09-25" };

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-09-25T12:00:00"));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("a young bank link beside an older hand-kept row", () => {
  it("divides from the cashflow's first day, not from the date range's", () => {
    render(<SpendPulse period={YEAR_TO_DATE} periodLabel="Year to date" />);
    expect(
      screen.getByText(formatEur(1010 / 101, "row")),
      "1010 over 101 days",
    ).toBeInTheDocument();
    expect(
      screen.queryByText(formatEur(1010 / 139, "row")),
      "not over the 139 days from the cash tin's 10 May",
    ).toBeNull();
  });

  it("names the server's first day as the window it covers", () => {
    const { container } = render(<SpendPulse period={YEAR_TO_DATE} periodLabel="Year to date" />);
    const text = container.textContent ?? "";
    expect(text).toContain(formatDate("2026-06-17"));
    expect(text).not.toContain(formatDate("2026-05-10"));
  });
});
