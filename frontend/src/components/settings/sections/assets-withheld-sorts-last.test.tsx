import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { Investment, ManualAsset, ManualAssetKind } from "@/lib/types";
import { assetSummary, investmentSummary, withValueBase } from "@/test/held-totals";

/**
 * AN ITEM WHOSE VALUE IS WITHHELD SORTS LAST, NOT AS A ZERO (#2150, item 3). The list sorts on the
 * converted amount, largest first, and a withheld one (no rate for its currency) sorted as `?? 0`:
 * among the items really worth nothing, wherever the input happened to put it. Its value is
 * unknown, which is not small, so it stands after every figure on its own side of the list.
 */

const RATES = { USD: 0.9 };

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

const data = { assets: [] as ManualAsset[] };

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
    useManualAssets: () => ({
      data: withValueBase(data.assets, RATES),
      isLoading: false,
      isError: false,
    }),
    useInvestments: () => ({ data: [] as Investment[], isLoading: false, isError: false }),
    useManualAssetSummary: () => ({
      data: assetSummary(data.assets, RATES),
      isError: false,
      refetch: vi.fn(),
    }),
    useInvestmentSummary: () => ({
      data: investmentSummary([], RATES),
      isError: false,
      refetch: vi.fn(),
    }),
  };
});

import { AssetsTopicSection } from "./assets-and-investments";

/** The row names in the order the page draws them. */
function order(...names: string[]): string[] {
  return names
    .map((name) => screen.getByText(name))
    .sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1))
    .map((node) => node.textContent ?? "");
}

describe("the order of the one list beside a withheld value", () => {
  it("puts an item without a rate after one worth zero", () => {
    // Francs nobody has a rate for, listed first so a tie at zero would keep it ahead of Empty.
    data.assets = [
      asset("Chalet", "valuable", 500, "CHF"),
      asset("Empty", "valuable", 0),
      asset("Ring", "valuable", 100),
    ];
    render(<AssetsTopicSection />);

    expect(order("Chalet", "Empty", "Ring")).toEqual(["Ring", "Empty", "Chalet"]);
  });

  it("puts a debt without a rate last among the debts, and the debts after what is owned", () => {
    data.assets = [
      asset("Franc loan", "loan", 900, "CHF"),
      asset("Paid off", "loan", 0),
      asset("Car loan", "loan", 300),
      asset("Savings", "cash", 50),
    ];
    render(<AssetsTopicSection />);

    expect(order("Franc loan", "Paid off", "Car loan", "Savings")).toEqual([
      "Savings",
      "Car loan",
      "Paid off",
      "Franc loan",
    ]);
  });
});
