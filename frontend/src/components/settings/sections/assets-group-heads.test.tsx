import { renderWithI18n as render } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import { formatEur } from "@/lib/utils";
import type {
  Investment,
  InvestmentKind,
  InvestmentSummary,
  ManualAsset,
  ManualAssetKind,
  ManualAssetSummary,
} from "@/lib/types";

/**
 * A GROUP HEAD IS THE SERVER'S LINE FOR ITS KIND (#1919, V8). The head added the rows' `value_base`,
 * each row converted on its own, under a figure in which each currency's total is converted once:
 * at 0.9 euros a dollar, 11.11 and 0.55 dollars are 10.00 and 0.50 euros, a head of 10.50 that a
 * row prints as € 11, while their 11.66 dollars are 10.49, € 10. The summaries spread each total
 * over its kinds, and the head reads that.
 */

function asset(name: string, kind: ManualAssetKind, value: number, currency = "EUR"): ManualAsset {
  return {
    id: `a-${name}`,
    name,
    kind,
    current_value: value,
    currency,
    is_active: true,
    is_liability: kind === "mortgage" || kind === "loan",
    latest_as_of: null,
  } as ManualAsset;
}

function holding(name: string, kind: InvestmentKind, value: number, currency = "EUR"): Investment {
  return {
    id: `i-${name}`,
    name,
    kind,
    current_value: value,
    cost_basis: null,
    currency,
    is_active: true,
    quantity: null,
    ticker_symbol: null,
    isin: null,
    last_valued: null,
  } as Investment;
}

const data = {
  assets: [] as ManualAsset[],
  investments: [] as Investment[],
  assetTotals: undefined as ManualAssetSummary | undefined,
  holdingTotals: undefined as InvestmentSummary | undefined,
  // A summary the test leaves undefined is still loading, or its read failed when this is set.
  summaryFailed: false,
};

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

