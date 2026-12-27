/**
 * WHAT THE TRANSACTION TABLE'S SEARCH BOX AND AMOUNT BOXES READ: the syntax, a comma amount, and
 * a refusal of one it cannot read. Split from `transaction-table.test.tsx` (#1842); the harness
 * is `src/test/transaction-table-harness.tsx`.
 *
 * A TEXT WHOSE KEYSTROKES ARE NOT THE POINT IS PASTED (#1842). Typing 64 characters re-rendered
 * the whole table 64 times, and under a full run's load that one test took 16 s of its 20. Where
 * a test is about what a box READS, the text arrives in one paste; the keystroke that drops a
 * refusal is still typed.
 */
// The harness first: its mocks must stand before the table is imported.
import {
  lastFilter,
  openFilters,
  resetTable,
  WARM_UP_MS,
  warmUpTable,
} from "@/test/transaction-table-harness";
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import { TransactionTable } from "./transaction-table";

// Every test drives userEvent with `delay: null` so each keystroke and its controlled-input
// state commit stay inside one synchronous act() flush. With the default delay userEvent yields
// to a setTimeout(0) between events; under parallel-fork CPU contention that yield lets a
// re-render land between a keystroke and its commit, silently dropping the typed value (observed:
// a filter amount reaching the export payload as `undefined`). Timing-only — no assertion changes.
describe("TransactionTable — what the search box reads", () => {
  beforeAll(warmUpTable, WARM_UP_MS);

  beforeEach(() => {
    resetTable();
  });

  it("reads a comma bound typed into the search box instead of searching it as a word (#1389)", async () => {
    /* `amount>12,50` failed a points-only pattern and went to the server as a word, which matched
       nothing, and the bound was gone without a sign. */
    const user = userEvent.setup({ delay: null });
    render(<TransactionTable />);

    await user.click(screen.getByPlaceholderText(/^Search by/));
    await user.paste("amount>12,50");

    await waitFor(() => expect(lastFilter?.min_amount).toBe(12.5));
    expect(lastFilter?.search).toBeUndefined();
  });

  it("parses syntax filters into API filter payload", async () => {
    const user = userEvent.setup({ delay: null });
    render(<TransactionTable />);

    await openFilters(user);

    const searchInput = screen.getByPlaceholderText("Search by name, amount, date or IBAN…");

    await user.click(searchInput);
    await user.paste("iban:nl91abna0417164300 amount>10 amount<250 merchant:ah lunch");

    await waitFor(() => {
      expect(lastFilter?.account_iban).toBe("NL91ABNA0417164300");
      expect(lastFilter?.min_amount).toBe(10);
      expect(lastFilter?.max_amount).toBe(250);
    });

    expect(lastFilter?.search).toContain("ah");
    expect(lastFilter?.search).toContain("lunch");
  });

  it("reads a comma amount in the filter, and refuses one it cannot read under its box", async () => {
    /* Her answer B1 of 24 September 2026. The box used `Number()`, so "12,50" was NaN and the
       bound silently fell out of the query while the list showed everything. */
    const user = userEvent.setup({ delay: null });
    render(<TransactionTable />);
    await openFilters(user);

    const min = screen.getByPlaceholderText("Min amount");
    await user.click(min);
    await user.paste("12,50");
    await waitFor(() => expect(lastFilter?.min_amount).toBe(12.5));

    await user.clear(min);
    await user.paste("twaalf");
    await user.tab();

    const refusal = screen.getByText("I can't read that amount.");
    expect(refusal).toHaveAttribute("role", "alert");
    expect(min).toHaveAttribute("aria-invalid", "true");
    expect(min).toHaveAttribute("aria-describedby", refusal.id);
    expect(min).toHaveValue("twaalf");
    expect(lastFilter?.min_amount).toBeUndefined();

    await user.type(min, "x");
    expect(screen.queryByText("I can't read that amount.")).toBeNull();
  });

  it("drops the refusal when something else rewrites the box", async () => {
    // A refused box that a preset, a chip or "clear" then fills or empties no longer holds the
    // text the sentence is about: the sentence goes with it.
    const user = userEvent.setup({ delay: null });
    render(<TransactionTable />);
    await openFilters(user);
    const min = screen.getByPlaceholderText("Min amount");
    await user.click(min);
    await user.paste("twaalf");
    await user.tab();
    expect(screen.getByText("I can't read that amount.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /clear/i }));
    expect(screen.queryByText("I can't read that amount.")).toBeNull();
    expect(screen.getByPlaceholderText("Min amount")).not.toHaveAttribute("aria-invalid");
  });
});
