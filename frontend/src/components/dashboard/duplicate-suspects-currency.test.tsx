/**
 * A suspected or hidden duplicate is written in its own currency (#2004).
 *
 * The dialog's four amounts — a group's head and its rows, a hidden card's head and its rows —
 * were written in the base: a pair of $12.50 rows read "−€12.50" twice over, beside a desktop
 * table that said −US$12.50 for the same rows.
 */
import type { ReactNode } from "react";

import { renderWithI18n, screen, fireEvent, waitFor } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import type { PaginatedTransactions, TransactionRead } from "@/lib/types";
import { formatEur } from "@/lib/utils";

function txn(id: string, booking_date: string): TransactionRead {
  return {
    id,
    account_id: "acc_usd",
    booking_date,
    value_date: booking_date,
    amount: -12.5,
    currency: "USD",
    counterparty_name: "Diner",
    counterparty_iban: null,
    description: "Lunch",
    raw_payload: {},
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
    created_at: "2026-06-01T00:00:00Z",
    updated_at: "2026-06-01T00:00:00Z",
    import_source: "psd2",
  } as TransactionRead;
}

const list = vi.fn((): Promise<PaginatedTransactions> =>
  Promise.resolve({
    items: [{ ...txn("t_hidden", "2026-06-05"), duplicate_of_id: "t_kept" } as TransactionRead],
    total: 1,
    page: 1,
    pages: 1,
    page_size: 200,
  }),
);

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    transactions: {
      mergeDuplicates: vi.fn(),
      unmergeDuplicates: vi.fn(),
      hideAgain: vi.fn(),
      list: (...a: unknown[]) => list(...(a as [])),
      importRuns: vi.fn(() => Promise.resolve([])),
      patch: vi.fn(() => Promise.resolve()),
    },
  },
}));

vi.mock("@/hooks/use-chart-colors", () => ({
  useChartColors: () => ({ getCategoryColor: () => "#000" }),
}));

vi.mock("@/hooks/use-api", () => ({
  useDuplicateSuspects: () => ({
    data: {
      groups: [[txn("t_old", "2026-06-01"), txn("t_new", "2026-06-02")]],
      total_groups: 1,
      returned_groups: 1,
      truncated: false,
    },
    isLoading: false,
  }),
  useAccounts: () => ({ data: [{ id: "acc_usd", name: "Dollar account" }] }),
  useCategories: () => ({ data: [] }),
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useDoubleImportStatus: () => ({
    data: { measured: true, hidden_rows: 0, pairs: 0, measured_at: null, undo_available: false },
  }),
}));

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get:
        (_t, k) =>
        ({ children, ...p }: { children?: ReactNode; [k: string]: unknown }) =>
          React.createElement(typeof k === "string" ? k : "div", p, children),
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

import { DuplicateSuspectsDialog } from "./duplicate-suspects-dialog";

const DOLLARS = formatEur(-12.5, "exact", "USD");
const EUROS = formatEur(-12.5, "exact", "EUR");

/** How many elements print exactly `text` as their own content. */
function printed(text: string): number {
  return screen.queryAllByText((_, el) => el?.children.length === 0 && el.textContent === text)
    .length;
}

describe("the duplicates dialog's amounts (#2004)", () => {
  it("writes a suspected pair in its own currency, at its head and on each row", () => {
    renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);
    expect(printed(DOLLARS)).toBe(3);
    expect(printed(EUROS)).toBe(0);
  });

  it("writes a hidden row in its own currency, at its head and on its row", async () => {
    renderWithI18n(<DuplicateSuspectsDialog onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /^Hidden/ }));
    await waitFor(() => expect(list).toHaveBeenCalled());
    await screen.findByText("Put back");
    expect(printed(DOLLARS)).toBe(2);
    expect(printed(EUROS)).toBe(0);
  });
});