vi.mock("@/hooks/queries/dashboard", () => ({
  useDashboardSummary: () => ({ data: undefined }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    // Each row converted on its own at 0.9 euros a dollar, as `value_base` comes from the server.
    useManualAssets: () => ({
      data: withValueBase(data.assets, { USD: 0.9 }),
      isLoading: false,
      isError: false,
    }),
    useInvestments: () => ({
      data: withValueBase(data.investments, { USD: 0.9 }),
      isLoading: false,
      isError: false,
    }),
    useManualAssetSummary: () => ({
      data: data.assetTotals,
      isError: data.summaryFailed,
      refetch: vi.fn(),
    }),
    useInvestmentSummary: () => ({
      data: data.holdingTotals,
      isError: data.summaryFailed,
      refetch: vi.fn(),
    }),
  };
});

import { withValueBase } from "@/test/held-totals";
import { AssetsTopicSection } from "./assets-and-investments";

/** The amount a group's head prints: its second cell, empty when the head carries none. */
function head(kind: string): string {
  const group = document.querySelector(`[data-holding-group="${kind}"]`);
  expect(group).not.toBeNull();
  return group!.querySelector("[data-allocation-group]")!.lastElementChild!.textContent ?? "";
}

const NO_HOLDINGS: InvestmentSummary = {
  base_currency: "EUR",
  holding_count: 0,
  value: 0,
  priced_value: 0,
  cost: 0,
  kinds: [],
  unconvertible_currencies: [],
};

describe("a group head on Assets & liabilities (#1919)", () => {
  it("prints its kind's share of the total, so the heads add up to the figure", () => {
    data.assets = [
      asset("Ring", "valuable", 11.11, "USD"),
      asset("Watch", "valuable", 0.55, "USD"),
      asset("Savings", "cash", 1),
      asset("Loan", "loan", 0.5),
    ];
    data.investments = [];
    data.assetTotals = {
      base_currency: "EUR",
      total_assets: 11.49,
      total_liabilities: 0.5,
      net: 10.99,
      asset_count: 3,
      liability_count: 1,
      unconvertible_currencies: [],
      kinds: [
        { kind: "cash", count: 1, value: 1 },
        { kind: "loan", count: 1, value: 0.5 },
        { kind: "valuable", count: 2, value: 10.49 },
      ],
    };
    data.holdingTotals = NO_HOLDINGS;
    render(<AssetsTopicSection />);

    expect(formatEur(10.49, "sum", "EUR")).not.toBe(formatEur(10.5, "sum", "EUR"));
    expect(head("valuable")).toBe(formatEur(10.49, "sum", "EUR"));
    expect(head("cash")).toBe(formatEur(1, "sum", "EUR"));
    // A debt's head carries the minus its rows carry (#2150).
    expect(head("loan")).toBe(formatEur(-0.5, "sum", "EUR"));
  });

  it("adds the holdings entered as real estate to the property head, at the server's figure", () => {
    data.assets = [
      asset("House", "property", 1000),
      asset("Car", "vehicle", 500),
      asset("Bike", "vehicle", 100),
    ];
    data.investments = [holding("Flat", "real_estate", 0.55, "USD")];
    data.assetTotals = {
      base_currency: "EUR",
      total_assets: 1600,
      total_liabilities: 0,
      net: 1600,
      asset_count: 3,
      liability_count: 0,
      unconvertible_currencies: [],
      kinds: [
        { kind: "property", count: 1, value: 1000 },
        { kind: "vehicle", count: 2, value: 600 },
      ],
    };
    // The holdings' line at 0.49, where the row converted on its own says 0.50.
    data.holdingTotals = {
      ...NO_HOLDINGS,
      holding_count: 1,
      value: 0.49,
      kinds: [{ kind: "real_estate", holding_count: 1, value: 0.49, priced_value: 0, cost: 0 }],
    };
    render(<AssetsTopicSection />);

    expect(formatEur(1000.49, "sum", "EUR")).not.toBe(formatEur(1000.5, "sum", "EUR"));
    expect(head("property")).toBe(formatEur(1000.49, "sum", "EUR"));
    expect(head("vehicle")).toBe(formatEur(600, "sum", "EUR"));
  });

  /* ONE SIGN FOR ONE DEBT (#2150, item 8). The rows under a debt head print their amount with
     the minus (`−€ 243,500`) and the head printed the same money without it, so a group carried
     two signs and the heads did not visibly add up to the figure. */
  it("prints a debt head with the minus its rows carry", () => {
    data.assets = [
      asset("House", "property", 300_000),
      asset("Flat", "property", 200_000),
      asset("Bank", "mortgage", 243_500),
      asset("Family", "mortgage", 10_000),
    ];
    data.investments = [];
    data.assetTotals = {
      base_currency: "EUR",
      total_assets: 500_000,
      total_liabilities: 253_500,
      net: 246_500,
      asset_count: 2,
      liability_count: 2,
      unconvertible_currencies: [],
      kinds: [
        { kind: "property", count: 2, value: 500_000 },
        { kind: "mortgage", count: 2, value: 253_500 },
      ],
    };
    data.holdingTotals = NO_HOLDINGS;
    data.summaryFailed = false;
    render(<AssetsTopicSection />);

    const rows = document.querySelector('[data-holding-group="mortgage"]')!.textContent ?? "";
    expect(rows).toContain(formatEur(-243_500, "sum", "EUR"));
    expect(head("mortgage")).toBe(formatEur(-253_500, "sum", "EUR"));
    expect(head("mortgage").codePointAt(0)).toBe(0x2212);
    expect(head("property")).toBe(formatEur(500_000, "sum", "EUR"));
  });

  it("prints no amount on a head whose kind the summary withholds", () => {
    data.assets = [
      asset("Ring", "valuable", 11.11, "USD"),
      asset("Watch", "valuable", 0.55, "USD"),
      asset("Savings", "cash", 1),
    ];
    data.investments = [];
    data.assetTotals = {
      base_currency: "EUR",
      total_assets: null,
      total_liabilities: null,
      net: null,
      asset_count: 3,
      liability_count: 0,
      unconvertible_currencies: [],
      kinds: [
        { kind: "cash", count: 1, value: null },
        { kind: "valuable", count: 2, value: null },
      ],
    };
    data.holdingTotals = NO_HOLDINGS;
    render(<AssetsTopicSection />);

    expect(head("valuable")).toBe("");
    expect(head("cash")).toBe("");
  });

  it("prints no amount on any head while a rate is missing, the holdings' heads included", () => {
    data.assets = [asset("Chalet", "property", 500, "CHF"), asset("Car", "vehicle", 500)];
    data.investments = [
      holding("Index", "stock", 100),
      holding("World", "stock", 200),
      holding("Bonds", "fund", 50),
    ];
    data.assetTotals = {
      base_currency: "EUR",
      total_assets: null,
      total_liabilities: null,
      net: null,
      asset_count: 2,
      liability_count: 0,
      unconvertible_currencies: ["CHF"],
      kinds: [
        { kind: "property", count: 1, value: null },
        { kind: "vehicle", count: 1, value: null },
      ],
    };
    // The holdings' own summary converts: only the figure says their heads are part of a whole.
    data.holdingTotals = {
      ...NO_HOLDINGS,
      holding_count: 3,
      value: 350,
      kinds: [
        { kind: "stock", holding_count: 2, value: 300, priced_value: 0, cost: 0 },
        { kind: "fund", holding_count: 1, value: 50, priced_value: 0, cost: 0 },
      ],
    };
    data.summaryFailed = false;
    render(<AssetsTopicSection />);

    expect(head("stock")).toBe("");
    expect(head("fund")).toBe("");
    expect(head("vehicle")).toBe("");
  });

  it.each([
    ["the holdings' summary is still loading", "holdings", false],
    ["the holdings' summary failed", "holdings", true],
    ["the assets' summary is still loading", "assets", false],
    ["the assets' summary failed", "assets", true],
  ] as const)("prints no amount on any head while %s", (_, out, failed) => {
    data.assets = [
      asset("House", "property", 1000),
      asset("Car", "vehicle", 500),
      asset("Bike", "vehicle", 100),
    ];
    data.investments = [holding("Flat", "real_estate", 200000)];
    data.assetTotals =
      out === "assets"
        ? undefined
        : {
            base_currency: "EUR",
            total_assets: 1600,
            total_liabilities: 0,
            net: 1600,
            asset_count: 3,
            liability_count: 0,
            unconvertible_currencies: [],
            kinds: [
              { kind: "property", count: 1, value: 1000 },
              { kind: "vehicle", count: 2, value: 600 },
            ],
          };
    data.holdingTotals =
      out === "holdings"
        ? undefined
        : {
            ...NO_HOLDINGS,
            holding_count: 1,
            value: 200000,
            kinds: [
              { kind: "real_estate", holding_count: 1, value: 200000, priced_value: 0, cost: 0 },
            ],
          };
    data.summaryFailed = failed;
    render(<AssetsTopicSection />);

    // The property head holds the house AND the flat: one summary's half is not its kind.
    expect(head("property")).toBe("");
    expect(head("vehicle")).toBe("");
  });
});
