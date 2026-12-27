/**
 * THE INSIGHTS PAGE WRITES ITS AMOUNTS IN THE INSTALLATION'S BASE (#1850, #1851). Every amount the
 * month answer carries is the server's figure in the base (`insights_page.build_month` reads
 * `fx.get_base_currency`); the answer names no currency of its own, so the page writes the base the
 * browser read from `/region`. Five signed figures wrote a literal euro instead, and the American
 * demo showed "+€215" over a sentence that said "$215": finding 01's big figure, the masthead's
 * Over, the ribbon's net, and the net worth change in both of its sentences.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import type { InsightsMonth } from "@/lib/types";
import { renderWithI18n as render, screen } from "@/test/render";

vi.mock("@/hooks/use-api", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useInsightWhy: () => ({ data: undefined, isError: false }),
  useFirstWholeMonth: () => ({ data: { cashflow: "2025-10-01", spend: "2025-10-01" } }),
}));

const { Findings } = await import("./findings");
const { Masthead } = await import("./masthead");
const { NetWorth } = await import("./net-worth");
const { Ribbon } = await import("./ribbon");

const AMERICAN = { ...DEFAULT_REGION, country: "US", chosen: true, baseCurrency: "USD" };

/** October 2025 to September 2026. */
const MONTHS = Array.from(
  { length: 12 },
  (_, i) => `${2025 + Math.floor((i + 9) / 12)}-${String(((i + 9) % 12) + 1).padStart(2, "0")}`,
);

/** The American demo's September 2026, in the base: Shopping $215 above its normal of $381. */
const SEPTEMBER: InsightsMonth = {
  base_currency: "USD",
  month: "2026-09",
  months: MONTHS,
  first_steppable: "2026-01",
  history: "full",
  has_previous_year: false,
  figures: { spent: 3835.4, income: 4745, over: 909.6 },
  compare: { prev: null, yoy: null, norm: null },
  categories: [],
  default_row: [],
  findings: [
    {
      number: 1,
      kind: "category_above_normal",
      category_id: "cat_shopping",
      value: 595.58,
      normal: 380.94,
      normal_month: 380.94,
      difference: 214.64,
      pct: 56.3,
      spark: [
        319.82, 559.35, 402.93, 296.61, 314.61, 268.64, 403.63, 527.01, 185.88, 243.86, 514.86,
        595.58,
      ],
      trip: null,
    },
  ],
  trip: null,
  slope: null,
  cashflow: MONTHS.map((month) => ({
    month,
    income: 4745,
    spent: 3835.4,
    over: 909.6,
    income_extra: null,
  })),
  cashflow_summary: { kept_months: 12, widest_month: "2026-09" },
  net_worth: MONTHS.map((month, i) => ({ month, value: 100_000 + i * 1_000 })),
  net_worth_high: { month: "2026-09", value: 111_000 },
  net_worth_change: { value: 12_000, since: "2025-09", full: true },
};

beforeEach(() => setInstallationRegion(AMERICAN));
afterEach(() => setInstallationRegion(DEFAULT_REGION));

/** The text of `container`, which must name dollars and never the euro. */
function inDollars(container: HTMLElement): string {
  const text = container.textContent ?? "";
  expect(text, "no euro on a dollar installation").not.toContain("€");
  return text;
}

describe("on a dollar installation, the Insights page writes dollars", () => {
  it("in finding 01's figure, as its sentence and its note do", () => {
    const { container } = render(
      <Findings
        data={SEPTEMBER}
        selected={null}
        savingsChosen={false}
        onSelect={vi.fn()}
        onSavings={vi.fn()}
        aiEnabled={false}
      />,
    );
    expect(screen.getByText("+$215")).toBeInTheDocument();
    const text = inDollars(container);
    expect(text).toContain("You spent $215 more on");
    expect(text).toContain("Usually $381 a month.");
  });

  it("in the masthead's Over, as in its sentence and the other two figures", () => {
    const { container } = render(
      <Masthead
        data={SEPTEMBER}
        compare="prev"
        onCompare={vi.fn()}
        month="2026-09"
        onMonth={vi.fn()}
      />,
    );
    expect(screen.getByText("+$910")).toBeInTheDocument();
    inDollars(container);
  });

  it("in the ribbon's net, as in its income and spending", () => {
    // The shown month's tooltip opens when 03 asks: a change of `opened`.
    const { container, rerender } = render(<Ribbon data={SEPTEMBER} opened={0} />);
    rerender(<Ribbon data={SEPTEMBER} opened={1} />);
    expect(screen.getByText("+$910")).toBeInTheDocument();
    inDollars(container);
  });

  it("in the net worth change, over twelve months and since the first snapshot", () => {
    const { container, rerender } = render(<NetWorth data={SEPTEMBER} />);
    expect(
      screen.getByText("+$12,000 in the twelve months through September 2026."),
    ).toBeInTheDocument();
    inDollars(container);

    rerender(
      <NetWorth
        data={{ ...SEPTEMBER, net_worth_change: { value: 10_000, since: "2025-10", full: false } }}
      />,
    );
    expect(screen.getByText("+$10,000 since October 2025.")).toBeInTheDocument();
    inDollars(container);
  });
});
