/**
 * ONE SECTION FOR EVERYTHING YOU OWN AND OWE (#1820, reopened by the owner on 1 October 2026).
 *
 * Investments left the menu on 30 September, but the page it moved to still carried two sections
 * under each other — the assets with their Add, their figure and their bar, and the investments
 * with theirs — so the page had two of everything and neither figure was the whole. The owner:
 * one list with every item, one Add with the kind as the choice, one total and one distribution.
 *
 * Rendered through the real topic page, because "one" is a property of the page: the band, the
 * Add it carries and the figure beside it are the chrome's, and a section rendered alone has none.
 * The rates go through the real `useFxReady` on a mocked rate query, so an item whose currency has
 * no rate is missing because its own currency is, not because a mock said so for every list.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { setInstallationRegion } from "@/lib/installation-region";
import { NOT_MEASURED, formatEur } from "@/lib/utils";
import type { Investment, InvestmentKind, ManualAsset, ManualAssetKind } from "@/lib/types";
import { assetSummary, investmentSummary, withValueBase } from "@/test/held-totals";

const LIABILITY: ManualAssetKind[] = ["mortgage", "loan", "credit", "other_liability"];

function asset(
  name: string,
  kind: ManualAssetKind,
  value: number | null,
  currency = "EUR",
  latestAsOf: string | null = null,
): ManualAsset {
  return {
    id: `a-${name}`,
    name,
    kind,
    base_currency: "EUR",
    current_value: value,
    value_base: null,
    currency,
    notes: null,
    is_active: true,
    is_liability: LIABILITY.includes(kind),
    last_valued: null,
    latest_as_of: latestAsOf,
  };
}

function holding(
  name: string,
  kind: InvestmentKind,
  value: number,
  currency = "EUR",
  lastValued: string | null = null,
): Investment {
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
    last_valued: lastValued,
  } as Investment;
}

const data = {
  assets: [] as ManualAsset[],
  investments: [] as Investment[],
  rates: {} as Record<string, number>,
  /** The rates the SERVER converts at, where they differ from the browser's (#1850). */
  serverRates: undefined as Record<string, number> | undefined,
};
const { createAsset, createInvestment } = vi.hoisted(() => ({
  createAsset: vi.fn(),
  createInvestment: vi.fn(),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    // The server converts since #1850: each item's `value_base` and the two summaries.
    useManualAssets: () => ({
      data: withValueBase(data.assets, data.serverRates ?? data.rates),
      isLoading: false,
    }),
    useInvestments: () => ({
      data: withValueBase(data.investments, data.serverRates ?? data.rates),
      isLoading: false,
    }),
    useManualAssetSummary: () => ({
      data: assetSummary(data.assets, data.serverRates ?? data.rates),
    }),
    useInvestmentSummary: () => ({
      data: investmentSummary(data.investments, data.serverRates ?? data.rates),
    }),
    useAssetValuations: () => ({ data: [], isLoading: false }),
    useInvestmentSnapshots: () => ({ data: [], isLoading: false }),
    useFxRates: () => ({ data: { rates: data.rates }, isLoading: false }),
    useCreateManualAsset: () => ({ mutate: createAsset, isPending: false }),
    useCreateInvestment: () => ({ mutate: createInvestment, isPending: false }),
  };
});

vi.mock("@/hooks/queries/dashboard", () => ({ useDashboardSummary: () => ({ data: undefined }) }));
vi.mock("@/hooks/queries/region", () => ({ useInstallationRegion: () => ({ data: undefined }) }));
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { demo_instance: false } }),
}));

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

import { SettingsTopicPage } from "../settings-topic-page";

/* The topic's section is loaded lazily, as on the running app; the first import of it in a run
   transforms the whole section graph, measured at just over a second — findBy's own default. */
const LAZY = { timeout: 10_000 };

const EURO_REGION = {
  country: "NL",
  timeZone: "Europe/Amsterdam",
  firstWeekday: "mon",
  chosen: false,
  baseCurrency: "EUR",
} as const;

function bands(): HTMLElement[] {
  return Array.from(document.querySelectorAll<HTMLElement>("[data-intro-band]"));
}

/** A date `days` before today, as the API writes it. */
function daysAgo(days: number): string {
  return new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10);
}

beforeEach(() => {
  data.assets = [];
  data.investments = [];
  data.rates = {};
  data.serverRates = undefined;
  createAsset.mockReset();
  createInvestment.mockReset();
});

afterEach(() => {
  setInstallationRegion({ ...EURO_REGION });
});

