/**
 * The phone's three annual totals print what the server published, including nothing.
 *
 * THE DEFECT. `formatEur(annual?.total_income ?? 0, "sum")` — three of them — turned a figure the
 * backend withheld on purpose into "EUR 0,00", in the income ink. The backend nulls these three
 * when a currency has no loaded rate (`dashboard_reports.py`, via `fx.finite_or_none`) and
 * `formatEur` returns the em-dash for a null; the `?? 0` took that decision away before the
 * formatter ever saw it.
 *
 * IT WAS VISIBLE ON THE SAME SCREEN. The month table below these tiles passes the raw nullable
 * straight through, so the same three figures printed as em-dashes three rows down. One screen,
 * two answers to the same question, and the tiles were the confident one.
 *
 * THE TWIN, already gated, on the phone dashboard's Savings tile: "the tile printed EUR 0 both
 * times — a confident zero about someone's savings, including where the server withheld the
 * figure on purpose."
 *
 * BOTH BRANCHES ARE HERE, because a test that only checks the em-dash would pass on a screen
 * that can no longer print a figure at all.
 */
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import en from "@/lib/i18n/messages/en.json";
import { NOT_MEASURED, formatEur } from "@/lib/utils";

const state = {
  annual: undefined as unknown,
  /** The cashflow filter's first booking day, as the server names it (#1975). */
  firstDay: undefined as string | null | undefined,
  /** The annual read failed (#1788). */
  annualError: false,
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

vi.mock("next/navigation", () => ({
  usePathname: () => "/reports",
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
    /* A RESOLVER, NOT A QUERY. The blanket stub above returns a query-shaped OBJECT for
       every export, and `useCategoryName()` returns `(id, fallback) => string`. Nothing in
       this file calls it today — the stub leaves the breakdown empty, so the donut maps
       nothing — but the first test that feeds this screen a category would get
       "catName is not a function". The sibling phone tests already carry this line. */
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useAnnualReport: () => ({ data: state.annual, isLoading: false, isError: state.annualError }),
    // A ledger that saw the whole year: the Cash flow tiles count whole months only (#1687).
    useFirstWholeMonth: () => ({
      data: { cashflow: "2026-01-01", spend: "2026-01-01", cashflow_first_day: state.firstDay },
      isLoading: false,
      isError: false,
    }),
  };
});

import * as useApi from "@/hooks/use-api";
import { MobileReports } from "./mobile-reports";

/** One tile's own value, read through its label so the assertion is about THAT tile.
 *
 *  `getByText` alone is not it: the month table three rows down renders the same three words as
 *  its column headers, so a bare query matches two nodes and throws before it can assert
 *  anything. The tile's label is a `Label` (`div.label-micro`); the header is a plain span. */
function tileValue(label: string): string {
  const el = screen.getAllByText(label).find((node) => node.classList.contains("label-micro"));
  if (!el) throw new Error(`no tile label reads ${label}`);
  const tile = el.parentElement;
  if (!tile) throw new Error(`the ${label} tile has no container to read`);
  const text = (tile.textContent ?? "").replace(label, "").replace(/\s+/g, " ").trim();
  if (!text) throw new Error(`the ${label} tile carries a label and no value`);
  return text;
}

/** The tile itself, for an assertion about its ink rather than its text. */
function tile(label: string): HTMLElement {
  const el = screen.getAllByText(label).find((node) => node.classList.contains("label-micro"));
  const parent = el?.parentElement;
  if (!parent) throw new Error(`no tile labelled ${label}`);
  return parent;
}

const ANNUAL = (over: Record<string, unknown>) => ({
  year: 2026,
  total_income: null,
  total_expenses: null,
  total_net: null,
  months: [],
  categories: [],
  prev_year_income: null,
  prev_year_expenses: null,
  prev_year_net: null,
  unconvertible_currencies: [],
  ...over,
});

beforeEach(() => {
  state.annual = undefined;
  state.annualError = false;
  // A ledger older than any year drawn here, so the ledger's start decides nothing above #1538.
  state.firstDay = "2024-01-15";
});

describe("the three annual totals on a phone", () => {
  it("prints the figures the server published", () => {
    state.annual = ANNUAL({ total_income: 4520.43, total_expenses: 3357.09, total_net: 1163.34 });
    render(<MobileReports />);
    /* COMPARED THROUGH THE FORMATTER, not against a string: the tiles draw with the "sum" kind,
       which rounds, and the grouping follows the active locale — a hand-written "4.520" would
       assert the locale and the rounding rather than the figure. */
    expect(tileValue("Income")).toBe(formatEur(4520.43, "sum"));
    expect(tileValue("Expenses")).toBe(formatEur(3357.09, "sum"));
    expect(tileValue("Net")).toBe(formatEur(1163.34, "sum"));
  });

  it("says nothing where the server measured nothing, rather than zero", () => {
    state.annual = ANNUAL({});
    render(<MobileReports />);
    expect(tileValue("Income"), "a withheld income is not EUR 0,00").toBe(NOT_MEASURED);
    expect(tileValue("Expenses"), "nor a withheld expense").toBe(NOT_MEASURED);
    expect(tileValue("Net"), "nor a withheld net result").toBe(NOT_MEASURED);
  });

  it("does not paint an unmeasured net in the ink of a direction it does not have", () => {
    state.annual = ANNUAL({});
    render(<MobileReports />);
    const ink = tile("Net").querySelector('[class*="text-income"], [class*="text-expense"]');
    expect(ink, "a figure nobody measured has no side to be on").toBeNull();
  });

  it("still paints a measured net, so the assertion above is about the refusal", () => {
    state.annual = ANNUAL({ total_net: -880.5 });
    render(<MobileReports />);
    expect(
      tile("Net").querySelector('[class*="text-expense"]'),
      "a negative net is expense ink",
    ).not.toBeNull();
  });
});

/** Twelve rows as `/dashboard/annual` sends them: zeros, and September's own figures. */
function yearWith(september: { income: number; expenses: number; net: number }) {
  return [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((month) =>
    month === 9 ? { month, ...september } : { month, income: 0, expenses: 0, net: 0 },
  );
}

/** How many months the annual chart draws, read off its axis; null when there is no chart. */
function chartMonths(): number | null {
  const chart = document.querySelector("svg.tabular");
  return chart ? chart.querySelectorAll('text[text-anchor="middle"]').length : null;
}

/**
 * The annual chart starts at the ledger (#1538).
 *
 * MEASURED ON TWO FRESH INSTANCES, 25 September 2026. Day one (six transactions on 23-25
 * September): the running line lay on EUR 0 from January to August, months before the first
 * booking drawn as measured zeros. Empty (no account): a flat line over January to September and
 * three tiles reading EUR 0. The server fills both with 0/0/0 rows; the screen is what must know
 * those months were never observed.
 */
describe("the annual chart and the ledger", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-09-25T12:00:00"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("draws no month before the ledger began", () => {
    state.firstDay = "2026-09-23";
    state.annual = ANNUAL({
      total_income: 75,
      total_expenses: 156.9,
      total_net: -81.9,
      months: yearWith({ income: 75, expenses: 156.9, net: -81.9 }),
    });
    render(<MobileReports />);
    expect(chartMonths(), "September alone, not January to September").toBe(1);
    expect(tileValue("Income"), "and the tiles keep their figures").toBe(formatEur(75, "sum"));
  });

  it("draws no chart and no figures without a ledger", () => {
    state.firstDay = null;
    state.annual = ANNUAL({
      total_income: 0,
      total_expenses: 0,
      total_net: 0,
      months: yearWith({ income: 0, expenses: 0, net: 0 }),
    });
    render(<MobileReports />);
    expect(chartMonths(), "no line over nine months nobody measured").toBeNull();
    expect(tileValue("Income"), "an empty ledger is not EUR 0").toBe(NOT_MEASURED);
    expect(tileValue("Expenses")).toBe(NOT_MEASURED);
    expect(tileValue("Net")).toBe(NOT_MEASURED);
  });
});

