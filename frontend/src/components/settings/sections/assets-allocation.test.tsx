import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { ManualAsset, ManualAssetKind } from "@/lib/types";

/**
 * HER 35b, STEP 4, ON ASSETS & LIABILITIES: the same bar and the same rule as Investments, with
 * the asset kind as the kind and the gross as the whole — a mortgage is a segment beside the
 * house, by magnitude. Groups only when they group.
 *
 * WRITTEN AGAINST THE APPLIED HUNKS of APPLY-35b-bezittingen-balk.py and staged with them.
 */

function asset(id: string, kind: ManualAssetKind, value: number): ManualAsset {
  return {
    id,
    name: id,
    kind,
    current_value: value,
    currency: "EUR",
    is_active: true,
    is_liability:
      kind === "mortgage" || kind === "loan" || kind === "credit" || kind === "other_liability",
    latest_as_of: null,
  } as ManualAsset;
}

const items = { current: [] as ManualAsset[] };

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
      data: withValueBase(items.current, {}),
      isLoading: false,
      isError: false,
    }),
    // The one list's other half, answered and empty: the bar waits for both reads (#1820).
    useInvestments: () => ({ data: [], isLoading: false, isError: false }),
    // The server's totals in the base (#1850).
    useManualAssetSummary: () => ({ data: assetSummary(items.current, {}) }),
    useInvestmentSummary: () => ({ data: investmentSummary([], {}) }),
  };
});

import { assetSummary, investmentSummary, withValueBase } from "@/test/held-totals";
import { AssetsTopicSection } from "./assets-and-investments";

describe("the assets list under her 35b", () => {
  it("draws the bar over the gross and groups by kind when there are more items than kinds", () => {
    items.current = [
      asset("House", "property", 385000),
      asset("Cabin", "property", 115000),
      asset("Mortgage", "mortgage", 300000),
      asset("Car", "vehicle", 20000),
    ];
    render(<AssetsTopicSection />);
    const bar = document.querySelector("[data-allocation-bar]")!;
    expect(bar).not.toBeNull();
    // 820k gross: property 500k = 61%, mortgage 300k = 37%, vehicle 20k = 2%.
    expect(bar.textContent).toContain("61%");
    expect(bar.textContent).toContain("37%");
    const groups = Array.from(document.querySelectorAll("[data-holding-group]")).map((el) =>
      el.getAttribute("data-holding-group"),
    );
    // The debts come last, as in the bar (her A12), whatever their size.
    expect(groups).toEqual(["property", "vehicle", "mortgage"]);
    const cabin = screen.getByRole("button", { name: /Cabin/ });
    expect(cabin.textContent).not.toMatch(/Property/);
  });

  it("draws the debts in clay: one Debts segment, each debt group's head and its rows' share", () => {
    items.current = [
      asset("House", "property", 385000),
      asset("Cabin", "property", 115000),
      asset("Mortgage", "mortgage", 300000),
      asset("Car loan", "loan", 20000),
      asset("Car", "vehicle", 20000),
    ];
    render(<AssetsTopicSection />);
    const clay = (el: Element | null) => el?.className.includes("bg-expense");
    const square = (selector: string) => document.querySelector(`${selector} [aria-hidden]`);

    // One clay segment for both debts, named as the picker names the group; the list names kinds.
    const segments = document.querySelectorAll("[data-allocation-segment]");
    expect(Array.from(segments, (el) => el.getAttribute("data-allocation-segment"))).toEqual([
      "property",
      "vehicle",
      "owed",
    ]);
    // 840k gross: the debts are 320k, 38%.
    expect(document.querySelector('[data-allocation-legend="owed"]')!.textContent).toBe(
      "Debts 38%",
    );
    expect(clay(square('[data-allocation-legend="owed"]'))).toBe(true);
    expect(clay(square('[data-holding-group="mortgage"] [data-allocation-group]'))).toBe(true);
    expect(clay(square('[data-holding-group="loan"] [data-allocation-group]'))).toBe(true);
    expect(clay(square('[data-holding-group="property"] [data-allocation-group]'))).toBe(false);
    const fill = (name: RegExp) =>
      screen.getByRole("button", { name }).querySelector("[data-share-fill]");
    expect(clay(fill(/Mortgage/))).toBe(true);
    expect(clay(fill(/House/))).toBe(false);
    // The amount stays ink, with its minus: the sign says which way, the colour is the bar's.
    expect(screen.getByRole("button", { name: /Mortgage/ }).textContent).toContain("−");
  });

  it("puts the debts last in a flat list, the largest debt first", () => {
    items.current = [
      asset("Loan", "loan", 9400),
      asset("House", "property", 385000),
      asset("Mortgage", "mortgage", 243500),
      asset("Car", "vehicle", 11200),
    ];
    render(<AssetsTopicSection />);
    expect(document.querySelector("[data-holding-group]")).toBeNull();
    const rows = screen
      .getAllByRole("button")
      .map((button) => button.textContent ?? "")
      .map((text) => /^(House|Car|Mortgage|Loan)/.exec(text)?.[1])
      .filter(Boolean);
    expect(rows).toEqual(["House", "Car", "Mortgage", "Loan"]);
  });

  it("puts the debt groups last, the largest first among themselves", () => {
    items.current = [
      asset("Loan", "loan", 9400),
      asset("Student loan", "loan", 2000),
      asset("House", "property", 385000),
      asset("Mortgage", "mortgage", 243500),
      asset("Car", "vehicle", 11200),
    ];
    render(<AssetsTopicSection />);
    const groups = Array.from(document.querySelectorAll("[data-holding-group]")).map((el) =>
      el.getAttribute("data-holding-group"),
    );
    expect(groups).toEqual(["property", "vehicle", "mortgage", "loan"]);
  });

  it("draws the bar alone with one item per kind, and nothing for one kind", () => {
    items.current = [asset("House", "property", 385000), asset("Mortgage", "mortgage", 300000)];
    const { unmount } = render(<AssetsTopicSection />);
    expect(document.querySelector("[data-allocation-bar]")).not.toBeNull();
    expect(document.querySelector("[data-holding-group]")).toBeNull();
    unmount();
    items.current = [asset("House", "property", 385000), asset("Cabin", "property", 115000)];
    render(<AssetsTopicSection />);
    expect(document.querySelector("[data-allocation-bar]")).toBeNull();
    expect(document.querySelector("[data-holding-group]")).toBeNull();
  });
});
