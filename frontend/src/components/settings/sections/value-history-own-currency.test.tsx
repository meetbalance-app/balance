/**
 * A VALUE HISTORY IN THE ITEM'S OWN CURRENCY (#2144). Each dated value of an asset or a holding is
 * stored in that item's currency, as the read line above it prints it; the history under it passed
 * no currency, so the formatter fell back to the installation's base and a Swiss account of 1,500
 * francs in a euro installation read "€1,500" in its history.
 *
 * SCOPED TO THE HISTORY LIST: the read line already prints the item's currency on the old code, so
 * an unscoped "CHF" is found there and proves nothing about the rows under it.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import type {
  Investment,
  InvestmentSnapshot,
  ManualAsset,
  ManualAssetValuation,
} from "@/lib/types";

const data = {
  assets: [] as ManualAsset[],
  valuations: [] as ManualAssetValuation[],
  investments: [] as Investment[],
  snapshots: [] as InvestmentSnapshot[],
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

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: { EUR: 1, CHF: 1.05 }, missing: [], isPending: false }),
}));

vi.mock("@/hooks/queries/dashboard", () => ({
  useDashboardSummary: () => ({ data: undefined }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useManualAssets: () => ({ data: data.assets, isLoading: false, isError: false }),
    useAssetValuations: () => ({ data: data.valuations, isLoading: false }),
    useInvestments: () => ({ data: data.investments, isLoading: false, isError: false }),
    useInvestmentSnapshots: () => ({ data: data.snapshots, isLoading: false }),
  };
});

import { AssetsTopicSection } from "./assets-and-investments";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({
    "/api/v1/dashboard/summary": NO_ANSWER,
    "/api/v1/preferences/investments.first-value-notice": NO_ANSWER,
  }),
);

beforeEach(() => {
  data.assets = [];
  data.valuations = [];
  data.investments = [];
  data.snapshots = [];
});

/** Opens the one row and its Value history, and returns the dated rows under it. */
function openHistory(name: RegExp): HTMLElement {
  render(<AssetsTopicSection />);
  fireEvent.click(screen.getByRole("button", { name }));
  fireEvent.click(screen.getByRole("button", { name: "Value history" }));
  return document.querySelector<HTMLElement>("[data-value-history]")!;
}

describe("a value history in the item's own currency", () => {
  it("prints an asset's dated values and their difference in its currency", () => {
    data.assets = [
      {
        id: "a-account",
        name: "Swiss account",
        kind: "cash",
        base_currency: "EUR",
        current_value: 1500,
        value_base: 1575,
        currency: "CHF",
        notes: null,
        is_active: true,
        is_liability: false,
        last_valued: "2026-06-01",
        latest_as_of: "2026-06-01",
      },
    ];
    data.valuations = [
      { id: "v2", asset_id: "a-account", as_of: "2026-06-01", value: 1500, source: "manual" },
      { id: "v1", asset_id: "a-account", as_of: "2026-03-01", value: 1200, source: "manual" },
    ];
    const history = openHistory(/Swiss account/);

    expect(history.textContent).toMatch(/CHF\s1,500/);
    expect(history.textContent).toMatch(/\+CHF\s300/);
    expect(history.textContent).toMatch(/CHF\s1,200/);
    expect(history.textContent).not.toContain("€");
  });

  it("prints a holding's snapshots and their difference in its currency", () => {
    data.investments = [
      {
        id: "inv_swiss",
        name: "Swiss fund",
        kind: "etf",
        base_currency: "EUR",
        current_value: 12500,
        cost_basis: null,
        currency: "CHF",
        is_active: true,
        quantity: null,
        ticker_symbol: null,
        isin: null,
        last_valued: null,
      } as unknown as Investment,
    ];
    data.snapshots = [
      {
        id: "s2",
        investment_id: "inv_swiss",
        snapshot_date: "2026-06-19",
        value: 12500,
        source: "manual",
      },
      {
        id: "s1",
        investment_id: "inv_swiss",
        snapshot_date: "2026-03-01",
        value: 9000,
        source: "manual",
      },
    ];
    const history = openHistory(/Swiss fund/);

    expect(history.textContent).toMatch(/CHF\s12,500/);
    expect(history.textContent).toMatch(/\+CHF\s3,500/);
    expect(history.textContent).toMatch(/CHF\s9,000/);
    expect(history.textContent).not.toContain("€");
  });
});
