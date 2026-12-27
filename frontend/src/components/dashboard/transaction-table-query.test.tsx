/**
 * WHAT THE TRANSACTION TABLE ASKS THE LIST FOR: a typed search once the typing rests (#1389), a
 * suggestion picked by keyboard, the export of what is filtered, and the sort. The typing is the
 * point here, so it is typed. Split from `transaction-table.test.tsx` (#1842); the harness is
 * `src/test/transaction-table-harness.tsx`.
 */
// The harness first: its mocks must stand before the table is imported.
import {
  exportCsvMock,
  lastFilter,
  openFilters,
  resetTable,
  searchesSent,
  WARM_UP_MS,
  warmUpTable,
} from "@/test/transaction-table-harness";
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import type { TransactionFilter } from "@/lib/types";

import { TransactionTable } from "./transaction-table";

// Every test drives userEvent with `delay: null` so each keystroke and its controlled-input
// state commit stay inside one synchronous act() flush. With the default delay userEvent yields
// to a setTimeout(0) between events; under parallel-fork CPU contention that yield lets a
// re-render land between a keystroke and its commit, silently dropping the typed value (observed:
// a filter amount reaching the export payload as `undefined`). Timing-only — no assertion changes.
describe("TransactionTable — what the list is asked for", () => {
  beforeAll(warmUpTable, WARM_UP_MS);

  beforeEach(() => {
    resetTable();
  });

  it("asks for a typed search once the typing rests, not for every letter (#1389)", async () => {
    const user = userEvent.setup({ delay: null });
    render(<TransactionTable />);

    await user.type(screen.getByPlaceholderText(/^Search by/), "heijn");

    await waitFor(() => expect(lastFilter?.search).toBe("heijn"));
    // Each letter used to send a count and a page: "h", "he", "hei" and on.
    expect(searchesSent).not.toContain("hei");
  });

  it("supports keyboard-first suggestion selection", async () => {
    const user = userEvent.setup({ delay: null });
    render(<TransactionTable />);

    await openFilters(user);

    const searchInput = screen.getByPlaceholderText("Search by name, amount, date or IBAN…");

    await user.type(searchInput, "co");
    // The suggestions wait on a debounced search; under a full coverage run a second was not enough.
    await screen.findByRole("button", { name: "Coffee Shop" }, { timeout: 5000 });

    await user.keyboard("{ArrowDown}{Enter}");

    expect(searchInput).toHaveValue("Coffee Shop");
  });

  it("exports CSV with currently active filters", async () => {
    const user = userEvent.setup({ delay: null });
    render(<TransactionTable />);

    await openFilters(user);

    await user.type(screen.getByPlaceholderText("Counterparty"), "C");
    await user.type(screen.getByPlaceholderText("Min amount"), "5");
    await user.type(screen.getByPlaceholderText("Max amount"), "5");
    await user.click(screen.getByRole("button", { name: "Expenses" }));
    // The export takes the list's own filter, and a typed search reaches it once the typing rests.
    await waitFor(() => expect(lastFilter?.search).toContain("C"));

    await user.click(screen.getByRole("button", { name: /CSV/i }));

    expect(exportCsvMock).toHaveBeenCalledTimes(1);

    // calls[0] is guaranteed by the toHaveBeenCalledTimes(1) assertion above
    const payload = exportCsvMock.mock.calls[0]![0] as TransactionFilter;
    expect(payload).toEqual(
      expect.objectContaining({
        direction: "debit",
        min_amount: 5,
        max_amount: 5,
        search: expect.stringContaining("C"),
      }),
    );
  });

  it("offers best match in the sort, and the date stays the default (#1389)", async () => {
    // Her answer of 25 September 2026: "Standaard op datum; Beste match als keuze in de sortering."
    const user = userEvent.setup({ delay: null });
    render(<TransactionTable />);
    expect(lastFilter?.sort_by).toBeUndefined();

    await openFilters(user);
    await user.click(screen.getByRole("combobox", { name: "Sort" }));
    await user.click(await screen.findByRole("option", { name: "Sort by best match" }));

    await waitFor(() => expect(lastFilter?.sort_by).toBe("best_match"));
  });
});
