/**
 * THE PHONE DASHBOARD'S CARDS AGAINST A SERVER THAT ANSWERS BADLY (#1788).
 *
 * `e2e/bad-api-answers.spec.ts` measured three faults on this shell at 390 px, and each is pinned
 * here per card, because the spec only sees whichever one lands first on the whole page:
 *
 *   - a failed read drew the card's first-run sentence ("Appears once ...") where the reader
 *     should have been told the card could not be updated;
 *   - a list answered as an object reached `.filter` and took the whole shell down to the
 *     app-wide error screen;
 *   - the forecast card printed "Day null of null" over a month whose day counts were withheld.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactElement } from "react";

import en from "@/lib/i18n/messages/en.json";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { formatEur } from "@/lib/utils";

const answers: Record<string, unknown> = {};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  const nothingYet = { data: undefined, isLoading: false, isFetching: false, isError: false };
  return {
    ...Object.fromEntries(
      Object.keys(actual).map((name) => [name, () => answers[name] ?? nothingYet]),
    ),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});

import {
  CategoryTrendCardMobile,
  CurrencyExposureCardMobile,
  ForecastCardMobile,
  IncomeExpenseTrendCard,
  IncomeSourcesCard,
  InvestmentsCardMobile,
  MoneyFlowCard,
  NetWorthTrendCard,
  SpendPulseCard,
  SubscriptionsCard,
} from "./mobile-dashboard-cards";

const PERIOD = { from_date: "2026-09-01", to_date: "2026-09-29", label: "September 2026" };
const FAILED = { data: undefined, isLoading: false, isFetching: false, isError: true };
const answered = (data: unknown) => ({ data, isLoading: false, isFetching: false, isError: false });

interface CardCase {
  name: string;
  card: () => ReactElement;
  /** The hooks the card reads, and whether each answers a list or an object. */
  reads: Record<string, "list" | "object">;
  /** The card's first-run sentence; null for the two cards that leave the page instead. */
  empty: string | null;
}

const CARDS: CardCase[] = [
  {
    name: "money flow",
    card: () => <MoneyFlowCard period={PERIOD} />,
    reads: { useDashboardSummary: "object", useCategoryBreakdownFull: "object" },
    empty: en.mobile.emptyMoneyFlow,
  },
  {
    name: "spend pulse",
    card: () => <SpendPulseCard period={PERIOD} />,
    reads: { useDailySpend: "object" },
    empty: en.mobile.emptySpendPulse,
  },
  {
    name: "income sources",
    card: () => <IncomeSourcesCard period={PERIOD} />,
    reads: { useIncomeSources: "list" },
    empty: en.mobile.emptyIncomeSources,
  },
  {
    name: "subscriptions",
    card: () => <SubscriptionsCard />,
    reads: { useRecurringExpenses: "list" },
    empty: en.mobile.emptySubscriptions,
  },
  {
    name: "income vs expenses",
    card: () => <IncomeExpenseTrendCard />,
    reads: { useCashflow: "list" },
    empty: en.mobile.emptyTrend,
  },
  {
    name: "forecast",
    card: () => <ForecastCardMobile />,
    reads: { useForecast: "object" },
    empty: en.mobile.emptyForecast,
  },
  {
    name: "net worth trend",
    card: () => <NetWorthTrendCard />,
    reads: { useNetWorthHistory: "list" },
    empty: en.mobile.emptyNetWorth,
  },
  {
    name: "category trend",
    card: () => <CategoryTrendCardMobile />,
    reads: { useMultiCategoryTrend: "list" },
    empty: en.mobile.emptyCategoryTrend,
  },
  {
    name: "investments",
    card: () => <InvestmentsCardMobile />,
    reads: { useInvestments: "list", useInvestmentSummary: "object" },
    empty: null,
  },
  {
    name: "currency exposure",
    card: () => <CurrencyExposureCardMobile />,
    reads: { useCurrencyExposure: "list" },
    empty: null,
  },
];

const EACH_READ = CARDS.flatMap((c) =>
  Object.entries(c.reads).map(([read, shape]) => ({ ...c, read, shape })),
);

beforeEach(() => {
  for (const key of Object.keys(answers)) delete answers[key];
});

describe("a card whose read failed (#1788)", () => {
  it.each(EACH_READ)("the $name card says so when $read fails", ({ card, read, empty }) => {
    answers[read] = FAILED;
    render(card());

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    if (empty) expect(screen.queryByText(empty)).toBeNull();
  });
});

