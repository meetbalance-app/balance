/**
 * A day the server withheld is not a day without spending (#1708).
 *
 * `/dashboard/daily-spend` sends `total: null` for a day holding an amount in a currency with no
 * exchange rate. The card turned that null into 0 with `?? 0`: the day was drawn as a measured
 * zero, counted among the days without spending, and pulled the average per day down, with no
 * dash and no word about it. The rule it follows now is the server's `any_unmeasured`: a figure
 * over a series with a hole in it is withheld, not computed over the days that survived.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

/** 1-3 September: 40 spent on the 1st, the 2nd withheld, nothing on the 3rd. */
const daily = {
  days: [
    { day: "2026-09-01", total: 40, count: 1 },
    { day: "2026-09-02", total: null, count: 1 },
  ],
};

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
  useFirstWholeMonth: () => ({ data: { cashflow_first_day: "2026-09-01" } }),
}));

import { SpendPulse } from "./spend-pulse";

const PERIOD = { from_date: "2026-09-01", to_date: "2026-09-03" };

/** Each slot of the strip, and whether it carries a mark. */
function marks(container: HTMLElement): boolean[] {
  const strip = container.querySelector('[data-vorm="staven onder"]');
  if (!strip) throw new Error("the strip was not drawn");
  return Array.from(strip.children, (slot) => (slot as HTMLElement).style.height !== "");
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-09-03T12:00:00"));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("a withheld day on the spending pulse", () => {
  it("prints a dash for the average per day and for the total, not a figure", () => {
    const { container } = render(<SpendPulse period={PERIOD} periodLabel="September" />);
    const answer = container.querySelector(".num.tabular");
    expect(answer?.textContent, "the average per day").toBe("—");
    expect(screen.getByText("total").querySelector("b")?.textContent, "the total").toBe("—");
    expect(screen.queryByText(/€\s*13/), "40 over three days, as if the 2nd were 0").toBeNull();
  });

  it("does not count the withheld day as a day without spending", () => {
    render(<SpendPulse period={PERIOD} periodLabel="September" />);
    expect(screen.getByText(/1 day without spending/)).toBeInTheDocument();
    expect(screen.queryByText(/2 days without spending/)).toBeNull();
  });

  it("draws no mark for the withheld day, where a measured zero keeps its stub", () => {
    const { container } = render(<SpendPulse period={PERIOD} periodLabel="September" />);
    expect(marks(container)).toEqual([true, false, true]);
  });
});
