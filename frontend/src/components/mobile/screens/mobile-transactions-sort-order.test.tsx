/**
 * #2825, TXN-9: the phone list keeps the server's order under every sort. It grouped every list by
 * booking date, one heading per date in first-appearance order, so under "amount" a later row of a
 * day already seen was pulled up under that day's heading: 450 of the 24th above 500 of the 3rd
 * under "largest first". A heading now stands per run of one date, in the order the rows came.
 */
import { renderWithI18n as render } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import type { TransactionRead } from "@/lib/types";

const txn = (over: Partial<TransactionRead>): TransactionRead =>
  ({
    id: "txn_1",
    account_id: "acc_current",
    booking_date: "2026-07-01",
    value_date: "2026-07-01",
    amount: -42.5,
    currency: "EUR",
    counterparty_name: "Coffee Shop",
    counterparty_iban: "NL12TEST0000000012",
    description: "Koffie",
    raw_payload: { source: "test" },
    category_id: null,
    is_manual_override: false,
    is_internal_transfer: false,
    matched_transfer_id: null,
    notes: null,
    tags: null,
    splits: null,
    categorization_source: null,
    default_category_id: null,
    categorization_confidence: null,
    created_at: "2026-07-01T10:00:00Z",
    updated_at: "2026-07-01T10:00:00Z",
    import_source: "psd2",
    ...over,
  }) as TransactionRead;

const state = { rows: [] as TransactionRead[] };
const NAMES: Record<string, string> = { cat_groceries: "Groceries", cat_dining: "Dining out" };

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const made = new Map<string, unknown>();
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        if (!made.has(tag)) {
          const Comp = React.forwardRef(
            ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
              React.createElement(tag, { ...props, ref }, children),
          );
          Comp.displayName = `motion.${tag}`;
          made.set(tag, Comp);
        }
        return made.get(tag);
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("next/navigation", () => ({
  usePathname: () => "/transactions",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isPending: false,
    isError: false,
    mutate: vi.fn(),
    mutateAsync: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useAccounts: () => ({ data: [], isLoading: false }),
    useCategories: () => ({
      data: [
        { id: "cat_groceries", name: "Groceries", parent_id: null, is_archived: false },
        { id: "cat_dining", name: "Dining out", parent_id: null, is_archived: false },
      ],
      isLoading: false,
    }),
    useCategoryName: () => (id: string, fallback: string) => NAMES[id] ?? fallback,
    useTransactionPages: () => ({
      data: {
        pages: [{ items: state.rows, total: state.rows.length, page: 1, page_size: 50, pages: 1 }],
        pageParams: [1],
      },
      isLoading: false,
      isFetching: false,
      isFetchingNextPage: false,
      hasNextPage: false,
      fetchNextPage: vi.fn(),
      isError: false,
      refetch: vi.fn(),
    }),
    useTransactionSummary: () => ({ data: undefined, isLoading: false, isError: false }),
  };
});

vi.mock("@/hooks/queries/categories", async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  useCategoryName: () => (id: string, fallback: string) => NAMES[id] ?? fallback,
}));

import { MobileTransactions } from "./mobile-transactions";

beforeEach(() => {
  state.rows = [];
  // The panel's own reads (pins, profile, attachments) answer empty: this case is about the row.
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response("[]", { status: 200, headers: { "content-type": "application/json" } }),
    ),
  );
});

const names = (container: HTMLElement) =>
  Array.from(container.querySelectorAll("button .font-semibold.truncate")).map(
    (el) => el.textContent,
  );

describe("#2825 TXN-9: the phone list draws the rows in the order the server sent them", () => {
  it("an amount sort stays largest first across dates", () => {
    // What `GET /transactions?sort_by=amount` answers: largest first, the 24th twice, apart.
    state.rows = [
      txn({
        id: "t_salary",
        booking_date: "2026-10-24",
        amount: 2400,
        counterparty_name: "Salary",
      }),
      txn({ id: "t_refund", booking_date: "2026-10-03", amount: 500, counterparty_name: "Refund" }),
      txn({ id: "t_gift", booking_date: "2026-10-24", amount: 450, counterparty_name: "Gift" }),
    ];
    const { container } = render(<MobileTransactions />);
    expect(names(container)).toEqual(["Salary", "Refund", "Gift"]);
    expect(container.querySelectorAll(".label-micro.mb-2.ml-1")).toHaveLength(3);
  });

  it("control: under the date order one day is one heading", () => {
    state.rows = [
      txn({ id: "t_a", booking_date: "2026-10-24", amount: -10, counterparty_name: "Bakery" }),
      txn({ id: "t_b", booking_date: "2026-10-24", amount: -20, counterparty_name: "Butcher" }),
      txn({ id: "t_c", booking_date: "2026-10-03", amount: -30, counterparty_name: "Grocer" }),
    ];
    const { container } = render(<MobileTransactions />);
    expect(names(container)).toEqual(["Bakery", "Butcher", "Grocer"]);
    expect(container.querySelectorAll(".label-micro.mb-2.ml-1")).toHaveLength(2);
  });
});
