/**
 * The phone's annual chart begins where the server begins (#1975).
 *
 * A linked account whose history starts on 17 June, and one hand-kept booking of 10 May. The
 * year's months come from `/dashboard/annual`, on the cashflow filter: the linked account only, so
 * May arrives as a 0/0/0 row like every month before the ledger. The chart started at the month of
 * `/transactions/date-range`, which counts the cash tin too, and drew May as a measured zero. It
 * starts at the month of the cashflow's first day now (`/dashboard/first-whole-month`), June.
 */
import { renderWithI18n as render } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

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

vi.mock("next/navigation", () => ({
  usePathname: () => "/reports",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

/** The cashflow filter's year: nothing before June, figures from June to September. */
const FIGURES: Record<number, { income: number; expenses: number; net: number }> = {
  6: { income: 0, expenses: 500, net: -500 },
  7: { income: 2000, expenses: 900, net: 1100 },
  8: { income: 2000, expenses: 1100, net: 900 },
  9: { income: 2000, expenses: 800, net: 1200 },
};
const ANNUAL = {
  year: 2026,
  total_income: 6000,
  total_expenses: 3300,
  total_net: 2700,
  months: Array.from({ length: 12 }, (_, i) => ({
    month: i + 1,
    ...(FIGURES[i + 1] ?? { income: 0, expenses: 0, net: 0 }),
  })),
  categories: [],
  prev_year_income: null,
  prev_year_expenses: null,
  prev_year_net: null,
  unconvertible_currencies: [],
};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useAnnualReport: () => ({ data: ANNUAL, isLoading: false, isError: false }),
    // Every account, the cash tin included.
    useTransactionsDateRange: () => ({
      data: { earliest: "2026-05-10", latest: "2026-09-25" },
      isLoading: false,
      isError: false,
    }),
    // The server's answer for the cashflow filter the year's months are counted on.
    useFirstWholeMonth: () => ({
      data: { cashflow: "2026-07-01", spend: "2026-06-01", cashflow_first_day: "2026-06-17" },
      isLoading: false,
      isError: false,
    }),
  };
});

import { MobileReports } from "./mobile-reports";

/** The month names on the annual chart's axis; null when there is no chart. */
function chartAxis(): string[] | null {
  const chart = document.querySelector("svg.tabular");
  if (!chart) return null;
  return Array.from(
    chart.querySelectorAll('text[text-anchor="middle"]'),
    (n) => n.textContent ?? "",
  );
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-09-25T12:00:00"));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the phone's annual chart on a young bank link beside an older hand-kept row", () => {
  it("starts at the month of the cashflow's first day, not the date range's", () => {
    render(<MobileReports />);
    const axis = chartAxis() ?? [];
    expect(axis, "June to September, no May drawn as a zero").toHaveLength(4);
    expect(axis[0]).toMatch(/^jun/i);
  });
});
