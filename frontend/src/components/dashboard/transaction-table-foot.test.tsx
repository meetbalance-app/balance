/**
 * The foot of the transaction list (#1077, F14; her answer of 20 September 2026).
 *
 * In, out and net over the WHOLE filter, not the page on screen. All three come from the server's
 * summary of that filter, the whole and its two sides in one answer (`sides`, #2696), with the page
 * and the order taken off because they change what is shown and not what is chosen. Nothing is
 * added up in the page. Under a KPI drill-down too (#2774): the summary takes the drill-down's
 * conditions since #2762, and the foot asks it with the filter the list sends.
 */
import type { ReactNode } from "react";

import { renderWithI18n as render, screen } from "@/test/render";
import { within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { formatEur } from "@/lib/utils";
import type { TransactionFilter, TransactionRead, TransactionSummary } from "@/lib/types";

const nav = vi.hoisted(() => ({ searchParams: new URLSearchParams() }));
const asked = vi.hoisted(() => ({
  calls: [] as {
    filter: TransactionFilter;
    enabled: boolean | undefined;
    sides: boolean | undefined;
  }[],
  /** The filters the list itself was asked with. */
  lists: [] as TransactionFilter[],
}));
/** The base the server names beside its figures (#1850). */
const served = vi.hoisted(() => ({ base: "EUR" }));

vi.mock("next/navigation", () => ({
  useSearchParams: () => nav.searchParams,
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/transactions",
}));

vi.mock("@/lib/api", () => ({
  api: { transactions: { exportCsv: vi.fn() } },
}));

vi.mock("@tanstack/react-query", async () => {
  const actual =
    await vi.importActual<typeof import("@tanstack/react-query")>("@tanstack/react-query");
  return { ...actual, useQueryClient: () => ({ invalidateQueries: vi.fn() }) };
});

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        return ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }) =>
          React.createElement(tag, props, children);
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("@/hooks/queries/dashboard", () => ({
  usePinRecurring: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
  useDeleteRecurringOverride: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
}));

const ROW = {
  id: "t1",
  account_id: "acc1",
  booking_date: "2026-09-10",
  value_date: null,
  amount: -42.15,
  currency: "EUR",
  counterparty_name: "Albert Heijn",
  counterparty_iban: null,
  description: null,
  category_id: null,
  categorization_confidence: null,
  categorization_source: null,
  is_manual_override: false,
  is_locked_by_user: false,
  is_internal_transfer: false,
  tags: null,
} as TransactionRead;

function summary(net_base: number | null): TransactionSummary {
  return {
    base_currency: "EUR",
    count: 1,
    counterparties: 1,
    total_abs_base: 0,
    net_base,
    unconvertible_currencies: [],
  };
}

/** What the server answers for the credits, the debits and the whole of a filter. */
const BY_SIDE: Record<string, TransactionSummary> = {
  credit: summary(3240),
  debit: summary(-1732.4),
  all: summary(1507.6),
};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useTransactions: (filter: TransactionFilter) => {
      asked.lists.push(filter);
      return {
        data: { items: [ROW], total: 1, page: 1, page_size: 10, pages: 1 },
        isLoading: false,
        isError: false,
        refetch: vi.fn(),
      };
    },
    useAccounts: () => ({ data: [], isLoading: false }),
    useCategories: () => ({ data: [], isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useDuplicateSuspects: () => ({ data: [], isLoading: false }),
    useCategoryUsage: () => ({ data: undefined }),
    useTransactionSummary: (filter: TransactionFilter, enabled?: boolean, sides?: boolean) => {
      asked.calls.push({ filter, enabled, sides });
      if (enabled === false) return { data: undefined };
      const answer = (side: string) => ({ ...BY_SIDE[side]!, base_currency: served.base });
      // As the server answers `sides`: a side the filter's own direction leaves out is null.
      const side = (name: "credit" | "debit") =>
        filter.direction === undefined || filter.direction === name ? answer(name) : null;
      return {
        data: {
          ...answer(filter.direction ?? "all"),
          sides: sides ? { credit: side("credit"), debit: side("debit") } : null,
        },
      };
    },
  };
});

import { TransactionTable } from "./transaction-table";

const foot = () => within(screen.getByTestId("list-foot"));

