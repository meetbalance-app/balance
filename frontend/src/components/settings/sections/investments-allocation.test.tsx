import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import type { Investment, InvestmentKind } from "@/lib/types";
import { formatEur } from "@/lib/utils";

/**
 * HER PANEL 35b OF 19 SEPTEMBER 2026 on the investments topic: the division by kind as one bar
 * under the head band, and the list in groups per kind — the groups only when there are more
 * holdings than kinds (35b), the bar alone when there are as many kinds as holdings (35e), and
 * neither for one kind.
 *
 * WRITTEN AGAINST THE APPLIED HUNKS of APPLY-35b-beleggingen-balk.py and staged with them; on the
 * tree before the script ran, every case here is red — measured on the preview copy in the
 * session that wrote it.
 */

function holding(
  id: string,
  kind: InvestmentKind,
  value: number,
  isin: string | null = null,
): Investment {
  return {
    id,
    name: id,
    kind,
    current_value: value,
    cost_basis: null,
    currency: "EUR",
    is_active: true,
    quantity: null,
    ticker_symbol: null,
    isin,
    last_valued: null,
  } as Investment;
}

const holdings = { current: [] as Investment[] };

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

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useInvestments: () => ({
      data: withValueBase(holdings.current, {}),
      isLoading: false,
      isError: false,
    }),
    // The one list's other half, answered and empty: the bar waits for both reads (#1820).
    useManualAssets: () => ({ data: [], isLoading: false, isError: false }),
    useInvestmentSnapshots: () => ({ data: [], isLoading: false }),
    // The server's totals in the base (#1850).
    useManualAssetSummary: () => ({ data: assetSummary([], {}) }),
    useInvestmentSummary: () => ({ data: investmentSummary(holdings.current, {}) }),
  };
});

import { assetSummary, investmentSummary, withValueBase } from "@/test/held-totals";
import { AssetsTopicSection } from "./assets-and-investments";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/dashboard/summary": NO_ANSWER }));

describe("the investments list under her 35b", () => {
  it("draws the bar and the groups when there are more holdings than kinds — 35b", () => {
    holdings.current = [
      holding("itBuilding", "stock", 100000),
      holding("ASML", "stock", 12900, "NL0010273215"),
      holding("Pension ABP", "fund", 28400, "IE00B3RBWM25"),
      holding("Northern Trust", "fund", 9800),
      holding("Vanguard", "etf", 15680),
      holding("iShares", "etf", 14220),
      holding("Bonds NL", "other", 11500),
      holding("Home", "real_estate", 7160),
    ];
    render(<AssetsTopicSection />);
    const bar = document.querySelector("[data-allocation-bar]")!;
    expect(bar).not.toBeNull();
    // Five kinds: four on the ladder, the fifth on the neutral with its own name — no fold. A
    // holding entered as real estate counts as Property on this page since #1820: real estate
    // stands once, and the asset kind is the one that names it.
    const segments = Array.from(bar.querySelectorAll("[data-allocation-segment]")).map((el) =>
      el.getAttribute("data-allocation-segment"),
    );
    expect(segments).toEqual(["stock", "fund", "etf", "other", "property"]);
    expect(bar.textContent).toContain("Stock 57%");
    expect(bar.textContent).toContain("Property 4%");
    // Groups, largest first, with the group's total and no kind word left in the rows.
    const groups = Array.from(document.querySelectorAll("[data-holding-group]")).map((el) =>
      el.getAttribute("data-holding-group"),
    );
    expect(groups).toEqual(["stock", "fund", "etf", "other", "property"]);
    const stockGroup = document.querySelector('[data-holding-group="stock"]')!;
    expect(stockGroup.querySelector("[data-allocation-group]")!.textContent).toContain("Stock");
    // The head prints the whole amount, as the rows do: nothing in this list is abbreviated (A12).
    expect(stockGroup.querySelector("[data-allocation-group]")!.textContent).toContain(
      formatEur(112900, "sum"),
    );
    // The row keeps the identifier and drops the kind word.
    const asml = screen.getByRole("button", { name: /ASML/ });
    expect(asml.textContent).toContain("NL0010273215");
    expect(asml.textContent).not.toContain("Stock");
  });

  it("draws the bar but no groups when there are as many kinds as holdings — 35e", () => {
    holdings.current = [
      holding("itBuilding", "stock", 100000),
      holding("Pension ABP", "fund", 28400, "IE00B3RBWM25"),
      holding("Vanguard", "etf", 15680, "IE00B3RBWM25"),
    ];
    render(<AssetsTopicSection />);
    expect(document.querySelector("[data-allocation-bar]")).not.toBeNull();
    expect(document.querySelector("[data-allocation-bar]")!.textContent).toContain("Stock 69%");
    expect(document.querySelector("[data-holding-group]")).toBeNull();
    // The flat list keeps the kind word in the row.
    expect(screen.getByRole("button", { name: /Pension ABP/ }).textContent).toContain("Fund");
  });

  it("draws neither for one kind — a bar of 100% says nothing", () => {
    holdings.current = [holding("A", "stock", 100), holding("B", "stock", 50)];
    render(<AssetsTopicSection />);
    expect(document.querySelector("[data-allocation-bar]")).toBeNull();
    expect(document.querySelector("[data-holding-group]")).toBeNull();
  });
});
