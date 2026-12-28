/**
 * The phone's Savings tile reads the figure the server publishes (#262).
 *
 * It computed its own: `useAccounts()` filtered on `manual_account_kind === "savings"` and folded
 * with `sumToEur`. A second, unaudited sum of a number the backend already sends —
 * `accounts_balance_savings`, taken from the same `account_balances` walk the net-worth trace's
 * `sum_accounts` step is built from, and until now read by nothing at all.
 *
 * TWO SUMS OF ONE FIGURE IS THE DEFECT, not whether they happen to agree. Measured before the
 * repair, they did not even do that: with the server publishing 1.234,50 and with it publishing
 * null, the tile printed €0 both times — a confident zero about someone's savings, including where
 * the server withheld the figure on purpose.
 *
 * BOTH BRANCHES ARE HERE. A test that only checks the number would pass on a tile hardcoded to
 * print it; the null case is what proves the tile still refuses.
 */
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import en from "@/lib/i18n/messages/en.json";
import { NOT_MEASURED, formatEur, toIsoDate } from "@/lib/utils";

const state = {
  /* Undefined, as a query that has not answered is: `null` is an answer, and not one either of
     these endpoints gives (#1788 reads it as the wrong shape). */
  summary: undefined as unknown,
  recurring: [] as unknown[],
  /* The forecast's answer: Next payments reads its `upcoming_recurring` (#1717). */
  forecast: undefined as unknown,
  goals: [] as unknown[],
  sts: undefined as unknown,
  earliest: null as string | null,
  /* The first whole month the server names for the cashflow filter (#1744). */
  firstWhole: null as string | null,
  /* The reads a test answers badly (#1788): failed, or in the wrong shape. */
  accounts: undefined as unknown,
  accountsError: false,
  stsError: false,
  investments: undefined as unknown,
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
    useDashboardSummary: () => ({ data: state.summary, isLoading: false, isError: false }),
    useRecurringExpenses: () => ({ data: state.recurring, isLoading: false, isError: false }),
    useForecast: () => ({ data: state.forecast, isLoading: false, isError: false }),
    useSavingsGoals: () => ({ data: state.goals, isLoading: false, isError: false }),
    /* The hero's figure and where the ledger starts, both per test: the pace floor (#1538) reads
       the one against the other. */
    useSafeToSpend: () => ({ data: state.sts, isLoading: false, isError: state.stsError }),
    useTransactionsDateRange: () => ({
      data: { earliest: state.earliest, latest: null },
      isLoading: false,
      isError: false,
    }),
    useFirstWholeMonth: () => ({
      data: { cashflow: state.firstWhole, spend: state.firstWhole },
      isLoading: false,
      isError: false,
    }),
    /* ONE ACCOUNT, AND IT IS NOT A SAVINGS ACCOUNT — added 30 August 2026 with the fresh-install
       gate. The hero now shows an empty state when no accounts are connected, exactly as the
       desktop card does, so a fixture with none never reaches the tile at all: the failure read
       "the Savings tile has no container", which is true and says nothing about the figure.
       This does NOT weaken what the test measures. The defect it pins is the phone folding its
       OWN sum over `useAccounts()` filtered on `manual_account_kind === "savings"`; this list has
       no savings account in it, so that sum is still 0 and the assertions below still separate
       "read the server's figure" from "folded an empty list". */
    useAccounts: () => ({
      // Null here is a read still under way, which holds no answer yet.
      data:
        state.accountsError || state.accounts === null
          ? undefined
          : (state.accounts ?? [
              { id: "acc1", is_active: true, manual_account_kind: null, currency: "EUR" },
            ]),
      isLoading: false,
      isError: state.accountsError,
    }),
    useInvestments: () => ({ data: state.investments, isLoading: false, isError: false }),
  };
});

import { MobileDashboard } from "./mobile-dashboard";

beforeEach(() => {
  state.summary = undefined;
  state.recurring = [];
  state.forecast = undefined;
  state.goals = [];
  state.sts = undefined;
  state.earliest = null;
  state.firstWhole = null;
  state.accounts = undefined;
  state.accountsError = false;
  state.stsError = false;
  state.investments = undefined;
});

/**
 * Open the wealth half of the hero.
 *
 * The hero opens on "spend" and the savings figure lives behind the other segment, so a test that
 * renders and looks straight away finds nothing — which reads like a missing tile rather than an
 * unopened one.
 */
function openWealth(): void {
  fireEvent.click(screen.getByText("Net worth"));
}

