/**
 * A day before the ledger gets no mark on the strip (#1538).
 *
 * MEASURED ON A FRESH INSTANCE, 25 September 2026: one account, six transactions on 23-25
 * September, the board on the current month. The strip opened with 22 stubs for 1-22 September,
 * the 3px mark that means "measured, nothing spent", on days the account did not exist. The
 * figures already stopped at the ledger (`spend-pulse-window-names-itself.test.tsx`); the drawing
 * did not. A day before the ledger now gets what a future day gets: its slot and no mark.
 *
 * A mark is a slot with a height. Both drawings are covered: one bar per day, and one bar per
 * week once the period is too long for days, where a week wholly before the ledger stays empty.
 */
import { renderWithI18n as render } from "@/test/render";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

/** The measured day-one ledger: 65,61 + 62,79 + 28,50 = 156,90 over 23-25 September. */
const daily = {
  days: [
    { day: "2026-09-23", total: 65.61, count: 2 },
    { day: "2026-09-24", total: 62.79, count: 2 },
    { day: "2026-09-25", total: 28.5, count: 1 },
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
  useFirstWholeMonth: () => ({ data: { cashflow_first_day: "2026-09-23" } }),
}));

import { SpendPulse } from "./spend-pulse";

/** The board's current month on the day of the measurement. */
const SEPTEMBER = { from_date: "2026-09-01", to_date: "2026-09-25" };
/** Twelve whole months to the same day: 360 days, which the strip draws one week per bar. */
const TWELVE_MONTHS = { from_date: "2025-10-01", to_date: "2026-09-25" };

/** Each slot of the strip, and whether it carries a mark. */
function marks(container: HTMLElement): boolean[] {
  const strip = container.querySelector('[data-vorm="staven onder"]');
  if (!strip) throw new Error("the strip was not drawn");
  return Array.from(strip.children, (slot) => (slot as HTMLElement).style.height !== "");
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-09-25T12:00:00"));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the strip on a ledger younger than the period", () => {
  it("draws the three days that happened and no stub before them", () => {
    const { container } = render(<SpendPulse period={SEPTEMBER} periodLabel="September" />);
    const drawn = marks(container);
    expect(drawn, "every day of the period keeps its slot").toHaveLength(25);
    expect(drawn.slice(0, 22), "1-22 September, before the account existed").not.toContain(true);
    expect(drawn.slice(22), "23-25 September").toEqual([true, true, true]);
  });

  it("leaves a week wholly before the ledger empty when a bar is a week", () => {
    const { container } = render(<SpendPulse period={TWELVE_MONTHS} periodLabel="12M" />);
    const drawn = marks(container);
    expect(drawn, "360 days in weeks").toHaveLength(52);
    // Only the last week, 19-25 September, holds a day the ledger covers.
    expect(drawn.filter(Boolean)).toHaveLength(1);
    expect(drawn[drawn.length - 1]).toBe(true);
  });
});
