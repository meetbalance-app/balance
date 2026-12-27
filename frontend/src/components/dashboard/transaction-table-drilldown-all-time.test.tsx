/**
 * #2866 — a drill-down lists its own period, whatever the "All time" switch said before it.
 *
 * The switch is hidden while a drill-down is on, and it is reset only when the period moves, so a
 * reader who had switched to All time and then opened a card's drill-down on the same month got
 * every month's rows under that card, with no switch in sight to turn it off.
 */
import type { ReactNode } from "react";

import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { TransactionFilter } from "@/lib/types";

const seen = vi.hoisted(() => ({ filters: [] as TransactionFilter[], items: [] as unknown[] }));

/* The row menu, reduced to its one action here: "Show all from {name}". */
vi.mock("./transaction-context-menu", () => ({
  RowContextMenu: ({ onShowAll }: { onShowAll: (name: string) => void }) => (
    <button aria-label="show all from Shop" onClick={() => onShowAll("Shop")} />
  ),
}));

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
        data: { items: seen.items, total: seen.items.length, page: 1, page_size: 10 },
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
  seen.items = [];
  window.sessionStorage.clear();
});

const PERIOD = { from_date: "2026-11-01", to_date: "2026-11-30" };

describe("a drill-down after All time", () => {
  it("asks for the period's range, and the switch's choice comes back when it closes", async () => {
    const { TransactionTable } = await import("./transaction-table");
    const { rerender } = render(<TransactionTable period={PERIOD} />);
    fireEvent.click(screen.getByRole("button", { name: "All time" }));
    expect(seen.filters.at(-1)).toMatchObject({ from_date: undefined, to_date: undefined });

    rerender(<TransactionTable period={PERIOD} drilldownCategoryId="cat_groceries" />);
    expect(seen.filters.at(-1)).toMatchObject(PERIOD);

    rerender(<TransactionTable period={PERIOD} />);
    expect(seen.filters.at(-1)).toMatchObject({ from_date: undefined, to_date: undefined });
  });

  it("still widens to every month on the row menu's Show all, for that drill-down only", async () => {
    seen.items = [
      {
        id: "t1",
        account_id: "acc1",
        booking_date: "2026-11-10",
        value_date: null,
        amount: -10,
        currency: "EUR",
        counterparty_name: "Shop",
        counterparty_iban: null,
        description: null,
        category_id: null,
        categorization_confidence: null,
        categorization_source: null,
        is_manual_override: false,
        is_locked_by_user: false,
        is_internal_transfer: false,
        tags: null,
      },
    ];
    const { TransactionTable } = await import("./transaction-table");
    const { rerender } = render(
      <TransactionTable period={PERIOD} drilldownCategoryId="cat_groceries" />,
    );
    expect(seen.filters.at(-1)).toMatchObject(PERIOD);

    fireEvent.click(screen.getByRole("button", { name: "show all from Shop" }));
    expect(seen.filters.at(-1)).toMatchObject({ from_date: undefined, to_date: undefined });

    // Another drill-down starts from its period again, and closing it leaves the switch on Period.
    rerender(<TransactionTable period={PERIOD} drilldownCategoryId="cat_transport" />);
    expect(seen.filters.at(-1)).toMatchObject(PERIOD);
    rerender(<TransactionTable period={PERIOD} />);
    expect(seen.filters.at(-1)).toMatchObject(PERIOD);
  });
});