describe("the one section on Assets & liabilities", () => {
  it("draws one band, one Add, one figure and one bar over everything you own and owe", async () => {
    data.assets = [asset("House", "property", 385000), asset("Mortgage", "mortgage", 300000)];
    data.investments = [holding("World ETF", "etf", 20000), holding("ASML", "stock", 15000)];
    render(<SettingsTopicPage topicId="assets" />);

    const house = await screen.findByRole("button", { name: /House/ }, LAZY);
    const etf = screen.getByRole("button", { name: /World ETF/ });

    // One list: the asset and the holding are rows of the same card.
    expect(house.closest("section")).toBe(etf.closest("section"));
    expect(bands()).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Add" })).toHaveLength(1);
    expect(document.querySelectorAll("[data-allocation-bar]")).toHaveLength(1);

    // The figure is what net worth says for these items: 385,000 + 20,000 + 15,000 − 300,000.
    expect(bands()[0]!.textContent).toContain(formatEur(120000, "sum"));
    const segments = Array.from(document.querySelectorAll("[data-allocation-segment]")).map((el) =>
      el.getAttribute("data-allocation-segment"),
    );
    // The debt stands at the bar's right end, after what is owned (her A12).
    expect(segments).toEqual(["property", "etf", "stock", "owed"]);
  });

  it("offers every kind in one picker, grouped, with real estate once", async () => {
    const user = userEvent.setup();
    render(<SettingsTopicPage topicId="assets" />);

    // An empty page opens its one add form (her answer 9); it carries the only picker there is.
    await screen.findByRole("button", { name: "Create" }, LAZY);
    const pickers = screen.getAllByRole("combobox");
    expect(pickers).toHaveLength(1);
    await user.click(pickers[0]!);

    const names = (group: HTMLElement) =>
      within(group)
        .getAllByRole("option")
        .map((option) => option.textContent);
    // Each heading names what its group holds (her A12 of 5 October 2026).
    expect(names(screen.getByRole("group", { name: "Assets" }))).toEqual([
      "Property",
      "Vehicle",
      "Valuable",
      "Cash",
      "Money owed to me",
      "Other asset",
    ]);
    expect(names(screen.getByRole("group", { name: "Investments" }))).toEqual([
      "Stock",
      "ETF",
      "Fund",
      "Pension",
      "Other investment",
    ]);
    expect(names(screen.getByRole("group", { name: "Debts" }))).toEqual([
      "Mortgage",
      "Loan",
      "Credit",
      "Other liability",
    ]);
    const all = screen.getAllByRole("option").map((option) => option.textContent);
    expect(all).toHaveLength(15);
    expect(all.filter((label) => label === "Property")).toHaveLength(1);
    expect(all).not.toContain("Real estate");
  });

  it("names the three groups in Dutch as what each holds", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    const user = userEvent.setup();
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: "Aanmaken" }, LAZY);
    await user.click(screen.getAllByRole("combobox")[0]!);

    expect(screen.getAllByRole("group")).toHaveLength(3);
    for (const heading of ["Bezittingen", "Beleggingen", "Schulden"])
      expect(screen.getByRole("group", { name: heading })).toBeTruthy();
  });

  it("names a holding of the other kind as another investment, in its row and the legend", async () => {
    data.assets = [asset("House", "property", 385000)];
    data.investments = [holding("Gold", "other", 15000)];
    render(<SettingsTopicPage topicId="assets" />);
    const gold = await screen.findByRole("button", { name: /Gold/ }, LAZY);

    expect(gold.textContent).toContain("Other investment");
    expect(document.querySelector("[data-allocation-bar]")!.textContent).toContain(
      "Other investment 4%",
    );
  });

  it("adds an investment kind as a holding and an asset kind as an asset", async () => {
    const user = userEvent.setup();
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: "Create" }, LAZY);

    await user.click(screen.getByRole("combobox", { name: "Type" }));
    await user.click(screen.getByRole("option", { name: "ETF" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "World ETF" } });
    fireEvent.change(screen.getByLabelText("Value"), { target: { value: "12500" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(createInvestment).toHaveBeenCalledTimes(1);
    expect(createInvestment.mock.calls[0]![0]).toEqual({
      name: "World ETF",
      kind: "etf",
      current_value: 12500,
    });

    await user.click(screen.getByRole("combobox", { name: "Type" }));
    await user.click(screen.getByRole("option", { name: "Mortgage" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Mortgage" } });
    fireEvent.change(screen.getByLabelText("Value"), { target: { value: "300000" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(createAsset).toHaveBeenCalledTimes(1);
    expect(createAsset.mock.calls[0]![0]).toEqual({
      name: "Mortgage",
      kind: "mortgage",
      current_value: 300000,
    });
    expect(createInvestment).toHaveBeenCalledTimes(1);
  });

  it("prints every row and group head as the whole amount, never abbreviated (her A12)", async () => {
    data.assets = [
      asset("House", "property", 385000),
      asset("Cabin", "property", 115000),
      asset("Mortgage", "mortgage", 243500),
    ];
    data.investments = [holding("ASML", "stock", 4850)];
    render(<SettingsTopicPage topicId="assets" />);
    const house = await screen.findByRole("button", { name: /House/ }, LAZY);

    expect(house.textContent).toContain(formatEur(385000, "sum"));
    expect(screen.getByRole("button", { name: /Mortgage/ }).textContent).toContain(
      formatEur(-243500, "sum"),
    );
    expect(screen.getByRole("button", { name: /ASML/ }).textContent).toContain(
      formatEur(4850, "sum"),
    );
    const head = document.querySelector('[data-holding-group="property"] [data-allocation-group]')!;
    expect(head.textContent).toContain(formatEur(500000, "sum"));
    for (const figure of document.querySelectorAll("[data-holding-group] .num"))
      expect(figure.textContent).not.toMatch(/K|M/);
  });

  it("converts each currency into the installation's base before it adds them", async () => {
    // Not a euro installation, so a sum that assumes EUR anywhere comes out wrong.
    setInstallationRegion({
      country: "US",
      timeZone: "America/New_York",
      firstWeekday: "sun",
      chosen: true,
      baseCurrency: "USD",
    });
    data.rates = { EUR: 1.1, GBP: 1.25 };
    data.assets = [asset("House", "property", 300000, "USD"), asset("Loan", "loan", 50000, "GBP")];
    data.investments = [holding("Fund", "fund", 10000, "EUR")];
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: /House/ }, LAZY);

    // 300,000 + 10,000 × 1.1 − 50,000 × 1.25, in dollars.
    expect(bands()).toHaveLength(1);
    expect(bands()[0]!.textContent).toContain(formatEur(248500, "sum", "USD"));
    // Each row keeps its own value and currency.
    expect(screen.getByRole("button", { name: /Fund/ }).textContent).toContain(
      formatEur(10000, "sum", "EUR"),
    );
  });

  it("prints the server's totals, though the browser holds no rate (#1850)", async () => {
    /* The browser's rate table is empty; the server converted the dollar fund once, in the base.
       A total folded here was the dash; every figure on the page is the server's now. */
    data.serverRates = { USD: 0.9 };
    data.assets = [asset("House", "property", 385000), asset("Mortgage", "mortgage", 300000)];
    data.investments = [holding("S&P fund", "fund", 20000, "USD")];
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: /House/ }, LAZY);

    // 385,000 + 20,000 × 0.9 − 300,000.
    expect(bands()[0]!.textContent).toContain(formatEur(103000, "sum"));
    expect(screen.queryByText(/Rate for USD unknown/)).toBeNull();
  });

  it("keeps an item without a rate in the list, and the total says it is incomplete", async () => {
    data.assets = [asset("House", "property", 385000)];
    data.investments = [holding("Swiss fund", "fund", 5000, "CHF")];
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: /House/ }, LAZY);

    // The row stands, at its own value in its own currency.
    expect(screen.getByRole("button", { name: /Swiss fund/ }).textContent).toContain(
      formatEur(5000, "sum", "CHF"),
    );
    // No figure that silently leaves the franc out: the band keeps the counts, and the reason is
    // said once, under the one list.
    expect(bands()).toHaveLength(1);
    expect(bands()[0]!.textContent).not.toContain(formatEur(385000, "sum"));
    expect(bands()[0]!.textContent).toContain("2 assets");
    expect(
      screen.getAllByText("Rate for CHF unknown — this total cannot be converted."),
    ).toHaveLength(1);
    expect(document.querySelector("[data-allocation-bar]")).toBeNull();
  });

  it("withholds the total over a value that is no number, and the row prints the dash (#1850)", async () => {
    data.assets = [asset("House", "property", 385000), asset("Boat", "vehicle", null)];
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: /House/ }, LAZY);

    expect(bands()[0]!.textContent).not.toContain(formatEur(385000, "sum"));
    expect(screen.getByRole("button", { name: /Boat/ }).textContent).toContain(NOT_MEASURED);
  });

  it("counts what is behind over the one list, assets and holdings alike", async () => {
    data.assets = [
      asset("House", "property", 385000, "EUR", daysAgo(800)),
      asset("Car", "vehicle", 20000, "EUR", daysAgo(10)),
    ];
    data.investments = [holding("World ETF", "etf", 20000, "EUR", daysAgo(240))];
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: /House/ }, LAZY);

    expect(screen.getAllByText(/of 3 items are behind/)).toHaveLength(1);
    expect(screen.getByText("2 of 3 items are behind")).toBeInTheDocument();
    expect(screen.queryByText(/holdings? (is|are) behind/)).toBeNull();
  });

  it("puts a holding entered as real estate with the property, so real estate stands once", async () => {
    data.assets = [asset("House", "property", 385000), asset("Mortgage", "mortgage", 300000)];
    data.investments = [holding("Holiday flat", "real_estate", 100000)];
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: /House/ }, LAZY);

    const segments = Array.from(document.querySelectorAll("[data-allocation-segment]")).map((el) =>
      el.getAttribute("data-allocation-segment"),
    );
    expect(segments).toEqual(["property", "owed"]);
    const property = document.querySelector('[data-holding-group="property"]')!;
    expect(
      within(property as HTMLElement).getByRole("button", { name: /Holiday flat/ }),
    ).toBeTruthy();
  });
});
