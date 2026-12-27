/**
 * The transaction list grown up (#1077): the kind and tag filters in the filter row, a sort on
 * every column head, and the running balance that only exists for one account in the date's order.
 *
 * Her answer of 20 September 2026 set the form: four fixed columns and no column chooser; tag and
 * kind in the existing filter row; the fifth column appears when the filter gives it a meaning.
 * The owner's decisions of 25 September 2026 set the rest: a balance correction is a kind of its
 * own and not a booking, and Description and Category sort on the text as shown.
 */
import type { ReactNode } from "react";

import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { formatEur } from "@/lib/utils";
import type {
  BalanceCorrectionFilter,
  CategoryRead,
  PaginatedBalanceCorrections,
  TransactionFilter,
  TransactionRead,
} from "@/lib/types";

const nav = vi.hoisted(() => ({ searchParams: new URLSearchParams() }));
const asked = vi.hoisted(() => ({
  lists: [] as { filter: TransactionFilter; enabled: boolean | undefined }[],
  corrections: [] as { filter: BalanceCorrectionFilter; enabled: boolean }[],
  runningCurrency: null as string | null,
}));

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
  running_balance: 1234.5,
} as TransactionRead;

const CATEGORIES = [
  { id: "cat_groceries", name: "Groceries", parent_id: null, icon: "tag" },
  { id: "cat_auto", name: "Auto", parent_id: null, icon: "tag" },
] as CategoryRead[];
// Deleted, so archived: rows keep it, and the cell names it (#2825, TXN-7).
const ARCHIVED = [
  { id: "cat_bikes", name: "Bikes", parent_id: null, icon: "tag", is_archived: true },
] as CategoryRead[];

const CORRECTIONS: PaginatedBalanceCorrections = {
  items: [
    {
      id: 7,
      account_id: "acc1",
      day: "2026-09-03",
      delta: 500,
      old_balance: 5500,
      new_balance: 6000,
      currency: "EUR",
      reason: "cash counted in",
    },
  ],
  total: 1,
  page: 1,
  page_size: 10,
  pages: 1,
};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useArchivedCategories: (enabled = true) => ({
      data: enabled ? ARCHIVED : undefined,
      isLoading: false,
    }),
    useTransactions: (filter: TransactionFilter, enabled?: boolean) => {
      asked.lists.push({ filter, enabled });
      return {
        data:
          enabled === false
            ? undefined
            : {
                items: [ROW],
                total: 1,
                page: 1,
                page_size: 10,
                pages: 1,
                running_balance_currency: asked.runningCurrency,
              },
        isLoading: false,
        isError: false,
        refetch: vi.fn(),
      };
    },
    useBalanceCorrections: (filter: BalanceCorrectionFilter, enabled: boolean) => {
      asked.corrections.push({ filter, enabled });
      return {
        data: enabled ? CORRECTIONS : undefined,
        isLoading: false,
        isError: false,
        refetch: vi.fn(),
      };
    },
    useTransactionTags: (enabled: boolean) => ({
      data: enabled
        ? [
            { tag: "trip", count: 1 },
            { tag: "work", count: 2 },
          ]
        : undefined,
    }),
    useAccounts: () => ({ data: [], isLoading: false }),
    useCategories: () => ({ data: CATEGORIES, isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useDuplicateSuspects: () => ({ data: [], isLoading: false }),
    useCategoryUsage: () => ({ data: undefined }),
  };
});

import { TransactionTable } from "./transaction-table";

/** What the list was last asked for, once the address writer and the effects have settled. */
const lastList = () => asked.lists[asked.lists.length - 1]!;

beforeEach(() => {
  nav.searchParams = new URLSearchParams();
  asked.lists = [];
  asked.corrections = [];
  asked.runningCurrency = null;
  window.sessionStorage.clear();
});

