/**
 * audit13 MOB: the phone hands the detail panel a COPY of the row (mobile-transactions.tsx:76, `selected`),
 * which no refetch replaces; the desktop hands it the row looked up by id in the refreshed page
 * (transaction-table.tsx:964-967). A category picked in the panel snaps back to the old one.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";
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

describe("audit13 MOB: the phone's detail panel follows the row it is about", () => {
  it("shows the category the reader just picked once the list has it", async () => {
    const before = txn({
      id: "t_shop",
      counterparty_name: "Corner Shop",
      category_id: "cat_groceries",
    });
    state.rows = [before];
    const view = render(<MobileTransactions />);
    await userEvent.click(screen.getByText("Corner Shop"));
    const panel = await screen.findByRole("dialog");
    expect(panel.textContent).toContain("Groceries");

    // The PATCH {category_id: cat_dining} succeeded; the list's refetch answers the row as it now is.
    state.rows = [{ ...before, category_id: "cat_dining", is_manual_override: true }];
    view.rerender(<MobileTransactions />);

    // The list behind the panel has the new category (control: the refetch reached the screen).
    expect(view.container.textContent).toContain("Dining out");
    const panelNow = screen.getByRole("dialog");
    expect(
      panelNow.textContent,
      `the list row already reads "Dining out"; the open panel still reads "${
        panelNow.textContent?.match(/Groceries|Dining out/)?.[0]
      }" (its picker and its head line), so the reader's choice looks undone - the desktop panel reads the refreshed row`,
    ).toContain("Dining out");
  });
});
