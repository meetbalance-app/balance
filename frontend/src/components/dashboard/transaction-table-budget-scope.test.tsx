/**
 * #2825, DRL-2 — the list the line under the budget board opens holds and sums what that line counts.
 *
 * The line ("N categories without an envelope · an amount") routes to its categories' month, and the
 * list asked for those categories with no scope of its own: the rows on an account the reader hid and
 * the rows left out of the totals were listed and summed in the foot, under a line that never counted
 * them. The line now sends `txn_scope=budget`; the list asks the board's scope (`budget_scope`) for its
 * rows and its foot alike, shows a chip that says so, and the chip takes it off. The server side is
 * `backend/tests/test_audit13_drl_budget_scope.py`.
 */
// The harness first: its mocks must stand before the table is imported.
import {
  lastFilter,
  nav,
  resetTable,
  WARM_UP_MS,
  warmUpTable,
} from "@/test/transaction-table-harness";
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { TransactionFilter } from "@/lib/types";

import { TransactionTable } from "./transaction-table";

const LINE = "txn_cats=cat_groceries&from=2026-06-01&to=2026-06-30&txn_scope=budget";

/** The filter the foot's summary was last asked with. */
function lastFootFilter(): TransactionFilter | undefined {
  const calls = vi.mocked(useApi.useTransactionSummary).mock.calls;
  return calls[calls.length - 1]?.[0] as TransactionFilter | undefined;
}

describe("TransactionTable — the budget's scope from the line under the board", () => {
  beforeAll(warmUpTable, WARM_UP_MS);

  beforeEach(() => {
    resetTable();
    vi.mocked(useApi.useTransactionSummary).mockClear();
  });

  it("asks the board's scope for the rows and the foot, and says so in a chip", async () => {
    nav.searchParams = new URLSearchParams(LINE);
    render(<TransactionTable />);
    await waitFor(() => expect(lastFilter?.budget_scope).toBe(true));
    expect(lastFilter?.category_ids).toEqual(["cat_groceries"]);
    expect(lastFootFilter()?.budget_scope).toBe(true);
    expect(screen.getByRole("button", { name: "As counted in Envelopes" })).toBeInTheDocument();
  });

  it("keeps the key in the address it writes back", async () => {
    nav.searchParams = new URLSearchParams(LINE);
    render(<TransactionTable />);
    await waitFor(() => {
      const written = nav.replace.mock.calls.map((c) => String(c[0])).join(" ");
      expect(written).toContain("txn_scope=budget");
    });
  });

  it("the chip takes the scope off, from the list, the foot and the address", async () => {
    const user = userEvent.setup({ delay: null });
    nav.searchParams = new URLSearchParams(LINE);
    render(<TransactionTable />);
    await user.click(await screen.findByRole("button", { name: "As counted in Envelopes" }));
    await waitFor(() => expect(lastFilter?.budget_scope).toBeUndefined());
    expect(lastFootFilter()?.budget_scope).toBeUndefined();
    expect(lastFilter?.category_ids).toEqual(["cat_groceries"]);
    await waitFor(() => {
      const last = nav.replace.mock.calls[nav.replace.mock.calls.length - 1];
      expect(String(last?.[0])).not.toContain("txn_scope");
      expect(String(last?.[0])).toContain("txn_cats=cat_groceries");
    });
  });

  it("Clear all takes it off too", async () => {
    const user = userEvent.setup({ delay: null });
    nav.searchParams = new URLSearchParams(LINE);
    render(<TransactionTable />);
    await screen.findByRole("button", { name: "As counted in Envelopes" });
    await user.click(screen.getAllByRole("button", { name: "Clear all" })[0]!);
    await waitFor(() => expect(lastFilter?.budget_scope).toBeUndefined());
    expect(screen.queryByRole("button", { name: "As counted in Envelopes" })).toBeNull();
  });

  it("control: a category link without the key asks no scope", async () => {
    nav.searchParams = new URLSearchParams("txn_cats=cat_groceries");
    render(<TransactionTable />);
    await waitFor(() => expect(lastFilter?.category_ids).toEqual(["cat_groceries"]));
    expect(lastFilter?.budget_scope).toBeUndefined();
    expect(screen.queryByRole("button", { name: "As counted in Envelopes" })).toBeNull();
  });
});