/**
 * The Cashflow tab's average net (#1581). A month whose currency has no rate stays out of the
 * average, and with no month measured there is no average: the tile fell back to € 0, in the
 * income ink.
 */
describe("the average net on a phone", () => {
  const withheld = { month: 9, income: null, expenses: 156.9, net: null };
  const zeros = yearWith({ income: 0, expenses: 0, net: 0 });

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-09-25T12:00:00"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("is the dash when no month was measured, not € 0 in the income ink", () => {
    state.annual = ANNUAL({ months: [...zeros.slice(0, 8), withheld] });
    render(<MobileReports />);
    fireEvent.click(screen.getByRole("button", { name: "Cash flow" }));
    expect(tileValue("Avg net")).toBe(NOT_MEASURED);
    expect(
      tile("Avg net").querySelector('[class*="text-income"], [class*="text-expense"]'),
      "an average nobody measured has no side to be on",
    ).toBeNull();
  });

  it("still averages the months that were measured, and leaves the withheld one out", () => {
    const august = { month: 8, income: 3000, expenses: 2500, net: 500 };
    state.annual = ANNUAL({ months: [...zeros.slice(0, 7), august, withheld] });
    render(<MobileReports />);
    fireEvent.click(screen.getByRole("button", { name: "Cash flow" }));
    expect(tileValue("Avg net")).toBe(formatEur(500, "sum"));
  });
});