describe("a card whose answer has the wrong shape (#1788)", () => {
  it.each(EACH_READ)(
    "the $name card reads $read in the wrong shape as empty, with the error sentence",
    ({ card, read, shape }) => {
      // A list where an object belongs and an object where a list belongs: the spec's own swap.
      answers[read] = answered(shape === "list" ? { items: [{}] } : [{}]);
      render(card());

      expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    },
  );
});

describe("the forecast card over withheld day counts (#1788)", () => {
  it("prints no day count it was not given", () => {
    answers.useForecast = answered({
      month: "2026-09",
      days_total: null,
      days_elapsed: null,
      based_on_months: null,
      confidence_level: "low",
      projected_net_worth: null,
      current_net_worth: null,
      projected_income: null,
      projected_expenses: null,
    });
    render(<ForecastCardMobile />);

    expect(screen.getByText(en.mobile.forecastTitle)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\bnull\b/);
    expect(document.body.textContent).not.toContain("Day ");
  });

  it("puts no sign on projected expenses it was not given (#1792)", () => {
    // The minus stood in front of the dash: "−—", a sign on a figure that is not there.
    answers.useForecast = answered({
      month: "2026-09",
      days_total: 30,
      days_elapsed: 12,
      based_on_months: 3,
      confidence_level: "low",
      projected_net_worth: 1000,
      current_net_worth: 900,
      projected_income: 2000,
      projected_expenses: null,
    });
    render(<ForecastCardMobile />);

    const expenses = screen.getByText(en.mobile.forecastExpenses).parentElement;
    expect(expenses?.textContent).toContain("—");
    expect(expenses?.textContent).not.toContain("−");
  });

  it("still signs the projected expenses it was given", () => {
    answers.useForecast = answered({
      month: "2026-09",
      days_total: 30,
      days_elapsed: 12,
      based_on_months: 3,
      confidence_level: "high",
      projected_net_worth: 1000,
      current_net_worth: 900,
      projected_income: 2000,
      projected_expenses: 1900,
    });
    render(<ForecastCardMobile />);

    const expenses = screen.getByText(en.mobile.forecastExpenses).parentElement;
    expect(expenses?.textContent).toContain("−");
    expect(expenses?.textContent).toMatch(/1\D?900/);
  });

  it("reads an answer without a forecast in it as unreadable, not as a pill named undefined", () => {
    // The spec's "empty" answer: `{}` drew the translation key "mobile.conf.undefined".
    answers.useForecast = answered({});
    render(<ForecastCardMobile />);

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    expect(document.body.textContent).not.toMatch(/\bundefined\b/);
  });

  it("still prints the day count it was given", () => {
    answers.useForecast = answered({
      month: "2026-09",
      days_total: 30,
      days_elapsed: 12,
      based_on_months: 3,
      confidence_level: "high",
      projected_net_worth: 1000,
      current_net_worth: 900,
      projected_income: 2000,
      projected_expenses: 1900,
    });
    render(<ForecastCardMobile />);

    expect(screen.getByText("Day 12 of 30")).toBeInTheDocument();
  });
});

/* WHAT THE PHONE'S FORECAST ANSWERS: the desktop card's question since the owner's ruling of
   2026-08-04, the payment accounts at the end of the month. The phone printed the projected net
   worth instead, so a month that ends overdrawn read as a healthy figure. */
