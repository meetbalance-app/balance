import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

/* SETTABLE, since #773: the period is seeded from the address and written back to it, so a case
   needs to arrive on a URL and read what the screen writes. Empty by default, as before. */
const nav = vi.hoisted(() => {
  const replace = vi.fn();
  // ONE router object, as Next hands out: a fresh object per render would be a changed dependency
  // on every render, and an effect keyed on it would fire on renders the reader never caused.
  return { params: new URLSearchParams(""), replace, router: { replace } };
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
vi.mock("./budget-overview", () => ({ BudgetOverview: () => null }));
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
vi.mock("./transaction-table", () => ({ TransactionTable: () => null }));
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

import { useSalaryPeriods, useSystemConfig, useTransactionsDateRange } from "@/hooks/use-api";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/dashboard/summary": NO_ANSWER }));

/** Open the period-picker flyout. The trigger chip shows the active label. */
function openPicker() {
  // The only button with aria-haspopup is the period chip trigger.
  const trigger = document.querySelector<HTMLElement>('[aria-haspopup="true"]')!;
  fireEvent.click(trigger);
}

describe("DashboardPage period selector", () => {
  beforeAll(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date("2026-05-15T12:00:00"));
  });

  afterAll(() => {
    vi.useRealTimers();
  });

  beforeEach(() => {
    vi.clearAllMocks();
    nav.params = new URLSearchParams("");
  });

  it("defaults to the current month", () => {
    render(<DashboardPage />);
    // The chip shows the active period label.
    expect(screen.getByRole("button", { name: /May 2026/ })).toBeInTheDocument();
    // Open the flyout to check the month stepper is visible.
    openPicker();
    expect(screen.getByLabelText("Select month")).toBeInTheDocument();
    expect(screen.queryByLabelText("Range start date")).not.toBeInTheDocument();
  });

  it("steps to the previous month with the prev arrow", () => {
    render(<DashboardPage />);
    openPicker();
    /* The STEPPER, and it no longer shares its name with the chip below it — until 6 September
       2026 both announced "Previous month", which is how a probe aiming at the chip clicked the
       arrow instead and concluded the flyout would not close. */
    fireEvent.click(screen.getByLabelText("One month back"));
    expect(screen.getByRole("button", { name: /April 2026/ })).toBeInTheDocument();
  });

  it("disables the next arrow on the current month", () => {
    render(<DashboardPage />);
    openPicker();
    expect(screen.getByLabelText("One month forward")).toBeDisabled();
  });

  it("applies the previous-month preset", () => {
    render(<DashboardPage />);
    openPicker();
    // Chip has text "Previous month"; clicking it closes the flyout and applies the month.
    fireEvent.click(screen.getByText("Previous month"));
    expect(screen.getByRole("button", { name: /April 2026/ })).toBeInTheDocument();
  });

  it("switches to range mode and shows date inputs", () => {
    render(<DashboardPage />);
    openPicker();
    fireEvent.click(screen.getByRole("button", { name: "Range" }));
    expect(screen.getByLabelText("Range start date")).toBeInTheDocument();
    expect(screen.getByLabelText("Range end date")).toBeInTheDocument();
    expect(screen.queryByLabelText("Select month")).not.toBeInTheDocument();
  });

  it("switches to range mode when applying a last-months preset", () => {
    render(<DashboardPage />);
    openPicker();
    fireEvent.click(screen.getByRole("button", { name: "3M" }));
    // After applying, flyout closes; range mode active (chip no longer shows "May 2026" exactly).
    // Re-open to verify date inputs are present.
    openPicker();
    expect(screen.getByLabelText("Range start date")).toBeInTheDocument();
  });

  it("hides the salary-month toggle when the cycle is disabled", () => {
    render(<DashboardPage />);
    openPicker();
    expect(screen.queryByRole("button", { name: "Salary month" })).not.toBeInTheDocument();
  });

  it("shows a salary-month selector when the cycle is enabled", () => {
    vi.mocked(useSystemConfig).mockReturnValue({
      data: { salary_cycle_enabled: true },
    } as ReturnType<typeof useSystemConfig>);
    vi.mocked(useSalaryPeriods).mockReturnValue({
      data: [
        { key: "2026-05", anchor: "2026-05-24", from_date: "2026-05-24", to_date: "2026-05-15" },
        { key: "2026-04", anchor: "2026-04-25", from_date: "2026-04-25", to_date: "2026-05-23" },
      ],
    } as ReturnType<typeof useSalaryPeriods>);

    render(<DashboardPage />);
    openPicker();
    fireEvent.click(screen.getByRole("button", { name: "Salary month" }));
    expect(screen.getByLabelText("Select salary month")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Salary month May 2026/ })).toBeInTheDocument();
  });
});