/**
 * A FAILED READ IS NOT A DASH ON ITS OWN (#1788). Measured by `e2e/bad-api-answers.spec.ts` at
 * 390 px: with every read failing, the screen drew three dashes under Income, Expenses and Net and
 * no sentence saying anything had failed; each tab below fell back to its own empty sentence or,
 * on Cashflow, to "0" positive and negative months.
 */
describe("the reports screen when its reads fail (#1788)", () => {
  const FAILED = { data: undefined, isLoading: false, isError: true, refetch: vi.fn() };
  const READS = ["useCategoryBreakdownFull", "useNetWorthHistory", "useIncomeSources"] as const;

  afterEach(() => {
    for (const hook of READS) vi.mocked(useApi[hook]).mockReset();
  });

  it("says the totals could not be updated instead of three dashes", () => {
    state.annualError = true;
    render(<MobileReports />);

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    expect(screen.queryAllByText(NOT_MEASURED)).toHaveLength(0);
  });

  it("reads a year answered as a list as empty, under the same sentence", () => {
    state.annual = [ANNUAL({ total_income: 10 })];
    render(<MobileReports />);

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
  });

  it.each([
    ["Overview", "useCategoryBreakdownFull", null],
    ["Categories", "useCategoryBreakdownFull", en.transactions.emptyTitle],
    ["Net worth", "useNetWorthHistory", en.mobile.nwEmpty],
    ["Cash flow", "useIncomeSources", null],
  ] as const)("the %s tab says its read failed", (tab, read, empty) => {
    state.annual = ANNUAL({ total_income: 10, total_expenses: 5, total_net: 5 });
    vi.mocked(useApi[read]).mockReturnValue(FAILED as never);
    render(<MobileReports />);
    fireEvent.click(screen.getByRole("button", { name: tab }));

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    if (empty) expect(screen.queryByText(empty)).toBeNull();
  });

  it("the Cashflow tab counts no months over a year that did not arrive", () => {
    state.annualError = true;
    render(<MobileReports />);
    fireEvent.click(screen.getByRole("button", { name: "Cash flow" }));

    expect(screen.queryByText(en.mobile.cfPositive)).toBeNull();
  });
});
