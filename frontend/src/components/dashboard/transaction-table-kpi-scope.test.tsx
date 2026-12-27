/**
 * #1338 — the list under a KPI asks for the figure's own scope.
 *
 * The drill-down under Income and Expenses sent the two conditions it knew — no transfers, no
 * excluded categories — and the list under the figure still held rows the figure never counted: a
 * manual account's, an inactive account's, a transfer the matcher had not paired. `kpi_scope` asks
 * the server for the rest; the server test beside it pins that the rows are then the figure's.
 */
import type { ReactNode } from "react";

import { renderWithI18n as render } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { TransactionFilter } from "@/lib/types";

const seen = vi.hoisted(() => ({ filters: [] as TransactionFilter[] }));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/",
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

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useTransactions: (filter: TransactionFilter) => {
      seen.filters.push(filter);
      return {
        data: { items: [], total: 0, page: 1, page_size: 10 },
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
  };
});

beforeEach(() => {
  seen.filters = [];
  window.sessionStorage.clear();
});

describe("the list under a KPI", () => {
  it.each(["credit", "debit"] as const)("asks for the figure's scope under %s", async (type) => {
    const { TransactionTable } = await import("./transaction-table");
    render(<TransactionTable drilldownType={type} />);
    const last = seen.filters.at(-1);
    expect(last).toMatchObject({
      kpi_scope: true,
      exclude_internal: true,
      exclude_excluded_categories: true,
      direction: type,
    });
  });

  it("does not narrow the plain list, which shows every row", async () => {
    const { TransactionTable } = await import("./transaction-table");
    render(<TransactionTable />);
    expect(seen.filters.at(-1)?.kpi_scope).toBeUndefined();
  });
});

describe("the list under a counterparty page (#2825, DRL-3)", () => {
  it("asks for the counterparty's rows by its stored name, not a word search", async () => {
    const { TransactionTable } = await import("./transaction-table");
    const view = render(<TransactionTable drilldownCounterparty="Jumbo" />);
    const last = seen.filters.at(-1);
    expect(last?.counterparty).toBe("Jumbo");
    expect(last?.search).toBeUndefined();
    // The page is its filter: the banner offers nothing to clear it to.
    expect(view.queryByRole("button", { name: /clear/i })).toBeNull();
  });
});