/**
 * The tile's own value, read through its label so the assertion is about THAT tile.
 *
 * `closest("div")` is not it: the label renders as a div of its own, so closest returns the label
 * and the value is stripped to an empty string — an assertion that fails while telling you nothing
 * about the figure.
 */
function savingsValue(): string {
  const label = screen.getByText("Savings");
  const tile = label.parentElement;
  if (!tile) throw new Error("the Savings tile has no container to read");
  const text = (tile.textContent ?? "").replace("Savings", "").replace(/\s+/g, " ").trim();
  if (!text) throw new Error("the Savings tile carries a label and no value");
  return text;
}

describe("the Savings tile on a phone", () => {
  it("prints the figure the server published", () => {
    // NOT a number the phone folded: `useAccounts` is stubbed empty here, so anything on screen
    // that is not the summary's own figure came from a second sum.
    state.summary = { accounts_balance_savings: 1234.5 };
    render(<MobileDashboard />);
    openWealth();
    /* COMPARED THROUGH THE FORMATTER, not against a string. The tile draws this figure with the
       "sum" kind, which rounds to whole euros, and the grouping follows the active locale — so a
       hand-written "1.234,50" asserts the locale and the rounding rather than the figure, and it
       failed on a correct repair for exactly that reason. What is under test is WHICH VALUE
       reaches the formatter. */
    expect(savingsValue()).toContain(formatEur(1234.5, "sum"));
    expect(savingsValue(), "the phone's own sum of an empty account list").not.toBe(
      formatEur(0, "sum"),
    );
  });

  it("shows the dash when the server withheld it, rather than a confident zero", () => {
    // Null reaches the screen as the em-dash `formatEur` already prints for an unmeasured figure.
    // A zero here would be a claim about someone's savings that nobody computed — which is exactly
    // what this tile printed before the repair.
    state.summary = { accounts_balance_savings: null };
    render(<MobileDashboard />);
    openWealth();
    expect(savingsValue()).toContain(NOT_MEASURED);
    expect(savingsValue()).not.toContain(formatEur(0, "sum"));
  });
});

describe("the next payments on a phone (#1349)", () => {
  /* A bill in a currency with no rate has no amount. The row printed "−€0.00" for it and the
     section's total added it as nothing — a payment due and a figure saying it costs nothing. The
     row now prints the dash, and so does the total over the rows. Since #1717 the rows are the
     forecast's `upcoming_recurring`, which withholds the amount as null; dated today, so the
     month's end keeps them. */
  const bill = (label: string, amount: number | null) => ({
    label,
    amount,
    expected_date: toIsoDate(new Date()),
    category_id: null,
  });

  it("prints the dash for a bill without an amount, and for the total", () => {
    state.forecast = { upcoming_recurring: [bill("Energy", 80), bill("Abroad", null)] };
    render(<MobileDashboard />);
    expect(screen.getByText("Next payments")).toBeInTheDocument();
    expect(screen.getByText(`−${formatEur(80, "row")}`)).toBeInTheDocument();
    expect(screen.queryByText(`−${formatEur(0, "row")}`)).toBeNull();
    // The section's sub-line starts with the total: unknown, because one row is.
    expect(screen.getByText(new RegExp(`^${NOT_MEASURED} · 2`))).toBeInTheDocument();
  });
});

/**
 * THE PHONE'S HALF OF THE PACE FLOOR (#1538).
 *
 * Measured on a fresh install whose first booking fell on 23 September, with today the 25th: the
 * hero said "On track" and the tile "Savings rate -109%", from € 75 in and € 157 out over three
 * days of a month. A month counts only when the ledger already held its 1st, and under that
 * minimum the phone says nothing: no pill in either direction, and the dash the tile already
 * prints for a rate nobody measured.
 */
