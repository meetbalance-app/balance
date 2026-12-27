/**
 * A withheld figure compares with nothing (#1581).
 *
 * The band's income and expense pills took a withheld figure as 0 before comparing it
 * (`income ?? 0`), so a month a missing rate withheld read "100%" with the falling arrow beside
 * its dash: month on month for income, and a year back for both. A comparison needs both ends,
 * the figure itself included, so the pill stays away, as it does when the other end is missing.
 * Cashflow's pill set the dash in the expense ink: a direction nobody measured (#1458).
 */
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CashflowPoint } from "@/lib/types";

const served = vi.hoisted(() => ({
  summary: undefined as Record<string, unknown> | undefined,
  /** The months the band compares against, the shown one last. */
  series: [] as CashflowPoint[],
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
    useAccounts: () => ({ data: [{ id: "acc" }], isLoading: false }),
    useDashboardSummary: () => ({
      data: served.summary,
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 0,
    }),
    useCashflow: () => ({ data: served.series, isLoading: false }),
    // The ledger began long before the months compared, so the month before is one it saw (#1540).
    useFirstWholeMonth: () => ({ data: { cashflow: "2024-01-01", spend: "2024-01-01" } }),
    // Last year's three figures, all measured: only this year's side is withheld here.
    useDashboardSummaryYoy: () => ({
      data: { yoy_income: 3000, yoy_expenses: 2000, yoy_cashflow: 1000 },
    }),
  };
});

import { fireEvent, renderWithI18n, screen } from "@/test/render";
import { KpiHero } from "@/components/dashboard/kpi-hero";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({ "/api/v1/dashboard/financial-health": NO_ANSWER, "/api/v1/region": NO_ANSWER }),
);

/** A month long closed, so the Expenses pill is a percentage (month to date is #1080's). */
const PERIOD = { from_date: "2025-03-01", to_date: "2025-03-31" };

/** The text of every comparison pill that names this span. */
const pills = (container: HTMLElement, span: string) =>
  [...container.querySelectorAll(`[title="${span}"]`)].map((pill) => pill.textContent);

function point(month: string, income: number | null, expenses: number | null): CashflowPoint {
  return {
    base_currency: "EUR",
    month,
    income,
    expenses,
    net: income === null || expenses === null ? null : income - expenses,
  };
}

function draw() {
  return renderWithI18n(<KpiHero period={PERIOD} periodLabel="March 2025" slot="stats" />);
}

beforeEach(() => {
  served.summary = undefined;
  served.series = [];
});

describe("a withheld figure in the band's pills (#1581)", () => {
  it("compares a withheld income with nothing, month on month", () => {
    served.summary = {
      total_income_month: null,
      total_expenses_month: 2310,
      cashflow_month: null,
    };
    served.series = [
      point("2025-01", 2900, 2000),
      point("2025-02", 3000, 2100),
      point("2025-03", null, 2310),
    ];
    const { container } = draw();
    // Expenses still compares, so the matcher is not blind: 2,310 against February's 2,100.
    expect(pills(container, "vs. last period")).toEqual(["10%"]);
  });

  it("compares nothing a year back when the month's figures were withheld", () => {
    served.summary = {
      total_income_month: null,
      total_expenses_month: null,
      cashflow_month: null,
    };
    const { container } = draw();
    const yoy = screen.getByRole("button", { name: "YoY" });
    fireEvent.click(yoy);
    expect(yoy).toHaveAttribute("aria-pressed", "true");
    expect(pills(container, "vs. same period last year")).toEqual([]);
  });
});
