/**
 * The Budgets card and the subscriptions' cancel-by badge count from the installation's day, not
 * the browser's (#2108, item 1).
 *
 * The browser's clock is pinned on 31 October 2026 at 23:30 and the installation's day is
 * 1 November: a reader in a zone west of the installation, around midnight at the turn of a month.
 */
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";
import type { RecurringExpense } from "@/lib/types";

vi.mock("@/lib/dates", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  installationToday: () => new Date(2026, 10, 1),
  todayIso: () => "2026-11-01",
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
  useSearchParams: () => new URLSearchParams(""),
  useRouter: () => ({ replace: vi.fn() }),
}));

const state = { recurring: [] as RecurringExpense[] };

vi.mock("@/hooks/queries/dashboard", () => ({
  useRecurringExpenses: () => ({ data: state.recurring, isLoading: false }),
  useSetRecurringOverride: () => ({ mutate: () => undefined }),
  useDeleteRecurringOverride: () => ({ mutate: () => undefined }),
  usePinRecurring: () => ({ mutate: () => undefined }),
  useForecast: () => ({ data: undefined }),
}));

vi.mock("@/hooks/use-api", () => ({
  useBudgetEnvelopes: vi.fn(() => ({
    data: undefined,
    isLoading: true,
    isFetching: true,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: 0,
  })),
  useCategories: vi.fn(() => ({ data: [], isLoading: false })),
  usePlanSuggestions: vi.fn(() => ({ data: undefined })),
  useUpdateCategory: vi.fn(() => ({ mutate: vi.fn() })),
  useCategoryName: vi.fn(() => (_id: string, fallback: string) => fallback),
  useUpsertSubscriptionProfile: () => ({ mutateAsync: async () => ({}), isPending: false }),
  useDeleteSubscriptionProfile: () => ({ mutateAsync: async () => undefined, isPending: false }),
}));

import * as useApi from "@/hooks/use-api";
import { CardDrawerProvider } from "@/components/ui/card-drawer";
import { BudgetOverview } from "./budget-overview";
import { SubscriptionsCard } from "./subscriptions-card";

const streaming: RecurringExpense = {
  base_currency: "EUR",
  key_kind: "iban",
  key_value: "NL11FLIX0000002108",
  label: "Streaming BV",
  counterparty_iban: "NL11FLIX0000002108",
  category_id: "cat_entertainment",
  category_name: "Entertainment",
  cadence: "monthly",
  average_amount: 15,
  last_amount: 15,
  monthly_equivalent: 15,
  annual_cost: 180,
  occurrences: 4,
  first_date: "2026-07-10",
  last_date: "2026-10-10",
  next_expected_date: "2026-11-10",
  is_active: true,
  amount_trend: null,
  monthly_equivalent_year_ago: null,
  confidence: 0.9,
  website_url: null,
  tab_override: null,
  is_subscription: true,
  is_fixed_cost: false,
  contract_end_date: null,
  notice_period_days: null,
  subscription_billing_cycle: null,
  subscription_status: "active",
  notice_warning_days: null,
};

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 31, 23, 30));
  localStorage.clear();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the dashboard at the turn of the installation's month", () => {
  it("asks the board for the installation's month on the Budgets card", () => {
    render(
      <CardDrawerProvider>
        <BudgetOverview />
      </CardDrawerProvider>,
    );

    const asked = vi.mocked(useApi.useBudgetEnvelopes).mock.calls.map((c) => c[0]);
    expect(asked.length).toBeGreaterThan(0);
    expect(new Set(asked)).toEqual(new Set(["2026-11"]));
  });

  it("counts the cancel-by days from the installation's day", () => {
    /* Contract end 21 November, ten days' notice: cancel by 11 November, ten days from the
       installation's 1 November and eleven from the browser's 31 October. */
    state.recurring = [{ ...streaming, contract_end_date: "2026-11-21", notice_period_days: 10 }];
    render(<SubscriptionsCard />);

    expect(screen.queryByText("11d")).toBeNull();
    expect(screen.getByText("10d")).toBeInTheDocument();
  });
});