describe("the forecast card answers the payment accounts, as the desktop card does", () => {
  const MONTH_THAT_ENDS_OVERDRAWN = {
    month: "2026-08",
    days_total: 31,
    days_elapsed: 27,
    based_on_months: 6,
    confidence_level: "high",
    projected_income: 3200,
    projected_expenses: 2400,
    // Net worth moves by −500 and the payment accounts by −300, so the change line names its pair.
    current_net_worth: 48000,
    projected_net_worth: 47500,
    current_balance: 200,
    projected_balance: -100,
  };

  it("prints the payment accounts' month end and its change, not net worth", () => {
    answers.useForecast = answered(MONTH_THAT_ENDS_OVERDRAWN);
    const { container } = render(<ForecastCardMobile />);
    const text = container.textContent ?? "";

    expect(text).toContain(formatEur(-100, "sum"));
    expect(text).toContain(`−${formatEur(300, "row")} ${en.mobile.forecastVsNow}`);
    expect(text).not.toContain(formatEur(47500, "sum"));
    expect(text).not.toContain(formatEur(500, "row"));
  });

  it("falls back to net worth where the server could not work out the buffer", () => {
    answers.useForecast = answered({
      ...MONTH_THAT_ENDS_OVERDRAWN,
      current_balance: null,
      projected_balance: null,
    });
    const { container } = render(<ForecastCardMobile />);
    const text = container.textContent ?? "";

    expect(text).toContain(formatEur(47500, "sum"));
    expect(text).toContain(`−${formatEur(500, "row")} ${en.mobile.forecastVsNow}`);
  });

  it("falls back to net worth when only one of the two balance figures came", () => {
    answers.useForecast = answered({ ...MONTH_THAT_ENDS_OVERDRAWN, projected_balance: null });
    const { container } = render(<ForecastCardMobile />);
    const text = container.textContent ?? "";

    expect(text).toContain(formatEur(47500, "sum"));
    expect(text).toContain(`−${formatEur(500, "row")} ${en.mobile.forecastVsNow}`);
  });

  it("dashes the headline and draws no change line when neither figure came", () => {
    answers.useForecast = answered({
      ...MONTH_THAT_ENDS_OVERDRAWN,
      current_balance: null,
      projected_balance: null,
      current_net_worth: null,
      projected_net_worth: null,
    });
    const { container } = render(<ForecastCardMobile />);
    const text = container.textContent ?? "";

    expect(text).toContain(formatEur(null, "sum"));
    expect(text).not.toContain(en.mobile.forecastVsNow);
    expect(text).not.toMatch(/\bnull\b/);
  });
});

/* THE BASE IS NOT AN EXPOSURE, whichever it is (#1849): the desktop card's rule, on the phone. */
describe("the currency card on a dollar base", () => {
  beforeEach(() =>
    setInstallationRegion({
      country: "US",
      timeZone: "America/New_York",
      firstWeekday: "sun",
      chosen: true,
      baseCurrency: "USD",
    }),
  );
  afterEach(() => setInstallationRegion(DEFAULT_REGION));

  const dollars = {
    base_currency: "USD",
    currency: "USD",
    balance: 2500,
    balance_base: 2500,
    rate: 0.8,
    rate_is_fallback: false,
  };

  it("leaves the page for a household that holds only the base", () => {
    answers.useCurrencyExposure = answered([dollars]);
    const { container } = render(<CurrencyExposureCardMobile />);

    expect(container).toBeEmptyDOMElement();
  });

  it("lists the euros and not the dollars", () => {
    answers.useCurrencyExposure = answered([
      dollars,
      { ...dollars, currency: "EUR", balance: 1000, balance_base: 1250, rate: 1 },
    ]);
    render(<CurrencyExposureCardMobile />);

    expect(screen.getByText("EUR")).toBeInTheDocument();
    expect(screen.queryByText("USD")).toBeNull();
  });
});

/* THE PHONE'S INVESTMENTS CARD WAITS FOR ITS SUMMARY (#1850) as it waits for its list: a figure
   still on its way is not a withheld one, so no dash stands in for it. */
describe("the investments card while its summary is still out", () => {
  it("draws nothing yet, rather than a dash that reads as withheld", () => {
    answers.useInvestments = answered([
      {
        id: "h1",
        name: "World ETF",
        kind: "etf",
        current_value: 1000,
        currency: "EUR",
        is_active: true,
      },
    ]);
    const { container } = render(<InvestmentsCardMobile />);

    expect(container.textContent).not.toContain("—");
    expect(container).toBeEmptyDOMElement();
  });

  it("names the other kind as another investment, as the desktop card does (#2128)", () => {
    answers.useInvestments = answered([
      {
        id: "h1",
        name: "Gold",
        kind: "other",
        current_value: 1000,
        currency: "EUR",
        is_active: true,
      },
    ]);
    answers.useInvestmentSummary = answered({
      base_currency: "EUR",
      holding_count: 1,
      value: 1000,
      priced_value: 1000,
      cost: 1000,
      kinds: [{ kind: "other", holding_count: 1, value: 1000, priced_value: 1000, cost: 1000 }],
      unconvertible_currencies: [],
    });
    render(<InvestmentsCardMobile />);

    expect(screen.getByText("Other investment")).toBeInTheDocument();
  });
});
