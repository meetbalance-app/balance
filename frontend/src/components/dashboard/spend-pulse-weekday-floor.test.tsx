/**
 * No weekday histogram before every weekday has come round twice (#1687).
 *
 * MEASURED ON A FRESH INSTANCE, 2 October 2026, the board full (`dashboard.rest` off on the
 * server): one account, three days of bookings, and Uitgavenpatroon drew its weekday histogram,
 * "ma di wo do vr za zo · per weekdag", with a bar for each weekday the ledger had seen once.
 * Every bar was one day wearing the word average, and the tallest one marked as the busiest. The
 * sentence under it, "Busiest day", already waits for two turns of the week
 * (`spend-pulse-cycle.ts`); the histogram it summarises now waits for the same floor.
 *
 * A day the server withheld still draws the histogram once the week has come round twice, with
 * no bar for the withheld weekday (#1708): the floor is on the turns, not on every day being
 * measured.
 */
import { renderWithI18n as render } from "@/test/render";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const served = vi.hoisted(() => ({
  days: [] as { day: string; total: number | null; count: number }[],
  earliest: "2026-09-23",
}));

vi.mock("@/hooks/queries/dashboard", () => ({
  useDailySpend: () => ({
    data: { days: served.days },
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: 1,
  }),
}));

vi.mock("@/hooks/use-api", () => ({
  useFirstWholeMonth: () => ({ data: { cashflow_first_day: served.earliest } }),
}));

import { SpendPulse } from "./spend-pulse";

const SEPTEMBER = { from_date: "2026-09-01", to_date: "2026-09-25" };

/** Every day of September up to the 25th, spending a little more on Saturdays. */
function wholeMonth(): { day: string; total: number | null; count: number }[] {
  return Array.from({ length: 25 }, (_, i) => {
    const day = `2026-09-${String(i + 1).padStart(2, "0")}`;
    const saturday = new Date(`${day}T12:00:00`).getDay() === 6;
    return { day, total: saturday ? 80 : 20, count: 1 };
  });
}

const histogram = (container: HTMLElement) =>
  container.textContent?.includes(en.spendPulse.perWeekday) ?? false;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-09-25T12:00:00"));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the weekday histogram", () => {
  it("is not drawn from a ledger three days old", () => {
    served.earliest = "2026-09-23";
    served.days = [
      { day: "2026-09-23", total: 65.61, count: 2 },
      { day: "2026-09-24", total: 62.79, count: 2 },
      { day: "2026-09-25", total: 28.5, count: 1 },
    ];
    const { container } = render(<SpendPulse period={SEPTEMBER} periodLabel="September" />);
    expect(container.textContent, "the strip itself is drawn").toContain(en.spendPulse.title);
    expect(histogram(container), "one turn of the week is no weekday average").toBe(false);
  });

  it("is drawn once every weekday has come round twice", () => {
    served.earliest = "2026-09-01";
    served.days = wholeMonth();
    const { container } = render(<SpendPulse period={SEPTEMBER} periodLabel="September" />);
    expect(histogram(container)).toBe(true);
  });

  it("waits for the 14th of the running month on any ledger, not only a young one", () => {
    // The floor counts the PERIOD's days, so a ledger of years draws no histogram from the 1st
    // to the 13th of the running month either. Pinned so the reach is a decision on record.
    served.earliest = "2024-01-01";
    served.days = wholeMonth().slice(0, 13);
    vi.setSystemTime(new Date("2026-09-13T12:00:00"));
    const on13th = render(
      <SpendPulse
        period={{ from_date: "2026-09-01", to_date: "2026-09-13" }}
        periodLabel="September"
      />,
    );
    expect(histogram(on13th.container), "13 September: Monday has come round once").toBe(false);
    on13th.unmount();

    served.days = wholeMonth().slice(0, 14);
    vi.setSystemTime(new Date("2026-09-14T12:00:00"));
    const on14th = render(
      <SpendPulse
        period={{ from_date: "2026-09-01", to_date: "2026-09-14" }}
        periodLabel="September"
      />,
    );
    expect(histogram(on14th.container), "14 September: every weekday twice").toBe(true);
  });

  it("is still drawn over a withheld day once the week has come round twice (#1708)", () => {
    served.earliest = "2026-09-01";
    served.days = wholeMonth().map((d) => (d.day === "2026-09-10" ? { ...d, total: null } : d));
    const { container } = render(<SpendPulse period={SEPTEMBER} periodLabel="September" />);
    expect(histogram(container)).toBe(true);
  });
});
