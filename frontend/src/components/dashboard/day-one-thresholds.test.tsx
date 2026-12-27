/**
 * Two cards stop making a statement their data cannot carry — and start again at a measured value.
 *
 * THE THRESHOLDS WERE MEASURED, NOT CHOSEN. Each card was rendered against a rising ledger on a
 * real instance and read back (30 August 2026, #750):
 *
 *   Income sources, by payments from the same counterparty:
 *     1x  "€ 75 · 100% of your income depends on one source"
 *     2x  "€ 150 · 100% of your income depends on one source"
 *     3x  "€ 225 · 100% of your income depends on one source"
 *   The sentence never moves, because with one source the share is 100% by construction. So the
 *   other axis was measured too — distinct sources: 1 → "100% depends on one source", 2 → "56%
 *   from one source", 3 → "43%". That is where the share becomes a measurement, but a
 *   distinct-source floor is the wrong repair and the card says so itself: a reader with one
 *   employer is exactly who the warning is for. What day one lacks is a second PAYMENT.
 *
 *   Income vs expenses, by completed months of history:
 *     0  "−€ 82 · per month over 1 month · you kept −109%"
 *     1  "+€ 259 · per month over 2 months"
 *     2  "+€ 373 · per month over 3 months"
 *   Always one more month than there were: the running, unfinished month was in the denominator.
 *
 * THE SUM STAYS, THE STATEMENT WAITS — the owner's rule, and the reason each test asserts BOTH
 * halves. A repair that blanked the card would satisfy "no false claim" and fail the rule.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { formatDate, NOT_MEASURED, toIsoDate } from "@/lib/utils";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

beforeAll(() => {
  // recharts measures its container on mount and jsdom has no ResizeObserver.
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const cashflow = { data: [] as unknown[], isLoading: false, isFetching: false, isError: false };
const incomeSources = {
  data: [] as unknown[],
  isLoading: false,
  isFetching: false,
  isError: false,
};
/* The first whole month on the cashflow filter, as `useFirstWholeMonth` answers it (#1744); null
   is a ledger with no rows. */
const ledger = { firstWhole: null as string | null };

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCashflow: () => ({ ...cashflow, refetch: vi.fn(), dataUpdatedAt: 1 }),
    useIncomeSources: () => ({ ...incomeSources, refetch: vi.fn(), dataUpdatedAt: 1 }),
    useFirstWholeMonth: () => ({ data: { cashflow: ledger.firstWhole, spend: ledger.firstWhole } }),
  };
});

import { IncomeSources } from "./income-sources";
import { IncomeExpenseTrend } from "./income-expense-trend";

const MONTH = (() => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
})();
const PREV_MONTH = (() => {
  const now = new Date();
  const d = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
})();

describe("income sources: one payment is not a source", () => {
  it("withholds the concentration claim while the top counterparty has paid once", () => {
    incomeSources.data = [
      { name: "J. de Vries", total: 75, count: 1, unconvertible_currencies: [] },
    ];
    render(<IncomeSources period={{}} />);
    // THE SUM STAYS — the money did arrive, and it is still the card's 30px answer.
    expect(screen.getAllByText(/75/).length).toBeGreaterThan(0);
    /* THE STATEMENT WAITS — and the assertion is on the SENTENCE, not on "100%".
       A bare `/100%/` also matches the row's own share in the list underneath ("J. de Vries ·
       100% · € 75"), which is a decomposition of the sum and stays: that source really is all of
       the listed income. What must go is the reading line that turns the share into an exposure
       claim. Measured on the instance the whole line disappears; here the row survives because
       the test renders the card expanded, while the board has it compact by default. */
    expect(screen.queryByText(/depends on one source|hangen aan/i)).not.toBeInTheDocument();
  });

  it("states it again at the second payment — the value the card's own empty state promises", () => {
    incomeSources.data = [
      { name: "J. de Vries", total: 150, count: 2, unconvertible_currencies: [] },
    ];
    render(<IncomeSources period={{}} />);
    expect(screen.getByText(/depends on one source/i)).toBeInTheDocument();
  });

  it("still speaks for a single-source income, which is who the warning is for", () => {
    // The card's own rule rejects a distinct-source floor for exactly this profile; a repair that
    // silenced it here would trade one wrong answer for a worse one.
    incomeSources.data = [
      { name: "Werkgever BV", total: 3000, count: 6, unconvertible_currencies: [] },
    ];
    render(<IncomeSources period={{}} />);
    expect(screen.getByText(/depends on one source/i)).toBeInTheDocument();
  });
});

