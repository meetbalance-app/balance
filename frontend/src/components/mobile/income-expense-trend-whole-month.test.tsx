/**
 * The phone's income-vs-expenses card waits for one whole observed month (#1538).
 *
 * MEASURED ON A FRESH INSTANCE, 25 September 2026: one account, six transactions on 23-25
 * September. The card drew one pair of bars under "Last 12 months", three days of the running
 * month, because its only floor was an empty answer and `/dashboard/cashflow` buckets the running
 * month like any other. The desktop card waits for one completed month (`MIN_WHOLE_MONTHS`); a
 * month counts once it has ended and the ledger already existed on its 1st, the server's rule for
 * an observed month, which the server names for the cashflow filter the bars count on (#1744).
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";

const state = {
  points: [] as { month: string; income: number; expenses: number; net: number }[],
  /* The first whole month on the cashflow filter; undefined is not answered yet. */
  firstWhole: undefined as string | null | undefined,
};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCashflow: () => ({ data: state.points, isLoading: false, isError: false }),
    useFirstWholeMonth: () => ({
      data: state.firstWhole === undefined ? undefined : { cashflow: state.firstWhole },
      isLoading: false,
      isError: false,
    }),
  };
});

import { IncomeExpenseTrendCard } from "./mobile-dashboard-cards";

const AUGUST = { month: "2026-08", income: 2400, expenses: 1900, net: 500 };
const SEPTEMBER = { month: "2026-09", income: 75, expenses: 156.9, net: -81.9 };

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-09-25T12:00:00"));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the phone's income-vs-expenses card", () => {
  it("draws nothing from the running month alone", () => {
    // The measured day one: three days of September and nothing before them.
    state.points = [SEPTEMBER];
    state.firstWhole = "2026-10-01";
    render(<IncomeExpenseTrendCard />);
    expect(screen.getByText(en.mobile.emptyTrend)).toBeInTheDocument();
  });

  it("does not count a month the ledger began in the middle of", () => {
    // A ledger from 28 August: its first whole month is September.
    state.points = [AUGUST, SEPTEMBER];
    state.firstWhole = "2026-09-01";
    render(<IncomeExpenseTrendCard />);
    expect(screen.getByText(en.mobile.emptyTrend)).toBeInTheDocument();
  });

  it("waits while the ledger's start is not known", () => {
    state.points = [AUGUST, SEPTEMBER];
    state.firstWhole = undefined;
    render(<IncomeExpenseTrendCard />);
    expect(screen.getByText(en.mobile.emptyTrend)).toBeInTheDocument();
  });

  it("draws once one month has been observed whole", () => {
    // The control, green with or without the floor: the three cases above cannot be passed by a
    // card that never draws.
    state.points = [AUGUST, SEPTEMBER];
    state.firstWhole = "2026-08-01";
    render(<IncomeExpenseTrendCard />);
    expect(screen.queryByText(en.mobile.emptyTrend)).toBeNull();
    expect(screen.getByText(en.mobile.last12m)).toBeInTheDocument();
  });
});