describe("the hero pill and the savings rate wait for a whole month (#1538)", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 8, 25, 12));
    // The measured day one.
    state.sts = {
      as_of: "2026-09-25",
      buffer: 2418.1,
      upcoming_bills: 0,
      safe_to_spend: 2418.1,
      remaining_days: 6,
      per_day: 403.02,
      runway_months: null,
      bills: [],
    };
    state.summary = {
      total_income_month: 75,
      total_expenses_month: 156.9,
      cashflow_month: -81.9,
    };
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  /** The tile's value: the figure the tile draws right after its label. */
  const savingsRate = () => screen.getByText("Savings rate").nextElementSibling?.textContent;

  it("shows no pill and no rate when the ledger began inside the month", () => {
    state.earliest = "2026-09-23";
    state.firstWhole = "2026-10-01";
    render(<MobileDashboard />);
    expect(screen.queryByText("On track")).toBeNull();
    expect(screen.queryByText("Short")).toBeNull();
    expect(savingsRate()).toBe(NOT_MEASURED);
  });

  it("does not put the other sign in the pill's place", () => {
    // Below the floor a shortfall is no more measured than being on track.
    state.earliest = "2026-09-23";
    state.firstWhole = "2026-10-01";
    state.sts = { ...(state.sts as object), safe_to_spend: -50 };
    render(<MobileDashboard />);
    expect(screen.queryByText("Short")).toBeNull();
  });

  it("says both once the ledger holds the month's 1st", () => {
    // The non-vacuity proof: the same data and the same matchers, on a ledger that began on the
    // 1st itself, so "on or before" is pinned at its edge as well.
    state.earliest = "2026-09-01";
    state.firstWhole = "2026-09-01";
    render(<MobileDashboard />);
    expect(screen.getByText("On track")).toBeInTheDocument();
    expect(savingsRate()).toBe("-109%");
  });

  it("still names a shortfall above the floor", () => {
    state.earliest = "2026-09-01";
    state.firstWhole = "2026-09-01";
    state.sts = { ...(state.sts as object), safe_to_spend: -50 };
    render(<MobileDashboard />);
    expect(screen.getByText("Short")).toBeInTheDocument();
  });

  /* A FIGURE NOT THERE HAS NO SIGN (#2011). Everything that was not zero or above fell to the red
     "Short": a figure the server withheld, and one still loading. The headline beside it is the
     dash in both cases. */
  it.each([
    ["withheld", { safe_to_spend: null, per_day: null }],
    ["still loading", undefined],
  ])("shows no pill when the figure is %s", (_case, sts) => {
    state.earliest = "2026-09-01";
    state.firstWhole = "2026-09-01";
    state.sts = sts === undefined ? undefined : { ...(state.sts as object), ...sts };
    render(<MobileDashboard />);
    expect(screen.queryByText("Short")).toBeNull();
    expect(screen.queryByText("On track")).toBeNull();
  });
});

/**
 * A savings goal whose balance the server withheld (#1581). `?? 0` printed "€0 / €2,000" beside
 * the dash of its verdict: a goal read as not started that nobody could measure.
 */
describe("a withheld savings goal on a phone", () => {
  const goal = (balance: number | null) => ({
    account_id: "sav1",
    name: "Holiday",
    current_balance: balance,
    goal: 2000,
    progress: balance === null ? null : balance / 2000,
    target_date: null,
    months_remaining: null,
    required_monthly: null,
    recent_monthly_rate: null,
    projected_completion: null,
    on_track: null,
  });
  /** Whether some element on the screen reads exactly `text`. */
  const reads = (text: string) =>
    screen.queryAllByText((_content, element) => element?.textContent === text).length > 0;

  it("prints the dash over its goal, not € 0", () => {
    state.goals = [goal(null)];
    render(<MobileDashboard />);
    expect(reads(`${NOT_MEASURED} / ${formatEur(2000, "row")}`)).toBe(true);
    expect(reads(`${formatEur(0, "row")} / ${formatEur(2000, "row")}`)).toBe(false);
  });

  it("still prints a measured balance over its goal", () => {
    state.goals = [goal(500)];
    render(<MobileDashboard />);
    expect(reads(`${formatEur(500, "row")} / ${formatEur(2000, "row")}`)).toBe(true);
  });
});

/**
 * A net-worth change the server withheld has no direction (#1581, #1458): it printed "+—" in the
 * income ink, because `null < 0` is false.
 */
describe("a withheld net-worth change on a phone", () => {
  const change = () => screen.getByText(/vs\. last month/);

  it("carries no sign and takes the muted ink", () => {
    state.summary = { net_worth: 12000, net_worth_delta_month: null };
    render(<MobileDashboard />);
    openWealth();
    expect(change().textContent).toBe(`${NOT_MEASURED} vs. last month`);
    expect(change()).toHaveClass("text-text-muted");
    expect(change()).not.toHaveClass("text-income");
  });

  it("still signs a measured fall and sets it in the expense ink", () => {
    state.summary = { net_worth: 12000, net_worth_delta_month: -300 };
    render(<MobileDashboard />);
    openWealth();
    expect(change().textContent).toBe(`−${formatEur(300, "row")} vs. last month`);
    expect(change()).toHaveClass("text-expense");
  });
});

