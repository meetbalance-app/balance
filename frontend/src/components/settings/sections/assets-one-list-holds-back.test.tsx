/**
 * THE ONE LIST SAYS NOTHING ABOUT THE WHOLE UNTIL IT HAS THE WHOLE (#1820, the skeptics' findings
 * on the one-list build of 1 October 2026).
 *
 * The one list on Assets & liabilities is read from two requests — the assets and the holdings —
 * and its figure, its bar and its empty sentence are statements about both. They used to render
 * from whichever list had arrived: an asset list that answered first printed a net figure without
 * the holdings, and a holdings read that failed left a figure that silently did without them. And
 * the ageing block needed every rate to show at all, where the count it answers with is true
 * whatever the rates are doing.
 *
 * Rendered through the real topic page, as `assets-one-list.test.tsx` is: the figure and its counts
 * are the band's, and a section rendered alone has no band.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { setInstallationRegion } from "@/lib/installation-region";
import { formatEur } from "@/lib/utils";
import type { Investment, InvestmentKind, ManualAsset, ManualAssetKind } from "@/lib/types";

const LIABILITY: ManualAssetKind[] = ["mortgage", "loan", "credit", "other_liability"];

function asset(name: string, kind: ManualAssetKind, value: number): ManualAsset {
  return {
    id: `a-${name}`,
    name,
    kind,
    base_currency: "EUR",
    current_value: value,
    value_base: null,
    currency: "EUR",
    notes: null,
    is_active: true,
    is_liability: LIABILITY.includes(kind),
    last_valued: null,
    latest_as_of: null,
  };
}

function holding(
  name: string,
  kind: InvestmentKind,
  value: number,
  currency: string,
  lastValued: string,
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

/** One list read as TanStack hands it over: no data while it is out, `isError` once it failed. */
type Read<T> = { data: T[] | undefined; isError: boolean; refetch: () => void };

const { refetchAssets, refetchInvestments, refetchTotals } = vi.hoisted(() => ({
  refetchAssets: vi.fn(),
  refetchInvestments: vi.fn(),
  refetchTotals: vi.fn(),
}));
const reads = {
  assets: { data: [], isError: false, refetch: refetchAssets } as Read<ManualAsset>,
  investments: { data: [], isError: false, refetch: refetchInvestments } as Read<Investment>,
  rates: {} as Record<string, number>,
  /** The two summaries' read: still out (undefined), failed, or answered. */
  totals: { data: undefined as unknown, isError: false },
};

function asQuery<T>(read: Read<T>) {
  return {
    data: read.data,
    isLoading: read.data === undefined && !read.isError,
    isError: read.isError,
    refetch: read.refetch,
  };
}

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useManualAssets: () => asQuery(reads.assets),
    useInvestments: () => asQuery(reads.investments),
    useManualAssetSummary: () => ({ ...reads.totals, refetch: refetchTotals }),
    useInvestmentSummary: () => ({ ...reads.totals, refetch: refetchTotals }),
    useAssetValuations: () => ({ data: [], isLoading: false }),
    useInvestmentSnapshots: () => ({ data: [], isLoading: false }),
    useFxRates: () => ({ data: { rates: reads.rates }, isLoading: false }),
    useCreateManualAsset: () => ({ mutate: vi.fn(), isPending: false }),
    useCreateInvestment: () => ({ mutate: vi.fn(), isPending: false }),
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

function band(): HTMLElement {
  const all = Array.from(document.querySelectorAll<HTMLElement>("[data-intro-band]"));
  expect(all).toHaveLength(1);
  return all[0]!;
}

/** A date `days` before today, as the API writes it. */
function daysAgo(days: number): string {
  return new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10);
}

beforeEach(() => {
  reads.assets = { data: [], isError: false, refetch: refetchAssets };
  reads.investments = { data: [], isError: false, refetch: refetchInvestments };
  reads.rates = {};
  reads.totals = { data: undefined, isError: false };
  refetchAssets.mockReset();
  refetchInvestments.mockReset();
  refetchTotals.mockReset();
});

afterEach(() => {
  setInstallationRegion({ ...EURO_REGION });
});

