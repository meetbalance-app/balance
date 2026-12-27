/**
 * The month-on-month pills follow the chosen month (#1540).
 *
 * The band asked `/dashboard/cashflow` with no dates, which the server answers with the running
 * month alone: one point where a comparison needs two, so the Income, Expenses and Cashflow pills
 * never appeared. Asking for six months instead would have switched them on against TODAY, and a
 * reader on an old month would have read a comparison with the wrong month. A calendar month that
 * has ended now asks for itself and the month before it, and each pill sets the two against each
 * other.
 *
 * The mock answers by the window asked, as the server does — no dates is the running month alone,
 * with figures of its own — and keeps every window asked, so a pill cannot come out right by luck.
 */
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { CashflowPoint, DashboardPeriodFilter } from "@/lib/types";
import { formatDecimal, formatEur } from "@/lib/utils";

const state = vi.hoisted(() => ({
  summary: {
    total_income_month: 3100 as number | null,
    total_expenses_month: 2480 as number | null,
    cashflow_month: 620 as number | null,
  },
  /* The first whole month on the cashflow filter (#1744): a ledger from 12 June 2025. */
  firstWhole: "2025-07-01" as string | null,
  asked: [] as string[],
  byWindow: {
    /* The month before ALONE (#2826, APP-2): asked beside the month on screen it would be a share
       of the two months' total, a cent off its own Expenses with a foreign currency. */
    "2026-02-01..2026-02-28": [{ month: "2026-02", income: 2500, expenses: 3100, net: -600 }],
    "2025-12-01..2025-12-31": [{ month: "2025-12", income: 2500, expenses: 3100, net: -600 }],
    // No dates: the running month alone, the server's default.
    "..": [{ month: "2026-09", income: 4000, expenses: 1000, net: 3000 }],
  } as Record<string, Omit<CashflowPoint, "base_currency">[]>,
}));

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
    useFirstWholeMonth: () => ({ data: { cashflow: state.firstWhole, spend: state.firstWhole } }),
    useDashboardSummary: () => ({
      data: state.summary,
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 0,
    }),
    /* ONE MOCK, EVERY WINDOW: the answer depends on the window asked, and a window is only
       counted as asked when the query is switched on. */
    useCashflow: (filter: DashboardPeriodFilter = {}, enabled = true) => {
      const key = `${filter.from_date ?? ""}..${filter.to_date ?? ""}`;
      if (enabled) state.asked.push(key);
      return {
        data: enabled ? state.byWindow[key] : undefined,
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
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({ "/api/v1/dashboard/financial-health": NO_ANSWER, "/api/v1/region": NO_ANSWER }),
);

const MARCH = { from_date: "2026-03-01", to_date: "2026-03-31" };

/** What each month-on-month pill says, in the band's order: Income, Expenses, Cashflow. */
function pills(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll('[title="vs. last period"]')).map(
    (pill) => pill.textContent ?? "",
  );
}

/** The windows asked, once each — a re-render asks the same window again. */
function asked(): string[] {
  return [...new Set(state.asked)];
}

beforeEach(() => {
  // The running month is September 2026, so March and January have ended.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-09-25T12:00:00"));
  state.summary = { total_income_month: 3100, total_expenses_month: 2480, cashflow_month: 620 };
  state.firstWhole = "2025-07-01";
  state.asked.length = 0;
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the month-on-month pills (#1540)", () => {
  it("compare an old month with the month before THAT month, not with today", () => {
    const { container } = renderWithI18n(<KpiHero period={MARCH} periodLabel="March 2026" />);

    expect(asked(), "the month before March, alone, and no other window").toEqual([
      "2026-02-01..2026-02-28",
    ]);
    expect(pills(container)).toEqual([
      // Income: 3,100 against February's 2,500.
      `${formatDecimal(24, 0)}%`,
      // Expenses: 2,480 against February's 3,100.
      `${formatDecimal(20, 0)}%`,
      // Cashflow, as an amount: 620 against February's -600.
      formatEur(1220, "row"),
    ]);
  });

  it("reach back across the turn of the year", () => {
    const { container } = renderWithI18n(
      <KpiHero period={{ from_date: "2026-01-01", to_date: "2026-01-31" }} periodLabel="January" />,
    );

    expect(asked()).toEqual(["2025-12-01..2025-12-31"]);
    expect(pills(container)).toHaveLength(3);
  });

  it("compare nothing while the month before began before the ledger (#1538)", () => {
    // The ledger begins on 14 February: the server sums half a February, and a whole March set
    // against it would read as growth. Its first whole month is March.
    state.firstWhole = "2026-03-01";

    const { container } = renderWithI18n(<KpiHero period={MARCH} periodLabel="March 2026" />);

    expect(asked(), "February is asked, and the ledger withholds it").toEqual([
      "2026-02-01..2026-02-28",
    ]);
    expect(pills(container)).toEqual([]);
  });

  it("draw no percentage beside a withheld Income, and keep the Expenses pill", () => {
    state.summary = { total_income_month: null, total_expenses_month: 2480, cashflow_month: null };

    const { container } = renderWithI18n(<KpiHero period={MARCH} periodLabel="March 2026" />);

    const said = pills(container);
    expect(said, "a withheld income is not a fall to zero").not.toContain(
      `${formatDecimal(100, 0)}%`,
    );
    expect(said, "withholding is per figure").toContain(`${formatDecimal(20, 0)}%`);
  });

  it("ask nothing on a salary cycle, and draw no pill", () => {
    const { container } = renderWithI18n(
      <KpiHero period={{ from_date: "2026-08-25", to_date: "2026-09-24" }} periodLabel="Cycle" />,
    );

    expect(asked()).toEqual([]);
    expect(pills(container)).toEqual([]);
  });

  it("ask nothing on the month still running, which keeps its to-date Expenses pill alone", () => {
    const { container } = renderWithI18n(
      <KpiHero
        period={{ from_date: "2026-09-01", to_date: "2026-09-25" }}
        periodLabel="This month"
      />,
    );

    expect(asked()).toEqual([]);
    expect(pills(container)).toEqual([]);
    expect(screen.getByText(/more than to|less than to/)).toBeInTheDocument();
  });

  it("ask nothing on the running month's last day either", () => {
    vi.setSystemTime(new Date("2026-09-30T12:00:00"));

    const { container } = renderWithI18n(
      <KpiHero
        period={{ from_date: "2026-09-01", to_date: "2026-09-30" }}
        periodLabel="This month"
      />,
    );

    expect(asked(), "the last day is still the month to date").toEqual([]);
    expect(pills(container)).toEqual([]);
  });
});
