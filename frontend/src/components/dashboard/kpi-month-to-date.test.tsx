/**
 * F18 in the comparison pill — her answer of 21 September 2026 on #1080.
 *
 * In month mode the Expenses pill compared a month in progress with a whole one: "−38 %" on the
 * 20th, every month, until the reader learned to ignore it. Her first answer put a shadow stripe on
 * "the meters"; the four figures of the band have no bar, and she withdrew the stripe. What she
 * kept: like against like, in the pill the band already has, only while the period is the month to
 * date — "€ 214 more than to 20 Sep" — with the full sentence ("expenses 1 – 20 Sep against
 * 1 – 20 Aug") in the provenance popover behind the figure. Every other period keeps the pill it
 * has: a percentage against last period.
 *
 * The window the pill compares against is a second summary from the server over the previous
 * month's first day to the same day; the band subtracts the two sums, as it already does for
 * cashflow. Both windows are asserted on the mock so the test cannot pass on a lucky fixture.
 */
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { DashboardPeriodFilter } from "@/lib/types";
import { installationToday } from "@/lib/dates";
import { formatEur, toIsoDate } from "@/lib/utils";

const summaries = vi.hoisted(() => ({
  byWindow: new Map<string, { total_income_month: number; total_expenses_month: number }>(),
  asked: [] as string[],
}));
/* The first whole month on the cashflow filter, as `useFirstWholeMonth` answers it (#1744): the
   previous window counts only from there (#1538). */
const ledger = vi.hoisted(() => ({ firstWhole: null as string | null }));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(""),
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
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

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    isPending: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useFirstWholeMonth: () => ({ data: { cashflow: ledger.firstWhole, spend: ledger.firstWhole } }),
    /* ONE MOCK, TWO WINDOWS: the band asks its own period and, in month mode, the previous month
       to the same day. The answer depends on the window asked, and every window asked is kept. */
    useDashboardSummary: (filter: DashboardPeriodFilter = {}) => {
      const key = `${filter.from_date ?? ""}..${filter.to_date ?? ""}`;
      summaries.asked.push(key);
      const found = summaries.byWindow.get(key);
      return {
        data: found ? { ...found, expense_trace: null } : undefined,
        isLoading: false,
        isFetching: false,
        isError: false,
        refetch: vi.fn(),
        dataUpdatedAt: 0,
      };
    },
  };
});

import { renderWithI18n, screen } from "@/test/render";
import { KpiHero } from "@/components/dashboard/kpi-hero";
import { FigureExplain } from "@/components/dashboard/figure-explain";
import type { FigureTrace } from "@/lib/types";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({ "/api/v1/dashboard/financial-health": NO_ANSWER, "/api/v1/region": NO_ANSWER }),
);

// The installation's day, as the app reads it (#1799) — not the test process's clock, which is
// another day for two hours every night (#1862).
const now = installationToday();
const today = toIsoDate(now);
const first = `${today.slice(0, 7)}-01`;
const prevFirst = new Date(now.getFullYear(), now.getMonth() - 1, 1);
const prevLast = new Date(now.getFullYear(), now.getMonth(), 0).getDate();
const prevTo = toIsoDate(
  new Date(prevFirst.getFullYear(), prevFirst.getMonth(), Math.min(now.getDate(), prevLast)),
);

beforeEach(() => {
  summaries.byWindow.clear();
  summaries.asked.length = 0;
  // The previous window's month is the first whole one: the boundary, inclusive.
  ledger.firstWhole = toIsoDate(prevFirst);
});

describe("the Expenses pill in month mode (F18, #1080)", () => {
  it("says how much more was spent than to the same day last month, as an amount with no cents", () => {
    summaries.byWindow.set(`${first}..${today}`, {
      total_income_month: 3100,
      total_expenses_month: 2480.4,
    });
    summaries.byWindow.set(`${toIsoDate(prevFirst)}..${prevTo}`, {
      total_income_month: 3000,
      total_expenses_month: 2266.1,
    });

    renderWithI18n(
      <KpiHero period={{ from_date: first, to_date: today }} periodLabel="This month" />,
    );

    expect(summaries.asked, "the previous month to the same day was asked").toContain(
      `${toIsoDate(prevFirst)}..${prevTo}`,
    );
    const pill = screen.getByText(/more than to/);
    expect(pill.textContent).toContain(formatEur(214, "sum"));
    expect(pill.textContent, "no cents on the difference").not.toMatch(/\.\d\d/);
    expect(pill.textContent, "no percentage in this mode").not.toContain("%");
    // The full sentence stands behind the figure, in the panel — reachable by its attribute.
    const badge = pill.closest("[title]");
    expect(badge?.getAttribute("title"), "the badge names the windows it compared").toMatch(
      /expenses .+ against .+/,
    );
  });

  it("compares nothing while the previous window lies before the ledger (#1538)", () => {
    /* Measured on a fresh instance: a ledger begun on 23 September, a previous window of 1–25
       August with no rows in it, summed by the server to € 0 — and the pill read "€ 157 more than
       to 25 Sep". Here the ledger's first whole month is this one, so the previous window always
       lies before it. */
    ledger.firstWhole = first;
    summaries.byWindow.set(`${first}..${today}`, {
      total_income_month: 75,
      total_expenses_month: 156.9,
    });
    summaries.byWindow.set(`${toIsoDate(prevFirst)}..${prevTo}`, {
      total_income_month: 0,
      total_expenses_month: 0,
    });

    const { container } = renderWithI18n(
      <KpiHero period={{ from_date: first, to_date: today }} periodLabel="This month" />,
    );

    expect(screen.queryByText(/more than to|less than to/)).toBeNull();
    expect(
      container.querySelector('[title*=" against "]'),
      "no badge names the two windows either",
    ).toBeNull();
  });

  it("keeps the ordinary percentage pill on any other period", () => {
    const from = "2026-03-01";
    const to = "2026-03-31";
    summaries.byWindow.set(`${from}..${to}`, {
      total_income_month: 3100,
      total_expenses_month: 2480,
    });

    renderWithI18n(<KpiHero period={{ from_date: from, to_date: to }} periodLabel="March 2026" />);

    expect(screen.queryByText(/more than to|less than to/)).toBeNull();
    expect(
      summaries.asked.filter((k) => k !== `${from}..${to}`),
      "no second window is asked outside month mode",
    ).toEqual([]);
  });

  it("carries the full sentence into the provenance panel, above the reservations, as one quiet line", () => {
    const trace: FigureTrace = {
      figure_id: "dashboard.expenses",
      spec_version: "expenses.v1",
      result: 2480.4,
      currency: "EUR",
      computed_at: "2026-09-20T00:00:00Z",
      side: "debit",
      flags: [],
      steps: [],
    };
    const { container } = renderWithI18n(
      <FigureExplain
        trace={trace}
        id="probe"
        comparison="expenses 1 – 20 Sep 2026 against 1 – 20 Aug 2026"
      />,
    );
    const line = container.querySelector("[data-figure-comparison]");
    expect(line?.textContent).toBe("expenses 1 – 20 Sep 2026 against 1 – 20 Aug 2026");
    // One foot, still — the sentence is a line, not a door.
    expect(container.querySelectorAll("a").length).toBe(1);
  });
});
