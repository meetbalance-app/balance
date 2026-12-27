/**
 * An asset class's return is computed over the holdings it has a cost for (#456).
 *
 * The row added EVERY holding's value into the numerator and only the priced ones' cost into the
 * denominator. One priced holding worth €1,000 that cost €1,000, beside one unpriced holding worth
 * €1,000, therefore read **+100%** on a portfolio that had not moved.
 *
 * THE SHAPE IS THE POINT. #552 measured that no backend test gives a holding a cost basis at all,
 * and that this card had no test of any kind — so the defect did not slip past a test, there was
 * none to slip past. The seed here is the shape that broke it: two holdings in one class, one
 * priced and one not, which is what a real portfolio looks like a week after it is entered.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import type { ReactNode } from "react";

import { renderWithI18n as render, screen } from "@/test/render";
import type { DashboardPeriodFilter, Investment, InvestmentSummary } from "@/lib/types";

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

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

const investments = { current: [] as Investment[] };
const summary = { current: undefined as unknown };
const totals = { current: undefined as InvestmentSummary | undefined };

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
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useInvestments: () => ({
      data: investments.current,
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
    }),
    useDashboardSummary: () => ({ data: summary.current, isLoading: false, isFetching: false }),
    useInvestmentSummary: () => ({
      data: totals.current ?? serve(investments.current),
      isLoading: false,
      isFetching: false,
    }),
  };
});

/**
 * What `GET /investments/summary` answers for euro holdings (#1850): per asset class the value, the
 * value of the holdings with a cost and that cost, in cents, biggest class first; a holding with
 * no figure withholds every total. The server sums since #1850, so the seed states its answer.
 */
function serve(holdings: Investment[]): InvestmentSummary {
  const cents = (value: number) => Math.round(value * 100);
  const kinds = new Map<string, { n: number; value: number; priced: number; cost: number }>();
  let unread = false;
  for (const h of holdings.filter((x) => x.is_active)) {
    const k = kinds.get(h.kind) ?? { n: 0, value: 0, priced: 0, cost: 0 };
    k.n += 1;
    if (h.current_value === null) unread = true;
    else {
      k.value += cents(h.current_value);
      if (h.cost_basis !== null) {
        k.priced += cents(h.current_value);
        k.cost += cents(h.cost_basis);
      }
    }
    kinds.set(h.kind, k);
  }
  const lines = [...kinds.entries()].map(([kind, k]) => ({
    kind,
    holding_count: k.n,
    value: unread ? null : k.value / 100,
    priced_value: unread ? null : k.priced / 100,
    cost: unread ? null : k.cost / 100,
  }));
  lines.sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
  const add = (pick: (k: { value: number; priced: number; cost: number }) => number) =>
    unread ? null : [...kinds.values()].reduce((sum, k) => sum + pick(k), 0) / 100;
  return {
    base_currency: "EUR",
    holding_count: holdings.length,
    value: add((k) => k.value),
    priced_value: add((k) => k.priced),
    cost: add((k) => k.cost),
    kinds: lines,
    unconvertible_currencies: [],
  };
}

vi.mock("@/hooks/queries/dashboard", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    useDashboardSummary: () => ({ data: summary.current, isLoading: false, isFetching: false }),
  };
});

import { InvestmentsWidget } from "./investments-widget";

function holding(over: Partial<Investment>): Investment {
  return {
    id: Math.random().toString(36).slice(2),
    name: "Holding",
    kind: "etf",
    current_value: 1000,
    cost_basis: null,
    currency: "EUR",
    is_active: true,
    quantity: null,
    ticker_symbol: null,
    isin: null,
    last_valued: null,
    ...over,
  } as Investment;
}

/**
 * The card takes a period and hands it straight to `useDashboardSummary`, which is stubbed here —
 * and the note at the row itself says the period "never reaches the figure". So an empty filter is
 * the honest value rather than a convenient one: every field on it is optional, and inventing
 * dates would suggest this test says something about a window it does not.
 */
const NO_PERIOD: DashboardPeriodFilter = {};

beforeEach(() => {
  investments.current = [];
  summary.current = undefined;
  totals.current = undefined;
});

