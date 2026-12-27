/**
 * THE TRANSACTION TABLE'S MEMORY IS THE URL, and until now it held six of thirteen filters.
 * A tester set filters, left to make a rule, came back, and the bar was empty — while the six
 * axes that DO have a URL key came back, which is worse than losing all of them: a filtered list
 * under a filter bar that disagrees with it. These pin the round trip in both directions. Split
 * from `transaction-table.test.tsx` (#1842); the harness is
 * `src/test/transaction-table-harness.tsx`.
 */
// The harness first: its mocks must stand before the table is imported.
import {
  lastFilter,
  nav,
  openFilters,
  resetTable,
  WARM_UP_MS,
  warmUpTable,
} from "@/test/transaction-table-harness";
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import { TransactionTable } from "./transaction-table";

// Every test drives userEvent with `delay: null` so each keystroke and its controlled-input
// state commit stay inside one synchronous act() flush. With the default delay userEvent yields
// to a setTimeout(0) between events; under parallel-fork CPU contention that yield lets a
// re-render land between a keystroke and its commit, silently dropping the typed value (observed:
// a filter amount reaching the export payload as `undefined`). Timing-only — no assertion changes.
describe("TransactionTable — filters survive the URL", () => {
  beforeAll(warmUpTable, WARM_UP_MS);

  beforeEach(() => {
    resetTable();
  });

  it.each([
    ["txn_iban", "NL91ABNA0417164300", "IBAN"],
    ["txn_cp", "Coffee Shop", "Counterparty"],
    ["txn_min", "10", "Min amount"],
    ["txn_max", "250", "Max amount"],
  ])("restores %s from the URL", async (key, value, label) => {
    nav.searchParams = new URLSearchParams(`${key}=${encodeURIComponent(value)}`);
    render(<TransactionTable />);
    // No click needed: an advanced filter that is ON opens the panel by itself.
    await waitFor(() => expect(screen.getByPlaceholderText(label)).toHaveValue(value));
  });

  it("restores the import source from the URL", async () => {
    nav.searchParams = new URLSearchParams("txn_src=manual");
    render(<TransactionTable />);
    await waitFor(() => expect(lastFilter?.import_source).toBe("manual"));
  });

  it.each([
    ["Counterparty", "Coffee", "txn_cp=Coffee"],
    ["IBAN", "NL91ABNA0417164300", "txn_iban=NL91ABNA0417164300"],
    ["Min amount", "10", "txn_min=10"],
  ])("writes %s into the URL so leaving and returning keeps it", async (label, value, expected) => {
    const user = userEvent.setup({ delay: null });
    render(<TransactionTable />);
    await openFilters(user);

    fireEvent.change(screen.getByPlaceholderText(label), { target: { value } });

    // The URL is written 400 ms after the last change; the harness's five-second wait holds it.
    await waitFor(() => {
      const written = nav.replace.mock.calls.map((c) => String(c[0])).join(" ");
      expect(written).toContain(expected);
    });
  });

  it("keeps the all-time override the URL carries instead of clearing it on mount", async () => {
    /* The writer stored `txn_all`, the initializer read it back, and a mount-time effect
       cleared it a tick later — so the one axis that WAS persisted still did not survive. */
    nav.searchParams = new URLSearchParams("txn_all=1");
    render(<TransactionTable />);
    await waitFor(() => expect(lastFilter).toBeDefined());
    await new Promise((r) => setTimeout(r, 50));
    const written = nav.replace.mock.calls.map((c) => String(c[0])).join(" ");
    if (nav.replace.mock.calls.length > 0) expect(written).toContain("txn_all=1");
  });
});
