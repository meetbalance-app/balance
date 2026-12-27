/**
 * A WITHHELD MONTH WITHHOLDS THE AVERAGE ONLY WHEN THE AVERAGE READS IT (#2120, item 3).
 *
 * The card divides the whole months alone — never the running month, never a month the ledger
 * began inside — but it asked whether EVERY returned month had both figures. A running month whose
 * income could not be converted therefore took the dash away from an average it never used. A
 * whole month without a figure still withholds it: a sum with a hole is a hole.
 */
import { renderWithI18n as render } from "@/test/render";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { installationToday } from "@/lib/dates";

beforeAll(() => {
  // recharts measures its container on mount and jsdom has no ResizeObserver.
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const cashflow = { data: [] as unknown[], isLoading: false, isFetching: false, isError: false };
let firstWhole = "2020-01-01";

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
    useFirstWholeMonth: () => ({ data: { cashflow: firstWhole, spend: firstWhole } }),
  };
});

import { IncomeExpenseTrend } from "./income-expense-trend";

/** Three months back, two, one, and the running month, as `YYYY-MM`. */
const [m3, m2, m1, running] = [3, 2, 1, 0].map((back) => {
  const now = installationToday();
  const d = new Date(now.getFullYear(), now.getMonth() - back, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}) as [string, string, string, string];

const month = (m: string, income: number | null, expenses: number | null) => ({
  base_currency: "EUR",
  month: m,
  income,
  expenses,
  net: income === null || expenses === null ? null : income - expenses,
});

function answer(): string {
  render(<IncomeExpenseTrend period={{}} />);
  return document.body.textContent ?? "";
}

describe("the income-vs-expenses average beside a withheld month", () => {
  it("is stated when only the running month is withheld", () => {
    firstWhole = "2020-01-01";
    cashflow.data = [
      month(m3, 3000, 2000),
      month(m2, 3000, 2000),
      month(m1, 3000, 2000),
      month(running, null, 500),
    ];
    const text = answer();
    expect(text).toMatch(/\+€1,000(?!\d)/);
    expect(text).toContain("per month, across 3 months");
  });

  it("is stated when only a month the ledger began inside is withheld", () => {
    // The ledger began on the 1st of m2, so m3 is a part month the average does not read.
    firstWhole = `${m2}-01`;
    cashflow.data = [month(m3, null, 400), month(m2, 3000, 2000), month(m1, 3000, 2000)];
    const text = answer();
    expect(text).toMatch(/\+€1,000(?!\d)/);
    expect(text).toContain("per month, across 2 months");
  });

  it("stays withheld when a whole month it divides is withheld", () => {
    firstWhole = "2020-01-01";
    cashflow.data = [month(m3, 3000, 2000), month(m2, null, 2000), month(m1, 3000, 2000)];
    const text = answer();
    expect(text).not.toMatch(/€1,000(?!\d)/);
    expect(text).toContain("—");
  });

  it("takes no caption with its denominator while it is withheld (#2150, item 1)", () => {
    firstWhole = "2020-01-01";
    cashflow.data = [month(m3, 3000, 2000), month(m2, null, 2000), month(m1, 3000, 2000)];
    const text = answer();
    expect(text).toContain("—");
    expect(text).not.toMatch(/across \d+ months?/);
  });
});
