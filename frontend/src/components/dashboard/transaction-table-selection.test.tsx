/**
 * Rows are ticked in the list and the action bar stands in the head (#1069).
 *
 * HER RULING OF 20 SEPTEMBER 2026 (on #1077, question 13): the bar REPLACES the filter row for as
 * long as a selection exists — the count on the left, *Clear selection* at the far right — never
 * a floating bar over the rows just ticked. The selection belongs to the filter it was made in:
 * a changed filter clears it. The tick sits inside the identity cell, so her four columns keep
 * their measured track, and ticking a row does not open it.
 */
import type { ReactNode } from "react";

import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AccountRead, CategoryRead, TransactionRead } from "@/lib/types";

const nav = vi.hoisted(() => ({
  searchParams: new URLSearchParams(),
  router: { replace: vi.fn(), push: vi.fn() },
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => nav.searchParams,
  useRouter: () => nav.router,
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

function tx(partial: Partial<TransactionRead>): TransactionRead {
  return {
    id: "t",
    account_id: "acc1",
    booking_date: "2026-09-10",
    value_date: null,
    amount: -10,
    currency: "EUR",
    counterparty_name: null,
    counterparty_iban: null,
    description: null,
    category_id: null,
    categorization_confidence: null,
    categorization_source: null,
    is_manual_override: false,
    is_locked_by_user: false,
    is_internal_transfer: false,
    tags: null,
    ...partial,
  } as TransactionRead;
}

const ROWS: TransactionRead[] = [
  tx({ id: "t1", counterparty_name: "Albert Heijn", amount: -42, tags: ["work"] }),
  tx({ id: "t2", counterparty_name: "Bakkerij Jansen", amount: -7, tags: ["work", "lunch"] }),
  tx({ id: "t3", counterparty_name: "Salary", amount: 2500 }),
];

const ACCOUNTS: AccountRead[] = [];
const CATEGORIES: CategoryRead[] = [
  {
    id: "cat_groceries",
    name: "Groceries",
    color: null,
    icon: "tag",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
  },
  {
    id: "cat_internal",
    name: "Internal transfer",
    color: null,
    icon: "tag",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: true,
  },
];

const bulk = vi.hoisted(() => ({ mutateAsync: vi.fn(), tags: vi.fn(), showToast: vi.fn() }));
/** The categories answer, when a test gives one of its own. */
const categoriesAnswer = vi.hoisted(() => ({ data: undefined as unknown }));

vi.mock("@/components/ui/undo-toast", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  useUndoToast: () => bulk.showToast,
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useTransactions: () => ({
      data: { items: ROWS, total: 3, page: 1, page_size: 10 },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    }),
    useAccounts: () => ({ data: ACCOUNTS, isLoading: false }),
    useCategories: () => ({ data: categoriesAnswer.data ?? CATEGORIES, isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useDuplicateSuspects: () => ({ data: [], isLoading: false }),
    useCategoryUsage: () => ({ data: undefined }),
    useBulkCategorize: () => ({ mutateAsync: bulk.mutateAsync, isPending: false }),
    useBulkTags: () => ({ mutateAsync: bulk.tags, isPending: false }),
  };
});

import { TransactionTable } from "./transaction-table";

const tick = (id: string) => document.querySelector(`[data-row-tick="${id}"]`) as HTMLInputElement;
const bar = () => document.querySelector("[data-selection-bar]");

beforeEach(() => {
  nav.searchParams = new URLSearchParams();
  window.sessionStorage.clear();
  bulk.mutateAsync.mockReset();
  bulk.tags.mockReset();
  bulk.showToast.mockReset();
  categoriesAnswer.data = undefined;
});

describe("ticking rows in the transaction list (#1069)", () => {
  it("shows the count in the head, in place of the filter row, and clears from there", () => {
    render(<TransactionTable />);
    expect(bar()).toBeNull();
    expect(screen.getByPlaceholderText(/search/i)).toBeInTheDocument();

    fireEvent.click(tick("t1"));
    fireEvent.click(tick("t3"));

    expect(bar()?.getAttribute("data-selection-bar")).toBe("2");
    expect(screen.getByText("2 selected")).toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/search/i)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(bar()).toBeNull();
    expect(screen.getByPlaceholderText(/search/i)).toBeInTheDocument();
    expect(tick("t1").checked).toBe(false);
  });

  it("ticks every row on the page from the head, and none again", () => {
    render(<TransactionTable />);
    const all = screen.getByLabelText("Select every row on this page") as HTMLInputElement;

    fireEvent.click(all);
    expect(bar()?.getAttribute("data-selection-bar")).toBe("3");
    expect(ROWS.every((row) => tick(row.id).checked)).toBe(true);

    fireEvent.click(all);
    expect(bar()).toBeNull();
  });

  it("reads as indeterminate while only some rows are ticked", () => {
    render(<TransactionTable />);
    fireEvent.click(tick("t2"));
    const all = screen.getByLabelText("Select every row on this page") as HTMLInputElement;
    expect(all.indeterminate).toBe(true);
    expect(all.checked).toBe(false);
  });

  it("does not open the row when its tick is clicked", () => {
    render(<TransactionTable />);
    fireEvent.click(tick("t1"));
    // The detail drawer would carry the amount as a heading; nothing of the kind is open.
    expect(document.querySelector("[role='dialog']")).toBeNull();
  });

  it("drops the selection when the filter it was made in changes, and keeps it over a sort", () => {
    const september = { from_date: "2026-09-01", to_date: "2026-09-30" };
    const { rerender } = render(<TransactionTable period={september} />);
    fireEvent.click(tick("t1"));
    expect(bar()).not.toBeNull();

    // A sort re-orders the same filter: the selection stays.
    fireEvent.click(screen.getByRole("button", { name: /Amount/ }));
    expect(bar()?.getAttribute("data-selection-bar")).toBe("1");

    // The head moved to another month: a different filter, so the selection is gone.
    rerender(<TransactionTable period={{ from_date: "2026-08-01", to_date: "2026-08-31" }} />);
    expect(bar()).toBeNull();
    expect(tick("t1").checked).toBe(false);
  });
});

/**
 * *Category* on the bar (#1070, F12): every ticked row takes one category through the question
 * screen's own bulk route. ONE STEP since #1313 (the owner's decision of 24 September 2026): the
 * pick files the rows with `remember: false`, and the bar asks nothing and names no rule — asking
 * about a counterparty is the question screen's.
 */
describe("filing a selection under one category (#1070, #1313)", () => {
  async function tickTwoAndPickGroceries() {
    render(<TransactionTable />);
    fireEvent.click(tick("t1"));
    fireEvent.click(tick("t2"));
    fireEvent.click(document.querySelector("[data-selection-action='category']") as HTMLElement);
    fireEvent.click(await screen.findByText("Groceries"));
  }

  it("files the rows on the pick itself, teaching nothing, then releases the selection with a receipt", async () => {
    bulk.mutateAsync.mockResolvedValue({ updated: 2 });
    await tickTwoAndPickGroceries();

    await waitFor(() => expect(bulk.mutateAsync).toHaveBeenCalledTimes(1));
    expect(bulk.mutateAsync.mock.calls[0]![0]).toEqual({
      ids: ["t1", "t2"],
      categoryId: "cat_groceries",
      remember: false,
      // A split row among them is filed whole (#2825, TXN-14).
      fileWhole: true,
    });
    await waitFor(() => expect(bar()).toBeNull());
    expect(bulk.showToast.mock.calls[0]![0].message).toBe("2 transactions filed under Groceries");
  });

  it("asks no second question and says nothing of a rule", async () => {
    // Held in flight, so what the bar shows right after the pick is what is read.
    bulk.mutateAsync.mockReturnValue(new Promise(() => {}));
    await tickTwoAndPickGroceries();

    expect(bulk.mutateAsync).toHaveBeenCalledTimes(1);
    expect(document.querySelector("[data-selection-remember-step]")).toBeNull();
    const popover = document.querySelector("[role='dialog']");
    expect(popover).not.toBeNull();
    expect(popover!.textContent).not.toMatch(/\brule\b/i);
  });

  it("never offers the internal transfer as a filing", async () => {
    render(<TransactionTable />);
    fireEvent.click(tick("t1"));
    fireEvent.click(document.querySelector("[data-selection-action='category']") as HTMLElement);
    expect(await screen.findByText("Groceries")).toBeInTheDocument();
    expect(screen.queryByText("Internal transfer")).toBeNull();
  });

  it("opens on no categories when their answer is not a list (#1792)", async () => {
    // The picker filtered the answer as it came, so an object took the page down on the click.
    categoriesAnswer.data = { items: CATEGORIES };
    render(<TransactionTable />);
    fireEvent.click(tick("t1"));
    fireEvent.click(document.querySelector("[data-selection-action='category']") as HTMLElement);

    expect(await screen.findByRole("dialog", { name: "Choose a category" })).toBeInTheDocument();
    expect(screen.queryByText("Groceries")).toBeNull();
  });
});

/**
 * *Tags* on the bar (#1071, F49): tags typed go on every ticked row, a tag the ticked rows carry is
 * listed and comes off on its ×; one call to `POST /transactions/bulk-tags`, one receipt.
 */
describe("tags on and off a selection (#1071)", () => {
  it("lists the ticked rows' tags once each, adds the typed ones and takes off the pressed one", async () => {
    bulk.tags.mockResolvedValue({ updated: 2 });
    render(<TransactionTable />);
    fireEvent.click(tick("t1"));
    fireEvent.click(tick("t2"));
    fireEvent.click(document.querySelector("[data-selection-action='tags']") as HTMLElement);

    const chips = await waitFor(() => {
      const found = Array.from(document.querySelectorAll("[data-selection-tag]"));
      if (found.length === 0) throw new Error("no chips yet");
      return found;
    });
    expect(chips.map((c) => c.getAttribute("data-selection-tag"))).toEqual(["work", "lunch"]);

    fireEvent.change(screen.getByPlaceholderText("work, reimbursable"), {
      target: { value: "reimbursable, work, " },
    });
    fireEvent.click(document.querySelector("[data-selection-tag='lunch']") as HTMLElement);
    fireEvent.click(document.querySelector("[data-selection-tags-apply]") as HTMLElement);

    await waitFor(() => expect(bulk.tags).toHaveBeenCalledTimes(1));
    expect(bulk.tags.mock.calls[0]![0]).toEqual({
      ids: ["t1", "t2"],
      add: ["reimbursable", "work"],
      remove: ["lunch"],
    });
    await waitFor(() => expect(bar()).toBeNull());
    expect(bulk.showToast.mock.calls[0]![0].message).toBe("Tags changed on 2 transactions");
  });

  it("sends nothing while no tag is named", async () => {
    render(<TransactionTable />);
    fireEvent.click(tick("t3"));
    fireEvent.click(document.querySelector("[data-selection-action='tags']") as HTMLElement);
    const apply = (await waitFor(() => {
      const el = document.querySelector("[data-selection-tags-apply]");
      if (!el) throw new Error("no apply yet");
      return el;
    })) as HTMLButtonElement;
    expect(apply.disabled).toBe(true);
    // t3 carries no tags: nothing to take off, so no chips are offered.
    expect(document.querySelector("[data-selection-tag]")).toBeNull();
  });
});