beforeEach(() => {
  nav.searchParams = new URLSearchParams();
  asked.calls = [];
  asked.lists = [];
  served.base = "EUR";
  window.sessionStorage.clear();
});

describe("the foot of the transaction list (#1077, F14)", () => {
  it("prints in, out and net as the server summed them", () => {
    render(<TransactionTable />);
    expect(foot().getByText(formatEur(3240, "exact", "EUR", true))).toBeInTheDocument();
    expect(foot().getByText(formatEur(-1732.4))).toBeInTheDocument();
    expect(foot().getByText(formatEur(1507.6, "exact", "EUR", true))).toBeInTheDocument();
  });

  it("asks over the whole filter, not the page or the order on screen", () => {
    nav.searchParams = new URLSearchParams("txn_q=albert&txn_sort=amount");
    render(<TransactionTable />);
    const live = asked.calls.filter((call) => call.enabled !== false);
    expect(live.length).toBeGreaterThan(0);
    for (const { filter } of live) {
      expect(filter.search).toBe("albert");
      expect(filter.page).toBeUndefined();
      expect(filter.page_size).toBeUndefined();
      expect(filter.sort_by).toBeUndefined();
    }
  });

  it("asks the three in one request: the whole filter with its sides (#2696)", () => {
    render(<TransactionTable />);
    const live = asked.calls.filter((call) => call.enabled !== false);
    // One filter, one question, however often the table renders.
    expect(new Set(live.map((call) => JSON.stringify([call.filter, call.sides])))).toEqual(
      new Set([JSON.stringify([live[0]!.filter, true])]),
    );
    expect(live[0]!.filter.direction).toBeUndefined();
  });

  it("does not ask for a side the filter already leaves out", () => {
    nav.searchParams = new URLSearchParams("txn_dir=debit");
    render(<TransactionTable />);
    const live = asked.calls.filter((call) => call.enabled !== false);
    expect(live.length).toBeGreaterThan(0);
    expect(live.every((call) => call.filter.direction === "debit")).toBe(true);
    // The credits the filter leaves out are nothing, not a figure the server was asked for.
    expect(foot().getByText(formatEur(0, "exact", "EUR", true))).toBeInTheDocument();
    expect(foot().getAllByText(formatEur(-1732.4)).length).toBeGreaterThan(0);
  });

  it("is there under a KPI drill-down, asked with the filter the list sends (#2774)", () => {
    render(<TransactionTable drilldownType="credit" />);
    const live = asked.calls.filter((call) => call.enabled !== false);
    expect(live.length).toBeGreaterThan(0);
    const last = live.at(-1)!.filter;
    // The drill-down's own scope, as the KPI it came from counts it.
    expect(last).toMatchObject({
      direction: "credit",
      exclude_internal: true,
      exclude_excluded_categories: true,
      kpi_scope: true,
    });
    // And otherwise the list's filter, only its page and its order taken off.
    const list = asked.lists.at(-1)!;
    expect(last).toEqual({
      ...list,
      page: undefined,
      page_size: undefined,
      sort_by: undefined,
      sort_dir: undefined,
      category_order: undefined,
    });
    expect(foot().getAllByText(formatEur(3240, "exact", "EUR", true)).length).toBe(2);
    expect(foot().getByText(formatEur(0))).toBeInTheDocument();
  });
});

/* IN THE BASE THE SERVER NAMES (#1849). In and net were written in "EUR" whatever the base, out in
   the base: on a dollar installation one foot printed € twice and $ once over three dollar sums. */
describe("the foot of the transaction list on a dollar base", () => {
  beforeEach(() => {
    served.base = "USD";
    setInstallationRegion({
      country: "US",
      timeZone: "America/New_York",
      firstWeekday: "sun",
      chosen: true,
      baseCurrency: "USD",
    });
  });
  afterEach(() => setInstallationRegion(DEFAULT_REGION));

  it("prints in, out and net in dollars", () => {
    render(<TransactionTable />);
    expect(foot().getByText(formatEur(3240, "exact", "USD", true))).toBeInTheDocument();
    expect(foot().getByText(formatEur(-1732.4, "exact", "USD"))).toBeInTheDocument();
    expect(foot().getByText(formatEur(1507.6, "exact", "USD", true))).toBeInTheDocument();
    expect(foot().queryByText(/€/)).toBeNull();
  });
});