describe("the kind of row in the filter row (#1077, F44)", () => {
  it("asks Income as the income kind, which leaves transfers between your own accounts out", async () => {
    render(<TransactionTable />);
    fireEvent.click(screen.getByRole("button", { name: "Income" }));
    await waitFor(() => expect(lastList().filter.kind).toBe("income"));
    expect(lastList().filter.direction).toBe("credit");
  });

  it("asks for the transfers alone, and the pill clears the direction", async () => {
    nav.searchParams = new URLSearchParams("txn_dir=debit");
    render(<TransactionTable />);
    expect(lastList().filter.kind).toBe("spending");
    fireEvent.click(screen.getByRole("button", { name: "Internal transfers" }));
    await waitFor(() => expect(lastList().filter.kind).toBe("transfers"));
    expect(lastList().filter.direction).toBeUndefined();
  });

  it("lists the balance corrections as their own rows, and no booking and no foot beside them", async () => {
    render(<TransactionTable />);
    fireEvent.click(screen.getByRole("button", { name: "Balance corrections" }));

    await waitFor(() => expect(document.querySelector("[data-correction-row='7']")).not.toBeNull());
    expect(lastList().enabled).toBe(false);
    expect(asked.corrections[asked.corrections.length - 1]!.enabled).toBe(true);
    expect(screen.getByText("Balance correction")).toBeInTheDocument();
    expect(screen.getByText(formatEur(500, "exact", "EUR", true))).toBeInTheDocument();
    expect(screen.queryByTestId("row-name")).toBeNull();
    expect(screen.queryByTestId("list-foot")).toBeNull();
  });

  it("asks High value by size, money in and out alike, and drops it from its chip (#2825, TXN-4)", () => {
    render(<TransactionTable />);
    fireEvent.click(
      screen.getAllByRole("button", { name: "Search by name, amount, date or IBAN…" })[0]!,
    );
    fireEvent.click(screen.getByRole("button", { name: "High value" }));
    expect(lastList().filter.min_size).toBe(100);
    expect(lastList().filter.min_amount).toBeUndefined();
    expect(lastList().filter.direction).toBeUndefined();
    const chips = screen.getAllByRole("button", { name: "High value" });
    fireEvent.click(chips[chips.length - 1]!);
    expect(lastList().filter.min_size).toBeUndefined();
  });

  it("offers no CSV under the corrections kind, whose file would hold the bookings instead (#2825, TXN-13)", () => {
    render(<TransactionTable />);
    expect(screen.getByRole("button", { name: "CSV" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Balance corrections" }));
    expect(screen.queryByRole("button", { name: "CSV" })).toBeNull();
  });

  it("does not quietly widen a text filter it cannot apply to a correction", () => {
    nav.searchParams = new URLSearchParams("txn_kind=corrections&txn_q=albert");
    render(<TransactionTable />);
    expect(asked.corrections.every((call) => call.enabled === false)).toBe(true);
    expect(document.querySelector("[data-correction-row]")).toBeNull();
    expect(screen.getByText("No transactions found")).toBeInTheDocument();
  });

  it("lists no correction under a counterparty's page, where a correction is paid to no one (#2825, DRL-3)", () => {
    render(<TransactionTable drilldownCounterparty="Albert Heijn" />);
    fireEvent.click(screen.getByRole("button", { name: "Balance corrections" }));
    expect(asked.corrections.every((call) => call.enabled === false)).toBe(true);
    expect(document.querySelector("[data-correction-row]")).toBeNull();
  });
});

describe("the tag filter in the filter row (#1077, F43)", () => {
  it("offers the tags the rows carry and filters on the ones picked", async () => {
    render(<TransactionTable />);
    expect(lastList().filter.tags).toBeUndefined();

    fireEvent.click(document.querySelector("[data-tag-filter]") as HTMLElement);
    const work = await waitFor(() => {
      const el = document.querySelector("[data-tag-option='work']");
      if (!el) throw new Error("no options yet");
      return el as HTMLElement;
    });
    fireEvent.click(work);

    await waitFor(() => expect(lastList().filter.tags).toEqual(["work"]));
    expect(screen.getByRole("button", { name: "Tag: work" })).toBeInTheDocument();
  });

  it("takes a tag off again from its chip", async () => {
    nav.searchParams = new URLSearchParams("txn_tags=work,trip");
    render(<TransactionTable />);
    expect(lastList().filter.tags).toEqual(["work", "trip"]);

    fireEvent.click(screen.getByRole("button", { name: "Tag: trip" }));
    await waitFor(() => expect(lastList().filter.tags).toEqual(["work"]));
  });
});

describe("a sort on every column head (#1077, F45)", () => {
  it("sorts the description from A first, then the other way round", async () => {
    render(<TransactionTable />);
    fireEvent.click(screen.getByRole("button", { name: "Description" }));
    await waitFor(() => expect(lastList().filter.sort_by).toBe("description"));
    expect(lastList().filter.sort_dir).toBe("asc");

    fireEvent.click(screen.getByRole("button", { name: "Description" }));
    await waitFor(() => expect(lastList().filter.sort_dir).toBe("desc"));
  });

  it("sends the category order in the names the reader sees", async () => {
    render(<TransactionTable />);
    fireEvent.click(screen.getByRole("button", { name: "Category" }));
    await waitFor(() => expect(lastList().filter.sort_by).toBe("category"));

    const order = lastList().filter.category_order ?? [];
    expect(order.indexOf("cat_auto")).toBeLessThan(order.indexOf("cat_groceries"));
    expect(order).toContain("cat_internal");
    expect(order).toContain("-");
    // An archived category sorts by the name its rows show (#2825, TXN-7), not with the dashes.
    expect(order.indexOf("cat_bikes")).toBeGreaterThan(order.indexOf("cat_auto"));
    expect(order.indexOf("cat_bikes")).toBeLessThan(order.indexOf("cat_groceries"));
  });
});

describe("the running balance (#1077, F19)", () => {
  it("is a column when the server walked it, in the account's currency and without a plus", () => {
    asked.runningCurrency = "EUR";
    render(<TransactionTable />);
    expect(screen.getByText("Running balance")).toBeInTheDocument();
    expect(screen.getByTestId("running-balance").textContent).toBe(
      formatEur(1234.5, "exact", "EUR"),
    );
  });

  it("is no column at all when the filter gives it no meaning", () => {
    render(<TransactionTable />);
    expect(screen.queryByText("Running balance")).toBeNull();
    expect(screen.queryByTestId("running-balance")).toBeNull();
  });
});
