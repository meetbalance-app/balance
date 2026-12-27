/**
 * Reports › Cash flow on the phone counts whole months only (#1687).
 *
 * MEASURED ON A FRESH INSTANCE, 2 October 2026: a ledger begun on 30 September, and the tab read
 * "Positive months 0 · Negative months 2 · Avg net −€ 41" — one day of September and two of
 * October, each counted as a month and averaged as one. The desktop's Income versus expenses card
 * says nothing per month before one whole month (`MIN_WHOLE_MONTHS`, #1538): a month counts once
 * it has ended and the ledger already existed on its 1st, the server's rule for the cashflow scope
 * (`useFirstWholeMonth`, #1744). The three tiles now count and average those months, and below one
 * they print the dash, never a count of nought beside months that do hold figures.
 */
import type { ReactNode } from "react";

import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import { NOT_MEASURED, formatEur } from "@/lib/utils";

const served = vi.hoisted(() => ({
  months: [] as {
    month: number;
    income: number | null;
    expenses: number | null;
    net: number | null;
  }[],
  earliest: "2026-09-30",
  firstWhole: "2026-10-01" as string | null,
}));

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
  usePathname: () => "/insights",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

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
    useFirstWholeMonth: () => ({
      data: {
        cashflow: served.firstWhole,
        spend: served.firstWhole,
        cashflow_first_day: served.earliest,
      },
      isLoading: false,
      isError: false,
    }),
    useIncomeSources: () => ({ data: [], isLoading: false, isError: false }),
    useAnnualReport: () => ({
      data: {
        year: 2026,
        total_income: 75,
        total_expenses: 156.9,
        total_net: -81.9,
        months: served.months,
        categories: [],
        prev_year_income: null,
        prev_year_expenses: null,
        prev_year_net: null,
        unconvertible_currencies: [],
      },
      isLoading: false,
      isError: false,
    }),
  };
});

import { MobileReports } from "./mobile-reports";

/** Twelve months as `/dashboard/annual` sends them, the given ones filled. */
function year(filled: Record<number, [number, number]>) {
  return Array.from({ length: 12 }, (_, i) => {
    const [income, expenses] = filled[i + 1] ?? [0, 0];
    return { month: i + 1, income, expenses, net: income - expenses };
  });
}

/** The three tiles of the Cash flow tab, opened on a fresh screen, as label → value. */
function tiles(): Record<string, string> {
  render(<MobileReports />);
  fireEvent.click(screen.getByLabelText(en.mobile.tab.cashflow));
  const out: Record<string, string> = {};
  for (const label of [en.mobile.cfPositive, en.mobile.cfNegative, en.mobile.cfAvgNet]) {
    out[label] = screen.getByText(label).nextElementSibling?.textContent ?? "";
  }
  return out;
}

