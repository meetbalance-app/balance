/**
 * "VALUED AT 20:15" IS TODAY IN THE INSTALLATION'S CALENDAR, NOT THE BROWSER'S (#1834).
 *
 * The card writes the last valuation as a clock time when it was today and with its date when it
 * was not. It asked the browser's calendar which day it is, so a reader in another zone than the
 * installation saw yesterday's date on this evening's valuation around midnight. `last_valued` is
 * the installation's wall time (`now_local()`), so the day it names is the installation's, and it
 * is compared with the installation's today. The installation is in New York; the browser is in
 * Amsterdam summer time on a runner in UTC, where it is already 1 October.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import { renderWithI18n as render, screen } from "@/test/render";
import { readInAmsterdamSummer } from "@/test/reader-clock";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import type { Investment } from "@/lib/types";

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
    useDashboardSummary: () => ({ data: undefined, isLoading: false, isFetching: false }),
    // One etf class worth 1000 at its cost, as the server sums it (#1850).
    useInvestmentSummary: () => ({
      data: {
        base_currency: "EUR",
        holding_count: 1,
        value: 1000,
        priced_value: 1000,
        cost: 1000,
        kinds: [{ kind: "etf", holding_count: 1, value: 1000, priced_value: 1000, cost: 1000 }],
        unconvertible_currencies: [],
      },
      isLoading: false,
      isFetching: false,
    }),
  };
});

vi.mock("@/hooks/queries/dashboard", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    useDashboardSummary: () => ({ data: undefined, isLoading: false, isFetching: false }),
  };
});

import { InvestmentsWidget } from "./investments-widget";

function valuedAt(lastValued: string): Investment {
  return {
    id: "inv-1",
    name: "World ETF",
    kind: "etf",
    current_value: 1000,
    cost_basis: 1000,
    currency: "EUR",
    is_active: true,
    quantity: null,
    ticker_symbol: null,
    isin: null,
    last_valued: lastValued,
  } as Investment;
}

let browserInAmsterdam: () => void = () => undefined;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-10-01T00:30:00Z"));
  setInstallationRegion({
    country: "US",
    timeZone: "America/New_York",
    firstWeekday: "sun",
    chosen: true,
  });
  browserInAmsterdam = readInAmsterdamSummer();
});

afterEach(() => {
  browserInAmsterdam();
  setInstallationRegion(DEFAULT_REGION);
  vi.useRealTimers();
});

describe("the investments card's valuation stamp (#1834)", () => {
  it("writes this evening's valuation as a clock time: it is still today in New York", () => {
    investments.current = [valuedAt("2026-09-30T20:15:00")];
    render(<InvestmentsWidget period={{}} />);
    const stamp = screen.getByText(/valued at/i);
    expect(stamp.textContent).not.toMatch(/Sep|30/);
  });

  it("writes yesterday's valuation with its date", () => {
    investments.current = [valuedAt("2026-09-29T20:15:00")];
    render(<InvestmentsWidget period={{}} />);
    expect(screen.getByText(/valued at/i).textContent).toMatch(/Sep/);
  });
});
