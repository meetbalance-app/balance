/**
 * THE SAVED PRESETS ARE WRITTEN WHEN THE READER CHANGES THEM, NOT WHEN THE TABLE MOUNTS (#2673).
 * The table wrote its list on every mount: a PUT on each dashboard load, and on a device whose
 * mirror was empty the empty list the state starts with went over the server's copy.
 */
// The harness first: its mocks must stand before the table is imported.
import { openFilters, resetTable, WARM_UP_MS, warmUpTable } from "@/test/transaction-table-harness";
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

const writePreference = vi.hoisted(() => vi.fn(async () => true));
vi.mock("@/lib/reader-prefs", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/reader-prefs")>()),
  writePreference,
}));

import { TransactionTable } from "./transaction-table";

const PRESET = {
  id: "preset_1",
  label: "Monthly",
  searchInput: "",
  selectedAccountIds: [],
  selectedCategoryIds: [],
  direction: "",
  qbIban: "",
  qbMerchant: "salary",
  qbMinAmount: "",
  qbMaxAmount: "",
};

describe("TransactionTable — the presets reach the server on a choice only (#2673)", () => {
  beforeAll(warmUpTable, WARM_UP_MS);

  beforeEach(() => {
    resetTable();
    writePreference.mockClear();
  });

  it("mounting with stored presets writes nothing; removing one writes the list", async () => {
    const user = userEvent.setup({ delay: null });
    window.localStorage.setItem("balance.txn.presets.v1", JSON.stringify([PRESET]));

    render(<TransactionTable />);
    await openFilters(user);
    await screen.findByRole("button", { name: "Monthly" });
    expect(writePreference).not.toHaveBeenCalled();

    await user.click(screen.getByTitle("Remove preset"));
    await waitFor(() => expect(writePreference).toHaveBeenCalledWith("txn.presets", "[]"));
  });

  it("mounting with no stored presets writes no empty list", async () => {
    window.localStorage.removeItem("balance.txn.presets.v1");
    render(<TransactionTable />);
    await screen.findAllByRole("button");
    expect(writePreference).not.toHaveBeenCalled();
  });
});