describe("the one list on Assets & liabilities, while it does not have the whole", () => {
  it("keeps the ageing count when a rate is missing, and drops only the share", async () => {
    // Eight months is past a holding's six; the franc has no rate, so no share can be worked out.
    reads.investments.data = [
      holding("World ETF", "etf", 20000, "EUR", daysAgo(245)),
      holding("Swiss fund", "fund", 5000, "CHF", daysAgo(10)),
    ];
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: /World ETF/ }, LAZY);

    expect(screen.getByText("1 of 2 items is behind")).toBeInTheDocument();
    expect(screen.queryByText(/% of this list stands at a value/)).toBeNull();
  });

  it("prints no figure, no bar and no empty sentence while the holdings are still out", async () => {
    reads.assets.data = [asset("House", "property", 385000), asset("Mortgage", "mortgage", 300000)];
    reads.investments.data = undefined;
    render(<SettingsTopicPage topicId="assets" />);
    // The rows that are in stand: each one is true on its own.
    await screen.findByRole("button", { name: /House/ }, LAZY);

    // 385,000 − 300,000 would be a net without the holdings in it, said as the whole.
    expect(band().textContent).not.toContain(formatEur(85000, "sum"));
    // Nor a count: "2 assets" would be a count of half the list.
    expect(band().textContent).not.toMatch(/Net |\d+ (items?|assets?|liabilit)/);
    expect(document.querySelector("[data-allocation-bar]")).toBeNull();
    expect(screen.queryByText(/Your assets minus your liabilities come to/)).toBeNull();
    // What the list does say is that it is still coming.
    expect(screen.getByText("Loading...")).toBeInTheDocument();
  });

  it("says nothing is there only once both lists have said so", async () => {
    reads.assets.data = [];
    reads.investments.data = undefined;
    render(<SettingsTopicPage topicId="assets" />);
    // The section's own Add, portalled into the band: the section has rendered.
    await screen.findByRole("button", { name: "Add" }, LAZY);

    expect(screen.queryByText("No assets or liabilities yet")).toBeNull();
    // The empty topic's open form waits for both as well (answer 9).
    expect(screen.queryByRole("button", { name: "Create" })).toBeNull();
    expect(screen.getByText("Loading...")).toBeInTheDocument();
  });

  it("says a read failed instead of a figure without that list", async () => {
    reads.assets.data = [asset("House", "property", 385000)];
    reads.investments = { data: undefined, isError: true, refetch: refetchInvestments };
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: /House/ }, LAZY);

    expect(band().textContent).not.toContain(formatEur(385000, "sum"));
    expect(band().textContent).not.toMatch(/Net |\d+ (items?|assets?|liabilit)/);
    expect(document.querySelector("[data-allocation-bar]")).toBeNull();
    expect(screen.queryByText(/Your assets minus your liabilities come to/)).toBeNull();
    // It says so, in the card's own words for a read that failed, and does not wait for ever.
    expect(screen.getByRole("alert").textContent).toContain("This card could not be updated.");
    expect(screen.queryByText("Loading...")).toBeNull();

    // The retry reads the list that failed, and only that one.
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetchInvestments).toHaveBeenCalledTimes(1);
    expect(refetchAssets).not.toHaveBeenCalled();
  });

  it("says the list is still loading while the server's totals are out (#1850)", async () => {
    reads.assets.data = [asset("House", "property", 385000)];
    reads.investments.data = [];
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: /House/ }, LAZY);

    expect(screen.getByText("Loading...")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says the totals could not be read, and its retry reads them again (#1850)", async () => {
    reads.assets.data = [asset("House", "property", 385000)];
    reads.investments.data = [];
    reads.totals = { data: undefined, isError: true };
    render(<SettingsTopicPage topicId="assets" />);
    await screen.findByRole("button", { name: /House/ }, LAZY);

    expect(band().textContent).not.toContain(formatEur(385000, "sum"));
    expect(screen.getByRole("alert").textContent).toContain("This card could not be updated.");
    expect(screen.queryByText("Loading...")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetchTotals).toHaveBeenCalled();
    expect(refetchAssets).not.toHaveBeenCalled();
    expect(refetchInvestments).not.toHaveBeenCalled();
  });
});