/**
 * A FAILED READ IS NOT A FIRST RUN (#1788). With the accounts read failing, the list was
 * undefined, "no accounts" came out true, and the hero told the reader their first transactions
 * had yet to arrive — measured by `e2e/bad-api-answers.spec.ts` at 390 px, where the screen held
 * no sentence saying anything had failed.
 */
describe("the hero when its reads fail (#1788)", () => {
  it("says it could not be updated, on both halves, instead of the first-run sentences", () => {
    state.accountsError = true;
    render(<MobileDashboard />);
    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    expect(screen.queryByText(en.safeToSpend.emptyLine)).toBeNull();

    openWealth();
    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    expect(screen.queryByText(en.kpi.emptyLine)).toBeNull();
  });

  it("says so when safe-to-spend fails with the accounts in hand", () => {
    state.stsError = true;
    render(<MobileDashboard />);
    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    expect(screen.queryByText("On track")).toBeNull();
  });

  it("still says nothing is connected when the accounts answer is an empty list", () => {
    // The non-vacuity half: the first-run sentence stays for the case it was written for.
    state.accounts = [];
    render(<MobileDashboard />);
    expect(screen.getByText(en.safeToSpend.emptyLine)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says so too when every account listed is closed or left out (#2172)", () => {
    state.accounts = [
      { id: "closed", is_active: true, currency: "EUR", closed_on: "2026-08-31", counts_in: true },
      { id: "out", is_active: true, currency: "EUR", closed_on: null, counts_in: false },
    ];
    render(<MobileDashboard />);
    expect(screen.getByText(en.safeToSpend.emptyLine)).toBeInTheDocument();
    openWealth();
    expect(screen.getByText(en.kpi.emptyLine)).toBeInTheDocument();
  });
});

describe("the dashboard's own lists in the wrong shape (#1788)", () => {
  it("reads each as empty, and says the accounts could not be read", () => {
    // An object where a list belongs, the spec's own swap: `.map` and `.filter` on it took the
    // whole shell down to the app-wide error screen.
    state.accounts = { items: [{ id: "acc1", is_active: true, currency: "EUR" }] };
    state.recurring = { items: [] } as never;
    state.goals = { items: [] } as never;
    state.investments = { items: [] };
    render(<MobileDashboard />);
    // The hero first, then the two cards below that read the same lists.
    expect(screen.getAllByRole("alert")[0]).toHaveTextContent(en.common.loadError);
    expect(screen.queryByText(en.safeToSpend.emptyLine)).toBeNull();
  });
});

/** What the desktop's card already said and the phone's did not, found reading the two side by side. */
describe("Safe to spend says what the desktop's card says", () => {
  const figures = (over: object = {}) => ({
    as_of: "2026-09-25",
    buffer: 100,
    upcoming_bills: 0,
    safe_to_spend: 100,
    remaining_days: 6,
    per_day: 16.67,
    runway_months: null,
    bills: [],
    ...over,
  });

  it("keeps the figure a failed refresh left, and says it could not be refreshed", () => {
    state.sts = figures();
    state.stsError = true;
    render(<MobileDashboard />);
    expect(screen.getAllByText(formatEur(100, "exact")).length).toBeGreaterThan(0);
    expect(screen.getByText(/could not be refreshed/i)).toBeInTheDocument();
  });

  it("shows the error when there is no figure to keep", () => {
    state.stsError = true;
    render(<MobileDashboard />);
    expect(screen.queryByText(/days left/)).toBeNull();
    expect(screen.getByText(en.common.loadError)).toBeInTheDocument();
  });

  it.each([
    [1, "for 1 more day"],
    [6, "6 days left"],
  ])("words %i remaining day(s)", (remaining_days, words) => {
    state.sts = figures({ remaining_days });
    render(<MobileDashboard />);
    expect(screen.getByText(new RegExp(words))).toBeInTheDocument();
  });

  it.each([
    ["before the answer is there", undefined],
    ["when the answer holds none", figures({ remaining_days: null })],
  ])("names no number of days %s", (_case, sts) => {
    state.sts = sts;
    render(<MobileDashboard />);
    expect(screen.queryByText(/days left/)).toBeNull();
  });

  it("does not greet a reader as new while the accounts are still being read", () => {
    state.accounts = null;
    render(<MobileDashboard />);
    expect(screen.queryByText(en.safeToSpend.emptyLine)).toBeNull();
  });
});
