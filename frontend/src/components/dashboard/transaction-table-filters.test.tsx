/**
 * THE TRANSACTION TABLE'S FILTERS: the chips, the quick filters and the presets. Split from
 * `transaction-table.test.tsx` (#1842); the harness is
 * `src/test/transaction-table-harness.tsx`.
 */
// The harness first: its mocks must stand before the table is imported.
import { openFilters, resetTable, WARM_UP_MS, warmUpTable } from "@/test/transaction-table-harness";
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import { TransactionTable } from "./transaction-table";

// Every test drives userEvent with `delay: null` so each keystroke and its controlled-input
// state commit stay inside one synchronous act() flush. With the default delay userEvent yields
// to a setTimeout(0) between events; under parallel-fork CPU contention that yield lets a
// re-render land between a keystroke and its commit, silently dropping the typed value (observed:
// a filter amount reaching the export payload as `undefined`). Timing-only — no assertion changes.
describe("TransactionTable — the filters", () => {
  beforeAll(warmUpTable, WARM_UP_MS);

  beforeEach(() => {
    resetTable();
  });

  it("loads and deletes local presets", async () => {
    const user = userEvent.setup({ delay: null });

    window.localStorage.setItem(
      "balance.txn.presets.v1",
      JSON.stringify([
        {
          id: "preset_1",
          label: "Maandfilter",
          searchInput: "",
          selectedAccountIds: [],
          selectedCategoryIds: [],
          direction: "",
          qbIban: "",
          qbMerchant: "salary",
          qbMinAmount: "",
          qbMaxAmount: "",
        },
      ]),
    );

    render(<TransactionTable />);

    await openFilters(user);

    const presetButton = await screen.findByRole("button", { name: "Maandfilter" });
    expect(presetButton).toBeInTheDocument();

    await user.click(screen.getByTitle("Remove preset"));
    expect(screen.queryByText("Maandfilter")).not.toBeInTheDocument();
  });

  it("supports chip removal for selected account and category filters", async () => {
    const user = userEvent.setup({ delay: null });
    render(<TransactionTable />);

    await openFilters(user);

    await user.click(screen.getByText(/Accounts \(0\)/));
    /* THE CHECKBOX, named — not "whatever is labelled Checking account". Since the row's account
       pill became a mark with the account name as its accessible name, that label appears twice
       on this screen and the loose query matched both. Naming the role says which one this step
       is actually clicking. */
    await user.click(screen.getByRole("checkbox", { name: /Checking account/ }));

    // The category filter is the one picker with ticks (her answer A2): tick, then Done.
    await user.click(screen.getByText(/Categories \(0\)/));
    const picker = await screen.findByRole("dialog", { name: /choose a category/i });
    fireEvent.click(within(picker).getByRole("checkbox", { name: /Groceries|Boodschappen/ }));
    await user.click(within(picker).getByRole("button", { name: "Done" }));

    const accountChip = await screen.findByRole("button", {
      name: /Account: Checking account/,
    });
    await screen.findByRole("button", { name: /Category: Boodschappen/ });

    await user.click(accountChip);

    await waitFor(() => {
      expect(
        screen.queryByRole("button", { name: /Account: Checking account/ }),
      ).not.toBeInTheDocument();
    });

    expect(screen.getByRole("button", { name: /Category: Boodschappen/ })).toBeInTheDocument();
  });

  it("a quick filter that only the count knew about still offers a way back", async () => {
    const user = userEvent.setup({ delay: null });
    render(<TransactionTable />);

    await openFilters(user);
    await user.click(screen.getByRole("button", { name: "Subscriptions" }));

    // The badge said something was on; these two say WHAT, and how to undo it. `All`, because the
    // repaired state offers Clear-all twice — once in the toolbar and once at the end of the chip
    // row — and this test is about the row existing, not about how many exits it has.
    expect((await screen.findAllByRole("button", { name: /Clear all/i })).length).toBeGreaterThan(
      0,
    );
    expect(screen.getAllByRole("button", { name: "Subscriptions" }).length).toBeGreaterThan(1);
  });

  it("a stored preset restores the quick filters, and an old one clears them", async () => {
    const user = userEvent.setup({ delay: null });

    window.localStorage.setItem(
      "balance.txn.presets.v1",
      JSON.stringify([
        {
          id: "preset_subs",
          label: "Abonnementen",
          searchInput: "",
          selectedAccountIds: [],
          selectedCategoryIds: [],
          direction: "",
          qbIban: "",
          qbMerchant: "",
          qbMinAmount: "",
          qbMaxAmount: "",
          onlySubscriptions: true,
        },
        {
          id: "preset_old",
          label: "Oude vorm",
          searchInput: "",
          selectedAccountIds: [],
          selectedCategoryIds: [],
          direction: "",
          qbIban: "",
          qbMerchant: "salary",
          qbMinAmount: "",
          qbMaxAmount: "",
        },
      ]),
    );

    render(<TransactionTable />);
    await openFilters(user);

    await user.click(await screen.findByRole("button", { name: "Abonnementen" }));
    // The chip row is what says a filter is on; the quick-filter button is the other "Subscriptions".
    await waitFor(() => {
      expect(screen.getAllByRole("button", { name: "Subscriptions" }).length).toBeGreaterThan(1);
    });

    // A set recorded without the field describes a state without it.
    await user.click(screen.getByRole("button", { name: "Oude vorm" }));
    await waitFor(() => {
      expect(screen.getAllByRole("button", { name: "Subscriptions" })).toHaveLength(1);
    });
  });
});