/** The same three tiles, as label → the class list of the value under the label. */
function inks(): Record<string, string> {
  render(<MobileReports />);
  fireEvent.click(screen.getByLabelText(en.mobile.tab.cashflow));
  const out: Record<string, string> = {};
  for (const label of [en.mobile.cfPositive, en.mobile.cfNegative, en.mobile.cfAvgNet]) {
    out[label] = screen.getByText(label).nextElementSibling?.className ?? "";
  }
  return out;
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 2, 12));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("Reports › Cash flow on the phone", () => {
  it("counts no month and averages none on a ledger three days old", () => {
    // 30 September, then 1 and 2 October: no month the ledger saw from its 1st has ended.
    served.earliest = "2026-09-30";
    served.firstWhole = "2026-10-01";
    served.months = year({ 9: [0, 65.61], 10: [75, 91.29] });
    expect(tiles()).toEqual({
      [en.mobile.cfPositive]: NOT_MEASURED,
      [en.mobile.cfNegative]: NOT_MEASURED,
      [en.mobile.cfAvgNet]: NOT_MEASURED,
    });
  });

  it("draws the three dashes in the one ink of a figure not measured", () => {
    // Two dashes went muted and the third, Avg net, kept the primary ink: `netTone(null)` is no
    // class at all, so one row said "not measured" in two inks.
    served.earliest = "2026-09-30";
    served.firstWhole = "2026-10-01";
    served.months = year({ 9: [0, 65.61], 10: [75, 91.29] });
    for (const [label, ink] of Object.entries(inks())) {
      expect(ink.split(/\s+/), label).toContain("text-text-muted");
    }
  });

  it("reads the dash all through January on any ledger, not only a young one", () => {
    // The tab is a calendar year and the running month no longer counts, so in January the year
    // on screen has no month that has ended, however long the history. Pinned so the reach is a
    // decision on record rather than a side effect.
    vi.setSystemTime(new Date(2027, 0, 15, 12));
    served.earliest = "2024-01-01";
    served.firstWhole = "2024-01-01";
    served.months = year({ 1: [2000, 1800] });
    expect(tiles()).toEqual({
      [en.mobile.cfPositive]: NOT_MEASURED,
      [en.mobile.cfNegative]: NOT_MEASURED,
      [en.mobile.cfAvgNet]: NOT_MEASURED,
    });
  });

  it("counts and averages the whole months, and neither the first part-month nor the running one", () => {
    // Begun on 15 June: July, August and September are whole; June and October are not.
    served.earliest = "2026-06-15";
    served.firstWhole = "2026-07-01";
    served.months = year({
      6: [0, 400],
      7: [2000, 1900],
      8: [2000, 2050],
      9: [2000, 1970],
      10: [75, 91.29],
    });
    expect(tiles()).toEqual({
      [en.mobile.cfPositive]: "2",
      [en.mobile.cfNegative]: "1",
      [en.mobile.cfAvgNet]: formatEur((100 - 50 + 30) / 3, "sum"),
    });
  });

  it("withholds all three when a whole month could not be converted, as the desktop card does (#2011)", () => {
    // July, August and September are whole, and August's net is withheld. Left out, it read
    // "Positive 1 · Negative 1" and an average over two months of three.
    served.earliest = "2026-06-15";
    served.firstWhole = "2026-07-01";
    served.months = year({ 7: [2000, 1900], 9: [2000, 2050] }).map((m) =>
      m.month === 8 ? { month: 8, income: null, expenses: 2050, net: null } : m,
    );
    expect(tiles()).toEqual({
      [en.mobile.cfPositive]: NOT_MEASURED,
      [en.mobile.cfNegative]: NOT_MEASURED,
      [en.mobile.cfAvgNet]: NOT_MEASURED,
    });
  });

  it("still counts the whole months when only a month that does not count is withheld (#2011)", () => {
    // The running month, October, is in neither the count nor the average, withheld or not.
    served.earliest = "2026-06-15";
    served.firstWhole = "2026-07-01";
    served.months = year({ 7: [2000, 1900], 8: [2000, 2050], 9: [2000, 1970] }).map((m) =>
      m.month === 10 ? { month: 10, income: null, expenses: 91.29, net: null } : m,
    );
    expect(tiles()).toEqual({
      [en.mobile.cfPositive]: "2",
      [en.mobile.cfNegative]: "1",
      [en.mobile.cfAvgNet]: formatEur((100 - 50 + 30) / 3, "sum"),
    });
  });

  it("gives the chart's axis one number of decimals, never a bare ,0K (her A12)", () => {
    // Thirty thousand in July puts the top of the axis at fifty: 50K, 33.3K, 16.7K, 0.
    served.earliest = "2026-06-15";
    served.firstWhole = "2026-07-01";
    served.months = year({ 7: [30000, 1900], 8: [2000, 2050], 9: [2000, 1970] });
    render(<MobileReports />);
    fireEvent.click(screen.getByLabelText(en.mobile.tab.cashflow));
    const labels = Array.from(document.querySelectorAll("svg text"))
      .map((text) => text.textContent ?? "")
      .filter((text) => /\d[KM]$/.test(text));
    expect(labels).toEqual(["50.0K", "33.3K", "16.7K"]);
  });
});
