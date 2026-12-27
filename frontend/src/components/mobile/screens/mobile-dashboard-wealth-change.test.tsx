/**
 * The phone's change in net worth keeps the desktop's two gates (#1687).
 *
 * #1538 read it off the code and #1687 measured it: the phone hero's Net worth tab printed its
 * change line under every answer, "+€ 0 vs. last month" included, where the desktop card (`kpi-hero
 * .tsx`) draws no line for a change of nought (`delta !== 0`) and says "after something was added"
 * rather than "vs. last month" when part of the total was only recorded inside the period
 * (`entry_in_period`): the amount is real, the comparison with last month is not growth. The phone
 * now asks the same two questions of the same fields. Each case has its twin, so a hero that simply
 * dropped the line cannot pass.
 */
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import en from "@/lib/i18n/messages/en.json";
import { formatEur } from "@/lib/utils";

const state = {
  summary: undefined as unknown,
  firstWhole: null as string | null,
};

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

vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ status: "authenticated" }) }));

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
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
    useDashboardSummary: () => ({ data: state.summary, isLoading: false, isError: false }),
    useFirstWholeMonth: () => ({
      data: { cashflow: state.firstWhole, spend: state.firstWhole },
      isLoading: false,
      isError: false,
    }),
    useAccounts: () => ({
      data: [{ id: "acc1", is_active: true, manual_account_kind: null, currency: "EUR" }],
      isLoading: false,
      isError: false,
    }),
    useInvestments: () => ({
      data: [
        {
          id: "inv1",
          name: "Fund",
          kind: "etf",
          is_active: true,
          current_value: 3000,
          currency: "EUR",
        },
      ],
      isLoading: false,
      isError: false,
    }),
  };
});

import { MobileDashboard } from "./mobile-dashboard";

/** A running-month summary whose change against the end of September is `delta`. */
function summary(delta: number, entry = false) {
  return {
    net_worth: 2418.1,
    net_worth_delta_month: delta,
    net_worth_delta_pct: entry ? null : 0.5,
    net_worth_delta_since: "2026-09-30",
    entry_in_period: entry,
    accounts_balance_savings: 0,
    total_income_month: 75,
    total_expenses_month: 91.29,
    cashflow_month: -16.29,
  };
}

/** The hero card, opened on its Net worth half. */
function wealthHero(): HTMLElement {
  fireEvent.click(screen.getAllByText(en.mobile.heroWealth)[0]!);
  const hero = screen.getAllByText(en.mobile.heroWealth)[0]!.closest<HTMLElement>(".p-\\[18px\\]");
  if (!hero) throw new Error("the hero card has no frame");
  return hero;
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 2, 12));
  state.firstWhole = "2026-10-01";
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the phone's change in net worth (#1687)", () => {
  it("draws no line for a change of nought", () => {
    state.summary = summary(0);
    render(<MobileDashboard />);
    const hero = wealthHero();
    expect(hero.textContent).not.toContain(en.kpi.vsLastMonth);
    expect(hero.textContent).not.toContain(`+${formatEur(0, "row")}`);
  });

  it("draws the line for a change that is there", () => {
    state.summary = summary(-16.29);
    render(<MobileDashboard />);
    const hero = wealthHero();
    expect(hero.textContent).toContain(`−${formatEur(16.29, "row")} ${en.kpi.vsLastMonth}`);
  });

  it("says something was added, not 'vs. last month', when part of the total entered this month", () => {
    state.summary = summary(2418.1, true);
    render(<MobileDashboard />);
    const hero = wealthHero();
    expect(hero.textContent).toContain(`+${formatEur(2418.1, "row")} ${en.kpi.afterEntry}`);
    expect(hero.textContent).not.toContain(en.kpi.vsLastMonth);
  });
});