describe("an asset class's return", () => {
  it("does not read as a gain when nothing gained", () => {
    // The exact shape from the issue: same class, one priced at cost, one with no cost recorded.
    investments.current = [
      holding({ name: "Priced", current_value: 1000, cost_basis: 1000 }),
      holding({ name: "Unpriced", current_value: 1000, cost_basis: null }),
    ];
    render(<InvestmentsWidget period={NO_PERIOD} />);
    expect(screen.queryByText(/\+100/)).toBeNull();
    // TWO SURFACES PRINT THIS RETURN and they must agree: the card's reading line, which was
    // always computed over the priced holdings alone, and the class row, which was not. Both are
    // still asserted — a single loose match would have been satisfied by the reading line while
    // the row beside it still said +100% — but since #559 they say it differently. A portfolio at
    // its cost is the level state, so the reading line states it in words and only the class row
    // carries a percentage. Dropping either assertion would leave that row unwatched.
    expect(screen.getByText(/0[.,]0\s*%/)).toBeInTheDocument();
    expect(screen.getByText(/equal to the purchase price/i)).toBeInTheDocument();
  });

  it("still reports a real gain on the holdings it has a cost for", () => {
    investments.current = [
      holding({ name: "Priced", current_value: 1200, cost_basis: 1000 }),
      holding({ name: "Unpriced", current_value: 5000, cost_basis: null }),
    ];
    render(<InvestmentsWidget period={NO_PERIOD} />);
    // 1200 over 1000 is +20%, whatever the unpriced holding beside it is worth. Written as the
    // exact string because `formatPercent` drops the decimal at ten and above (R12) — an earlier
    // draft of this line asked for "+20.0%" and went red against the CORRECT figure.
    expect(screen.getByText("+20%")).toBeInTheDocument();
    expect(screen.queryByText(/520/)).toBeNull();
  });

  it("says nothing rather than something wrong when no holding has a cost", () => {
    investments.current = [holding({ name: "Unpriced", current_value: 1000, cost_basis: null })];
    render(<InvestmentsWidget period={NO_PERIOD} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });
});

describe("a portfolio standing exactly at its cost", () => {
  /**
   * There are three states and the card had two sentences (#559). `unrealizedPnl > 0` is up, and
   * everything else took the loss sentence in the expense ink — so a position entered at its
   * purchase price, which is what EVERY new holding looks like until its first update, was
   * announced as a loss of €0.
   *
   * The comment above that comparison shows it was a deliberate correction: `>= 0` had printed the
   * gain sentence over "+0,0%", a green "you are up" about a position that has not moved. The
   * diagnosis was right and the repair moved the fault to the other side, because the third state
   * did not exist to move it to.
   */
  it("says neither gain nor loss, and takes neither ink", () => {
    investments.current = [
      holding({ name: "Just entered", current_value: 1000, cost_basis: 1000 }),
    ];
    render(<InvestmentsWidget period={NO_PERIOD} />);

    expect(screen.getByText(/equal to the purchase price/i)).toBeInTheDocument();
    expect(screen.queryByText(/unrealized loss/i)).toBeNull();
    expect(screen.queryByText(/unrealized gain/i)).toBeNull();

    // THE INK IS HALF THE DEFECT and it is asserted separately: a card could carry the right
    // sentence beside a figure still drawn in the colour that means "you lost this".
    const amount = screen.getByText("€0");
    expect(amount.className).not.toContain("text-expense");
    expect(amount.className).not.toContain("text-income");
  });

  it("is decided exactly, on the server's figures in cents (#1850)", () => {
    // 0.1 + 0.2 of value against 0.3 of cost: a float return is 5.5e-17, and was a gain.
    investments.current = [
      holding({ name: "A", current_value: 0.1, cost_basis: 0.1 }),
      holding({ name: "B", current_value: 0.2, cost_basis: 0.2 }),
    ];
    totals.current = {
      ...serve(investments.current),
      value: 0.3,
      priced_value: 0.30000000000000004,
      cost: 0.3,
    };
    render(<InvestmentsWidget period={NO_PERIOD} />);
    expect(screen.getByText(/equal to the purchase price/i)).toBeInTheDocument();
    expect(screen.queryByText("−€0")).toBeNull();
  });

  it("still calls a real loss a loss", () => {
    // The branch must not swallow the case it was added beside — the same half the transfer colour
    // test keeps on the phone.
    investments.current = [holding({ name: "Down", current_value: 800, cost_basis: 1000 })];
    render(<InvestmentsWidget period={NO_PERIOD} />);
    expect(screen.getByText(/unrealized loss/i)).toBeInTheDocument();
    expect(screen.getByText("−€200").className).toContain("text-expense");
  });
});

describe("the class bars", () => {
  it("are shares of their own sum, whatever the headline says (#177, #1346)", () => {
    investments.current = [
      holding({ name: "Fund", kind: "etf", current_value: 1000 }),
      holding({ name: "Stock", kind: "stock", current_value: 1000 }),
    ];
    // The server's headline differs from the list's fold — a transient FX or query difference.
    summary.current = { investments_total: 4000 };
    render(<InvestmentsWidget period={NO_PERIOD} />);
    expect(screen.getAllByText(/^50\s*%$/)).toHaveLength(2);
    expect(screen.queryByText(/^25\s*%$/)).toBeNull();
  });

  it("names the other kind as another investment, not a bare Other (#2128)", () => {
    investments.current = [
      holding({ name: "Gold", kind: "other", current_value: 1000 }),
      holding({ name: "Stock", kind: "stock", current_value: 1000 }),
    ];
    render(<InvestmentsWidget period={NO_PERIOD} />);
    expect(screen.getByText("Other investment")).toBeInTheDocument();
    expect(screen.queryByText("Other")).toBeNull();
  });
});

describe("where the value comes from", () => {
  it("names the reader's own values, not share prices nothing fetches (#1590)", () => {
    // No price is fetched for a holding: each counts at the value entered or imported for it.
    investments.current = [holding({ name: "Priced", current_value: 1200, cost_basis: 1000 })];
    render(<InvestmentsWidget period={NO_PERIOD} />);
    expect(screen.getByRole("button", { name: "your own values" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "share prices" })).toBeNull();
  });
});

describe("a holding whose value is no number (#1850)", () => {
  it("withholds the total and its class rather than adding up the others", () => {
    investments.current = [
      holding({ name: "Readable", current_value: 1000 }),
      holding({ name: "Unreadable", current_value: null }),
    ];
    const { container } = render(<InvestmentsWidget period={NO_PERIOD} />);
    expect(container.textContent).not.toMatch(/1[,.]000/);
  });
});

describe("the server's totals (#1850)", () => {
  it("prints a dollar holding's value in the base, though the browser holds no rate", () => {
    investments.current = [holding({ name: "S&P", currency: "USD", current_value: 1100 })];
    totals.current = {
      base_currency: "EUR",
      holding_count: 1,
      value: 1012.34,
      priced_value: 0,
      cost: 0,
      kinds: [{ kind: "etf", holding_count: 1, value: 1012.34, priced_value: 0, cost: 0 }],
      unconvertible_currencies: [],
    };
    render(<InvestmentsWidget period={NO_PERIOD} />);
    // The headline and the class row, both the server's figure.
    expect(screen.getAllByText("€1,012")).toHaveLength(2);
  });

  it("names the currency the server could not convert, beside the dash", () => {
    investments.current = [holding({ name: "Swiss", currency: "CHF", current_value: 900 })];
    totals.current = {
      base_currency: "EUR",
      holding_count: 1,
      value: null,
      priced_value: null,
      cost: null,
      kinds: [{ kind: "etf", holding_count: 1, value: null, priced_value: null, cost: null }],
      unconvertible_currencies: ["CHF"],
    };
    const { container } = render(<InvestmentsWidget period={NO_PERIOD} />);
    expect(screen.getByText(/Rate for CHF unknown/)).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/900/);
  });

  it("gives a withheld class the dash for its share, never 0% (#2004)", () => {
    // A share of a total nobody knows is not known either: the row said "0%" beside its dash,
    // which reads as a class that holds nothing.
    investments.current = [holding({ name: "Swiss", currency: "CHF", current_value: 900 })];
    totals.current = {
      base_currency: "EUR",
      holding_count: 1,
      value: null,
      priced_value: null,
      cost: null,
      kinds: [{ kind: "etf", holding_count: 1, value: null, priced_value: null, cost: null }],
      unconvertible_currencies: ["CHF"],
    };
    render(<InvestmentsWidget period={NO_PERIOD} />);
    const row = screen.getByText("ETF").parentElement!;
    expect(row.textContent).not.toMatch(/%/);
    expect(row.textContent).toContain("—");
  });
});
