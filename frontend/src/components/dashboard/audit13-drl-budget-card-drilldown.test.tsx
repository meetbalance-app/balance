/* Audit 13, area h6 (DRL): the dashboard's Budgets card and the list its row opens.

The card reads TODAY'S board month, always (budget-overview.tsx:555-557, "the period does not reach
this card"); a click on an envelope row writes `txn_cat` (dashboard-page.tsx:804-806), and the table
under the board lists that category in the DASHBOARD'S period (dashboard-page.tsx:1157-1163). On a
dashboard set to April, May's "Groceries € 40 of € 300" opens April's groceries. */
import { act } from "@testing-library/react";
import { renderWithI18n as render } from "@/test/render";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

const table = vi.hoisted(() => ({ props: null as Record<string, unknown> | null }));

/* SETTABLE, since #773: the period is seeded from the address and written back to it, so a case
   needs to arrive on a URL and read what the screen writes. Empty by default, as before. */
const nav = vi.hoisted(() => {
  const replace = vi.fn();
  const push = vi.fn();
  // ONE router object, as Next hands out: a fresh object per render would be a changed dependency
  // on every render, and an effect keyed on it would fire on renders the reader never caused.
  return { params: new URLSearchParams(""), replace, push, router: { replace, push } };
});

/* What the page hands the welcome card (#1276): the facts it decides from. */
const welcome = vi.hoisted(() => ({ props: null as Record<string, unknown> | null }));

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => nav.router,
  useSearchParams: () => nav.params,
}));

// The questions pill in the month row has its own test (questions-pill.test.tsx).
vi.mock("./questions-pill", () => ({ QuestionsPill: () => null }));
vi.mock("@/hooks/use-api", () => ({
  // A ledger that has transactions: the first-use card reads that off this range (#1526).
  useTransactionsDateRange: vi.fn(() => ({
    data: { earliest: "2024-01-15", latest: "2026-05-15" },
  })),
  useSystemConfig: vi.fn(() => ({ data: { salary_cycle_enabled: false } })),
  useSalaryPeriods: vi.fn(() => ({ data: [] })),
  useAccounts: vi.fn(() => ({ data: [{ id: "acc1", is_active: true }] })),
  useFxRates: vi.fn(() => ({ data: undefined })),
  useCategories: vi.fn(() => ({ data: [] })),
  useUploadReceipt: vi.fn(() => ({ mutateAsync: vi.fn(), isPending: false })),
  useInvestments: vi.fn(() => ({ data: [], isLoading: false })),
  useInvestmentSummary: vi.fn(() => ({ data: undefined, isLoading: false })),
  useDashboardInsights: vi.fn(() => ({ data: [] })),
  useMultiCategoryTrend: vi.fn(() => ({ data: [] })),
  // The page reads only `fx_estimate_currencies` off this — the global FX-estimate notice.
  useDashboardSummary: vi.fn(() => ({ data: null })),
  useDashboardSummaryYoy: vi.fn(() => ({ data: null })),
  useForecast: vi.fn(() => ({ data: null })),
}));

