/**
 * The card's monthly averages round a tie as the server does (#1999).
 *
 * The averages were float divisions of float sums: two whole months of 100.00 and 100.99 averaged
 * to 100.495, which a double holds as 100.49499…, so the answer printed €100 where the money core's
 * one rule (a half away from zero, applied once, to the cent) gives 100.50 and the answer €101, as
 * an average the server sent would read. They are whole minor units now, added exactly and divided
 * once (`divideMinor`), and the net is the two averages' difference, which never rounds.
 */
import { renderWithI18n as render } from "@/test/render";
import { beforeAll, describe, expect, it, vi } from "vitest";

beforeAll(() => {
  // recharts measures its container on mount and jsdom has no ResizeObserver.
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const cashflow = { data: [] as unknown[], isLoading: false, isFetching: false, isError: false };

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
    useFirstWholeMonth: () => ({ data: { cashflow: "2020-01-01", spend: "2020-01-01" } }),
  };
});

import { IncomeExpenseTrend } from "./income-expense-trend";

const months = (() => {
  const now = new Date();
  return [2, 1].map((back) => {
    const d = new Date(now.getFullYear(), now.getMonth() - back, 1);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
  });
})();

describe("the income-vs-expenses averages", () => {
  it("round a tie of income a half away from zero", () => {
    cashflow.data = [
      { base_currency: "EUR", month: months[0], income: 100.0, expenses: 0, net: 100.0 },
      { base_currency: "EUR", month: months[1], income: 100.99, expenses: 0, net: 100.99 },
    ];
    render(<IncomeExpenseTrend period={{}} />);
    const text = document.body.textContent ?? "";
    expect(text).toMatch(/\+€101(?!\d)/);
    expect(text).not.toMatch(/€100(?!\d)/);
  });

  it("round a tie of expenses a half away from zero too", () => {
    cashflow.data = [
      { base_currency: "EUR", month: months[0], income: 0, expenses: 100.0, net: -100.0 },
      { base_currency: "EUR", month: months[1], income: 0, expenses: 100.99, net: -100.99 },
    ];
    render(<IncomeExpenseTrend period={{}} />);
    const text = document.body.textContent ?? "";
    expect(text).toMatch(/−€101(?!\d)/);
    expect(text).not.toMatch(/€100(?!\d)/);
  });
});