/**
 * WHETHER THERE ARE ANY TRANSACTIONS is read off the ledger's date range (#1526). It used to be a
 * request of its own, a page of one transaction, for a yes or a no the page already had.
 */
describe("DashboardPage first-use card (#1526)", () => {
  afterEach(() => {
    vi.mocked(useTransactionsDateRange).mockReturnValue({
      data: { earliest: "2024-01-15", latest: "2026-05-15" },
    } as never);
  });

  it("hands the card no transactions while the ledger's range is empty", () => {
    vi.mocked(useTransactionsDateRange).mockReturnValue({
      data: { earliest: null, latest: null },
    } as never);
    welcome.props = null;
    render(<DashboardPage />);
    expect(welcome.props).toMatchObject({ hasTransactions: false });
  });

  it("hands the card its transactions once the ledger has a first one", () => {
    welcome.props = null;
    render(<DashboardPage />);
    expect(welcome.props).toMatchObject({ hasTransactions: true });
  });
});

describe("DashboardPage notification permission", () => {
  beforeAll(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date("2026-05-15T12:00:00"));
  });

  afterAll(() => {
    vi.useRealTimers();
  });

  /**
   * A GATE ON AN ABSENCE, because the defect was a call nobody asked for.
   *
   * The page used to fire `Notification.requestPermission()` from a 900 ms timer on first mount —
   * the second thing that happened to a new reader, with nothing on screen saying what would be
   * notified. Worse, it wrote its "already asked" flag to localStorage immediately BEFORE the
   * request, so dismissing the browser chip (which leaves `Notification.permission` at "default")
   * silenced the path forever: we recorded having ASKED and read it back as having been ANSWERED.
   *
   * Deliberately not asserting "the flag is written after the answer" — the ask itself is gone,
   * and a test that pinned the ordering would keep the unprompted request alive. When the app
   * offers this by itself is a design question; the deliberate route stays Settings →
   * Notifications, where `useWebPush().subscribe()` asks in response to a press.
   */
  it("never asks for notification permission on its own", () => {
    const requestPermission = vi.fn(() => Promise.resolve("granted" as NotificationPermission));
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    vi.stubGlobal("Notification", { permission: "default", requestPermission });
    Object.defineProperty(navigator, "serviceWorker", { value: {}, configurable: true });
    vi.stubGlobal("PushManager", function PushManager() {});

    render(<DashboardPage />);
    vi.advanceTimersByTime(5000);

    expect(requestPermission).not.toHaveBeenCalled();
    expect(setItem).not.toHaveBeenCalledWith(
      "balance.push-permission-onboarding.v1",
      expect.anything(),
    );

    setItem.mockRestore();
    vi.unstubAllGlobals();
  });
});

describe("two controls, two names", () => {
  /**
   * THE STEPPER AND THE CHIP BOTH SAID "PREVIOUS MONTH" (6 September 2026), and they do different
   * things: the arrow steps the month you are looking at and leaves the flyout open, the chip jumps
   * to last month and closes it. Anything reading the accessibility tree — a screen reader, a
   * keyboard, a test — had two identical names and no way to choose.
   *
   * It was found by a probe that meant to click the chip, hit the arrow, and reported the flyout as
   * stuck open. The flyout was fine. The names were not.
   */
  it("gives the arrow and the chip different names", () => {
    render(<DashboardPage />);
    openPicker();

    const stepper = screen.getByLabelText("One month back");
    const chip = screen.getByText("Previous month");

    expect(stepper).not.toBe(chip);
    // And the old collision cannot come back unnoticed: one name, one control.
    expect(screen.queryAllByLabelText("Previous month")).toHaveLength(0);
  });
});

/**
 * #773, point 2 — the period travels in the address, the way /reports' does, and this screen has
 * three standings where the reports have one: `?month=` for a month, `?from=&to=` for a range,
 * `?salary=` for a salary month. Silent until the first change; the drilldown keys survive.
 */
