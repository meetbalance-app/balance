/**
 * The phone's average per day begins where the server begins (#1975).
 *
 * The desktop card's case on the phone: a linked account from 17 June, one hand-kept booking of
 * 10 May. The day rows count the cashflow filter, the linked account only; the card stopped its
 * denominator at `/transactions/date-range`, which counts the cash tin too. It reads the cashflow's
 * first day from `/dashboard/first-whole-month` now, as the desktop card does.
 *
 * 1010 over 17 June to 25 September is 101 days, 10 a day; from 10 May it was 139 days, 7 a day.
 */
import { renderWithI18n as render } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import { formatEur } from "@/lib/utils";

const ROWS = [
  { day: "2026-06-17", total: 500, count: 1 },
  { day: "2026-08-01", total: 300, count: 1 },
  { day: "2026-09-25", total: 210, count: 1 },
];
const PERIOD = { from_date: "2026-01-01", to_date: "2026-09-25", label: "Year to date" };

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useDailySpend: () => ({ data: { days: ROWS }, isLoading: false, isError: false }),
    // Every account, the cash tin included.
    useTransactionsDateRange: () => ({ data: { earliest: "2026-05-10", latest: "2026-09-25" } }),
    // The server's answer for the cashflow filter the day rows are counted on.
    useFirstWholeMonth: () => ({
      data: { cashflow: "2026-07-01", spend: "2026-06-01", cashflow_first_day: "2026-06-17" },
    }),
  };
});

import { SpendPulseCard } from "./mobile-dashboard-cards";

const perDay = (amount: number) =>
  en.mobile.avgPerDay.replace("{amount}", formatEur(amount, "row"));

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-09-25T12:00:00"));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the phone's spending pulse on a young bank link beside an older hand-kept row", () => {
  it("divides from the cashflow's first day, not from the date range's", () => {
    const { container } = render(<SpendPulseCard period={PERIOD} />);
    const text = container.textContent ?? "";
    expect(text, "1010 over 101 days").toContain(perDay(1010 / 101));
    expect(text, "not over the 139 days from 10 May").not.toContain(perDay(1010 / 139));
  });
});