describe("income vs expenses: the running month is not a month", () => {
  // A ledger older than the window: every month before this one was covered from its first day.
  beforeEach(() => {
    ledger.firstWhole = "2020-01-01";
  });

  it("withholds the per-month figure while no month has finished", () => {
    cashflow.data = [{ month: MONTH, income: 75, expenses: 156.9, net: -81.9 }];
    render(<IncomeExpenseTrend period={{}} />);
    // THE STATEMENT WAITS: no denominator, no savings rate, no "over N months".
    expect(screen.queryByText(/per month over|per maand over/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/-109|−109/)).not.toBeInTheDocument();
    // THE SUM STAYS: the running month keeps its place on the axis.
    expect(document.body.textContent ?? "").toMatch(/aug|sep|okt|nov|dec|jan|feb|m[ae]|jun|jul/i);
  });

  it("divides by completed months only, once one has finished", () => {
    cashflow.data = [
      { month: PREV_MONTH, income: 2400, expenses: 1800, net: 600 },
      { month: MONTH, income: 75, expenses: 156.9, net: -81.9 },
    ];
    render(<IncomeExpenseTrend period={{}} />);
    const text = document.body.textContent ?? "";
    // 600, not (600 - 81.9) / 2 = 259 — the running month is out of the denominator entirely.
    expect(text).toMatch(/600/);
    expect(text).not.toMatch(/259/);
    expect(text).toMatch(/1/); // "over 1 month"
  });
});

/**
 * PAST IS NOT WHOLE (#1538). Read off the code in the re-measurement of 25 September 2026: a ledger
 * begun on 23 September would, on 1 October, divide by September as one whole month — "−€ 82 · per
 * month over 1 month · you kept −109%" from eight days. A month counts only when the ledger already
 * existed on its first day, the server's rule for an observed month. The previous month plays
 * September here, so the clock does not have to move.
 */
describe("income vs expenses: a month counts from the ledger's first day (#1538)", () => {
  it("withholds the per-month figure for a month the ledger began inside", () => {
    cashflow.data = [{ month: PREV_MONTH, income: 75, expenses: 156.9, net: -81.9 }];
    // Begun on the 23rd of the previous month: its first whole month is this one.
    ledger.firstWhole = `${MONTH}-01`;
    render(<IncomeExpenseTrend period={{}} />);
    const text = document.body.textContent ?? "";
    expect(text).not.toMatch(/per month, across/);
    expect(text).not.toMatch(/you kept/);
    // The other half: the card still stands, with the dash where the figure would be.
    expect(text).toContain(NOT_MEASURED);
  });

  it("states it once the ledger reaches the month's first day — the matcher is not blind", () => {
    cashflow.data = [{ month: PREV_MONTH, income: 75, expenses: 156.9, net: -81.9 }];
    ledger.firstWhole = `${PREV_MONTH}-01`;
    render(<IncomeExpenseTrend period={{}} />);
    const text = document.body.textContent ?? "";
    expect(text).toMatch(/per month, across 1 month/);
    expect(text).toMatch(/you kept/);
  });

  it("still names next month's 1st when there is no ledger at all (the designer decides that line)", () => {
    cashflow.data = [];
    ledger.firstWhole = null;
    render(<IncomeExpenseTrend period={{}} />);
    const now = new Date();
    const next = toIsoDate(new Date(now.getFullYear(), now.getMonth() + 1, 1));
    expect(document.body.textContent ?? "").toContain(
      `first comparison lands on ${formatDate(next, "heading")}.`,
    );
  });

  it("names the first of the month after the first whole one", () => {
    // Begun on the 2nd, this month is not whole; the next one is, and it closes a month later.
    cashflow.data = [];
    const now = new Date();
    ledger.firstWhole = toIsoDate(new Date(now.getFullYear(), now.getMonth() + 1, 1));
    render(<IncomeExpenseTrend period={{}} />);
    const lands = toIsoDate(new Date(now.getFullYear(), now.getMonth() + 2, 1));
    expect(document.body.textContent ?? "").toContain(
      `first comparison lands on ${formatDate(lands, "heading")}.`,
    );
  });
});