describe("DashboardPage period in the URL (#773)", () => {
  beforeAll(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date("2026-05-15T12:00:00"));
  });

  afterAll(() => {
    vi.useRealTimers();
  });

  beforeEach(() => {
    vi.clearAllMocks();
    nav.params = new URLSearchParams("");
  });

  it("writes nothing on a bare address, even once the salary periods have loaded", () => {
    vi.mocked(useSystemConfig).mockReturnValue({ data: { salary_cycle_enabled: true } } as never);
    vi.mocked(useSalaryPeriods).mockReturnValue({
      data: [{ key: "2026-05", label: "May", from_date: "2026-04-25", to_date: "2026-05-24" }],
    } as never);
    render(<DashboardPage />);
    expect(screen.getByRole("button", { name: /May 2026/ })).toBeInTheDocument();
    expect(nav.replace).not.toHaveBeenCalled();
  });

  it("opens on the month the address names, as a month and not as a range", () => {
    nav.params = new URLSearchParams("month=2026-02");
    render(<DashboardPage />);
    expect(screen.getByRole("button", { name: /February 2026/ })).toBeInTheDocument();
    openPicker();
    expect(screen.getByLabelText("Select month")).toBeInTheDocument();
    expect(screen.queryByLabelText("Range start date")).not.toBeInTheDocument();
    expect(nav.replace).not.toHaveBeenCalled();
  });

  it("opens on the range the address names", () => {
    nav.params = new URLSearchParams("from=2026-01-01&to=2026-03-31");
    render(<DashboardPage />);
    // The chip reads the range as two dates, the way `formatRangeDates` writes them.
    expect(screen.getByRole("button", { name: "1 Jan 2026 – 31 Mar 2026" })).toBeInTheDocument();
    openPicker();
    expect(screen.getByLabelText("Range start date")).toBeInTheDocument();
    expect(nav.replace).not.toHaveBeenCalled();
  });

  it("ignores an address it cannot read and opens on today's month", () => {
    nav.params = new URLSearchParams("month=yesterday&from=1&to=2");
    render(<DashboardPage />);
    expect(screen.getByRole("button", { name: /May 2026/ })).toBeInTheDocument();
    expect(nav.replace).not.toHaveBeenCalled();
  });

  it("writes the month after the first change, and keeps the drilldown keys beside it", () => {
    nav.params = new URLSearchParams("txn_cat=cat_groceries");
    render(<DashboardPage />);
    openPicker();
    fireEvent.click(screen.getByText("Previous month"));
    expect(nav.replace).toHaveBeenCalled();
    const url = String(nav.replace.mock.calls.at(-1)?.[0]);
    const written = new URLSearchParams(url.split("?")[1] ?? "");
    expect(written.get("month")).toBe("2026-04");
    expect(written.get("txn_cat")).toBe("cat_groceries");
    expect(written.get("from")).toBeNull();
  });

  it("writes a range as two dates and drops the month key", () => {
    nav.params = new URLSearchParams("month=2026-04");
    render(<DashboardPage />);
    openPicker();
    fireEvent.click(screen.getByText("3M"));
    const url = String(nav.replace.mock.calls.at(-1)?.[0]);
    const written = new URLSearchParams(url.split("?")[1] ?? "");
    expect(written.get("month")).toBeNull();
    expect(written.get("from")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(written.get("to")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });
});

/**
 * THE WELCOME CARD SITS ABOVE THE FIRST BOARD, NEVER INSTEAD OF IT (#1276). The page unmounted the
 * card the moment accounts and transactions existed, which is exactly where her step 4, the month,
 * is drawn as one line above the board. It stays mounted now and is handed the facts it decides
 * from, and the board beside it shows net worth and safe to spend whatever the card draws.
 */
describe("the welcome card and the first board (#1276)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    nav.params = new URLSearchParams("");
    welcome.props = null;
    vi.mocked(useSystemConfig).mockReturnValue({ data: { salary_cycle_enabled: false } } as never);
    vi.mocked(useSalaryPeriods).mockReturnValue({ data: [] } as never);
  });

  it("keeps the card after the first import, above net worth and safe to spend", () => {
    // The default mocks are the first import's aftermath: an active account, five transactions.
    render(<DashboardPage />);
    expect(welcome.props).toMatchObject({
      hasAccounts: true,
      hasTransactions: true,
      bankReady: false,
      monthSet: false,
    });
    expect(screen.getByTestId("kpi-hero-networth")).toBeInTheDocument();
    expect(screen.getByTestId("safe-to-spend")).toBeInTheDocument();
  });

  it("hands over Enable Banking as set up only with the app id AND the certificate", () => {
    const config = (cert: boolean) =>
      ({
        data: {
          salary_cycle_enabled: true,
          enable_banking_app_id_set: true,
          enable_banking_cert_uploaded: cert,
        },
      }) as never;
    vi.mocked(useSystemConfig).mockReturnValue(config(false));
    const view = render(<DashboardPage />);
    expect(welcome.props).toMatchObject({ bankReady: false, monthSet: true });
    view.unmount();

    vi.mocked(useSystemConfig).mockReturnValue(config(true));
    render(<DashboardPage />);
    expect(welcome.props).toMatchObject({ bankReady: true, monthSet: true });
  });
});
