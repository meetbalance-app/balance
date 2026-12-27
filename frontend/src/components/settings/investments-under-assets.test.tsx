/**
 * INVESTMENTS IS NO MENU ITEM OF ITS OWN ANY MORE (#1820) — the owner, 30 September 2026: its list
 * goes into Assets & liabilities, and real estate stands there once, as Property. On 1 October he
 * reopened it because the page still held two sections; the holdings are rows of its one list now.
 *
 * Each case is a way a reader used to reach the investments list, and each must still arrive:
 * the menu (no item, and nothing lost with it), the search field above the menu, the Assets &
 * liabilities page itself, and an old `#investments` address. Rendered through the real register,
 * sidebar and topic page rather than the sections on their own, because the move is a property of
 * how those three are wired together — a section rendered alone cannot be in the wrong menu.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import type { Investment, ManualAsset } from "@/lib/types";

const ASSETS: ManualAsset[] = [
  {
    id: "a1",
    name: "Family home",
    kind: "property",
    base_currency: "EUR",
    current_value: 385000,
    value_base: null,
    currency: "EUR",
    notes: null,
    is_active: true,
    is_liability: false,
    last_valued: null,
    latest_as_of: null,
  },
];

const HOLDINGS = [
  {
    id: "i1",
    name: "World ETF",
    kind: "etf",
    current_value: 12500,
    cost_basis: null,
    currency: "EUR",
    is_active: true,
    quantity: null,
    ticker_symbol: null,
    isin: null,
    last_valued: null,
  },
] as Investment[];

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useManualAssets: () => ({ data: ASSETS, isLoading: false }),
    useInvestments: () => ({ data: HOLDINGS, isLoading: false }),
    useAssetValuations: () => ({ data: [], isLoading: false }),
    useInvestmentSnapshots: () => ({ data: [], isLoading: false }),
  };
});

vi.mock("@/hooks/queries/dashboard", () => ({ useDashboardSummary: () => ({ data: undefined }) }));
vi.mock("@/hooks/queries/region", () => ({ useInstallationRegion: () => ({ data: undefined }) }));
vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: { EUR: 1 }, missing: [], isPending: false }),
}));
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

import { SettingsSidebar } from "./settings-sidebar";
import { SettingsTopicPage } from "./settings-topic-page";

const group = (id: string) => document.querySelector(`[data-nav-group="${id}"]`) as HTMLElement;

/* The topic's section is loaded lazily, as on the running app, and the first import of it in a
   run transforms both sections: measured at just over a second, findBy's own default. */
const LAZY = { timeout: 10_000 };

afterEach(() => {
  window.history.replaceState({}, "", "/");
});

describe("the menu", () => {
  it("has no Investments item, and What I own keeps the other two", () => {
    render(<SettingsSidebar activeTopicId="assets" query="" />);

    expect(document.querySelector('a[href="/settings/investments"]')).toBeNull();
    const links = within(group("wealth")).getAllByRole("link");
    expect(links.map((a) => a.textContent)).toEqual(["Assets & liabilities", "Crypto wallets"]);
  });

  it.each(["Investments", "ETF", "Pension"])(
    "finds Assets & liabilities when the reader searches for %s",
    (needle) => {
      render(<SettingsSidebar activeTopicId="enable-banking" query={needle} />);

      expect(screen.getByRole("link", { name: "Assets & liabilities" })).toHaveAttribute(
        "href",
        "/settings/assets",
      );
    },
  );
});

describe("the Assets & liabilities page", () => {
  it("carries the holdings in its one list, under one sentence and one Add", async () => {
    render(<SettingsTopicPage topicId="assets" />);

    const asset = await screen.findByText("Family home", {}, LAZY);
    const holding = await screen.findByText("World ETF", {}, LAZY);

    /* ONE LIST SINCE THE OWNER REOPENED #1820 (1 October 2026): the holding is a row of the same
       card as the house, so the place an old `#investments` names is that card, and it holds both. */
    const place = document.getElementById("investments");
    expect(place).not.toBeNull();
    expect(place!.contains(asset)).toBe(true);
    expect(place!.contains(holding)).toBe(true);

    // One band, with the page's one sentence and its one Add; the investments' own sentence is gone.
    const bands = Array.from(document.querySelectorAll<HTMLElement>("[data-intro-band]"));
    expect(bands).toHaveLength(1);
    expect(place!.contains(bands[0]!)).toBe(true);
    expect(within(bands[0]!).getAllByRole("button", { name: "Add" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Add" })).toHaveLength(1);
    expect(screen.queryByText("Manage investments that count towards your net worth")).toBeNull();
  });

  it("lands an old #investments link on the one list without scrolling past the page head", async () => {
    const scrolled: Element[] = [];
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (this: Element) {
      scrolled.push(this);
    };
    try {
      window.history.replaceState({}, "", "/settings/assets#investments");
      render(<SettingsTopicPage topicId="assets" />);
      const holding = await screen.findByText("World ETF", {}, LAZY);

      // The list is the page's first card, so arriving at it is arriving at the top: the jump
      // that took the reader past the assets to a second list has nothing left to skip.
      expect(document.getElementById("investments")!.contains(holding)).toBe(true);
      expect(scrolled.map((el) => el.id)).not.toContain("investments");
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });
});
