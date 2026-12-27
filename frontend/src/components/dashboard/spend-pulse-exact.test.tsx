/**
 * The spend pulse's figures are exact (#1850).
 *
 * WHAT A WEEKDAY COSTS ABOVE AN AVERAGE DAY is the weekday's own spend less as many average days,
 * Σ − n × perDay, rounded once. Rounding the weekday's mean and the day's average first and
 * multiplying their difference by n multiplied each rounding by n: over a year of 52 Mondays it
 * printed €261 for €260.
 *
 * AND THE SUMS ROUND ON THE BASE THE ANSWER NAMES, not on the region's while `/region` has not
 * answered yet: a dinar answer added on the euro's grid was kept by the memo after the region
 * arrived.
 */
import { act } from "react";
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import en from "@/lib/i18n/messages/en.json";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { formatEur } from "@/lib/utils";

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

type Day = { day: string; total: number | null; count: number };
const served = vi.hoisted(() => ({
  answer: { base_currency: "EUR", days: [] as Day[] },
  earliest: "2025-01-01",
}));

vi.mock("@/hooks/queries/dashboard", () => ({
  useDailySpend: () => ({
    data: served.answer,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: 1,
  }),
}));

vi.mock("@/hooks/use-api", () => ({
  useFirstWholeMonth: () => ({ data: { cashflow_first_day: served.earliest } }),
}));

import { CardDrawerProvider } from "@/components/ui/card-drawer";
import { SpendPulse } from "./spend-pulse";

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-09-29T12:00:00"));
});

afterEach(() => {
  vi.useRealTimers();
  setInstallationRegion({ ...DEFAULT_REGION });
});

describe("what the busiest weekday costs above an average day", () => {
  it("is the weekday's spend less as many average days, rounded once", () => {
    /* 365 days from Tuesday 30 September 2025: 52 Mondays holding 520.26, the year 1,826.79.
       Exactly: 520.26 − 52 × 1,826.79 / 365 = 260.005 → €260. The rounded terms gave
       (10.01 − 5.00) × 52 = 260.52 → €261. */
    const days: Day[] = [];
    let monday = 0;
    let other = 0;
    for (
      let d = new Date("2025-09-30T12:00:00");
      iso(d) <= "2026-09-29";
      d.setDate(d.getDate() + 1)
    ) {
      const isMonday = d.getDay() === 1;
      const total = isMonday ? (monday++ === 0 ? 10.26 : 10) : other++ === 0 ? 5.49 : 4.17;
      days.push({ day: iso(d), total, count: 1 });
    }
    served.answer = { base_currency: "EUR", days };
    render(
      <CardDrawerProvider>
        <SpendPulse
          period={{ from_date: "2025-09-30", to_date: "2026-09-29" }}
          periodLabel="Year"
        />
      </CardDrawerProvider>,
    );
    fireEvent.click(screen.getByText(`${en.spendPulse.busiestDay}:`, { exact: false }));

    const line = screen.getByText(en.spendPulse.busiestExcess.replace("{day}", "Monday"));
    expect(line.parentElement?.textContent).toContain(formatEur(260, "row"));
    expect(line.parentElement?.textContent).not.toContain(formatEur(261, "row"));
  });
});

describe("the spend pulse on a dinar installation whose region answers late", () => {
  it("adds on the dinar's grid the answer names", () => {
    // 0.245 + 0.250 is 0.495 dinar (KWD 0 whole); on the euro's grid it was 0.25 + 0.25 (KWD 1).
    served.answer = {
      base_currency: "KWD",
      days: [
        { day: "2026-09-28", total: 0.245, count: 1 },
        { day: "2026-09-29", total: 0.25, count: 1 },
      ],
    };
    served.earliest = "2026-09-28";
    const period = { from_date: "2026-09-28", to_date: "2026-09-29" };
    const { rerender } = render(<SpendPulse period={period} periodLabel="Two days" />);
    act(() => setInstallationRegion({ ...DEFAULT_REGION, country: "KW", baseCurrency: "KWD" }));
    rerender(<SpendPulse period={period} periodLabel="Two days" />);

    const total = screen.getByText(en.spendPulse.totalInline, { exact: false });
    expect(total.textContent).toContain(formatEur(0.495, "row", "KWD"));
    expect(total.textContent).not.toContain(formatEur(0.5, "row", "KWD"));
  });
});