// Mock all heavy dashboard children: this only tests the period selector.
// The two figures the first board must show (#1276) draw a marker; the rest stay empty.
vi.mock("./kpi-hero", () => ({
  KpiHero: ({ slot }: { slot: string }) => <div data-testid={`kpi-hero-${slot}`} />,
}));
vi.mock("./assistant-orb", () => ({ AssistantOrb: () => null }));
vi.mock("./safe-to-spend-card", () => ({
  SafeToSpendCard: () => <div data-testid="safe-to-spend" />,
}));
const budgets = vi.hoisted(() => ({
  open: null as ((categoryId: string, monthKey: string) => void) | null,
}));
vi.mock("./budget-overview", () => ({
  BudgetOverview: ({
    onDrilldownCategory,
  }: {
    onDrilldownCategory?: (id: string, monthKey: string) => void;
  }) => {
    budgets.open = onDrilldownCategory ?? null;
    return null;
  },
}));
vi.mock("./cashflow-waterfall", () => ({ CashflowWaterfall: () => null }));
vi.mock("./spend-pulse", () => ({ SpendPulse: () => null }));
vi.mock("./income-sources", () => ({ IncomeSources: () => null }));
vi.mock("./forecast-card", () => ({ ForecastCard: () => null }));
vi.mock("./currency-exposure-card", () => ({ CurrencyExposureCard: () => null }));
vi.mock("./net-worth-trend", () => ({ NetWorthTrend: () => null }));
vi.mock("./income-expense-trend", () => ({ IncomeExpenseTrend: () => null }));
vi.mock("./subscriptions-card", () => ({ SubscriptionsCard: () => null }));
vi.mock("./savings-goals-card", () => ({ SavingsGoalsCard: () => null }));
vi.mock("./category-trend-card", () => ({ CategoryTrendCard: () => null }));
vi.mock("./insights-pills", () => ({ InsightsPills: () => null, BoxNotices: () => null }));
vi.mock("./transaction-table", () => ({
  TransactionTable: (props: Record<string, unknown>) => {
    table.props = props;
    return null;
  },
}));
vi.mock("./onboarding-card", () => ({
  OnboardingCard: (props: Record<string, unknown>) => {
    welcome.props = props;
    return null;
  },
}));
vi.mock("./accounts-panel", () => ({ AccountsPanel: () => null }));
vi.mock("@/hooks/queries/system", () => ({
  useSystemVersion: vi.fn(() => ({ data: undefined })),
}));

import { DashboardPage } from "./dashboard-page";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

beforeEach(() => answerFetches({ "/api/v1/dashboard/summary": NO_ANSWER }));

describe("the Budgets card's row and the list it opens", () => {
  beforeAll(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date("2026-05-15T12:00:00"));
  });
  afterAll(() => {
    vi.useRealTimers();
  });

  it("lists the card's month (today's), not the dashboard period, under a budget row's drill-down", () => {
    // The reader stepped the dashboard back to April, then clicked Groceries on the Budgets card,
    // which shows May (today's board): the drill-down keeps `month` and adds `txn_cat`.
    // Since #2825 (DRL-4) the card's click also writes the month it counted, `txn_month`.
    nav.params = new URLSearchParams("month=2026-04&txn_cat=cat_groceries&txn_month=2026-05");
    render(<DashboardPage />);
    expect(table.props?.drilldownCategoryId).toBe("cat_groceries");
    const period = table.props?.period as { from_date?: string; to_date?: string } | undefined;
    expect(
      period?.from_date,
      `the Budgets card counts May 2026 (today's board month); the list its Groceries row opens ` +
        `asks ${period?.from_date}..${period?.to_date}, so April's groceries stand under May's Spent`,
    ).toBe("2026-05-01");
  });

  it("writes the month the card hands over with the category when a budget row is clicked", () => {
    nav.params = new URLSearchParams("month=2026-04");
    nav.push.mockClear();
    render(<DashboardPage />);
    act(() => budgets.open?.("cat_groceries", "2026-05"));
    expect(nav.push).toHaveBeenCalledTimes(1);
    const written = new URLSearchParams(String(nav.push.mock.calls[0]?.[0]).replace(/^\?/, ""));
    expect(written.get("txn_cat")).toBe("cat_groceries");
    expect(written.get("txn_month")).toBe("2026-05");
    expect(written.get("month")).toBe("2026-04");
  });

  it("keeps the dashboard's period for a drill-down that names no month", () => {
    nav.params = new URLSearchParams("month=2026-04&txn_cat=cat_groceries");
    render(<DashboardPage />);
    const period = table.props?.period as { from_date?: string } | undefined;
    expect(period?.from_date).toBe("2026-04-01");
  });
});
