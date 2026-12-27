/**
 * What the reader hid, and the way back (#579, the UI from #1073).
 *
 * Nothing hidden → nothing drawn. Something hidden → one line with the count and a switch; the
 * rows only once the switch is on; Restore on a row sends `hidden_by_user: false` for that account.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { AccountRead } from "@/lib/types";

const updateMutate = vi.fn();
let listed: AccountRead[] = [];

vi.mock("@/hooks/use-api", () => ({
  useAccountsIncludingHidden: () => ({ data: listed, isLoading: false }),
  useUpdateAccount: () => ({ mutate: updateMutate, isPending: false }),
}));

import { HiddenAccountsSection } from "./hidden-accounts-section";

const account = (over: Partial<AccountRead>): AccountRead =>
  ({
    id: "acc_1",
    iban: "NL91TEST0000000001",
    name: "Betaalrekening",
    balance: 1000,
    balance_source: "provider",
    currency: "EUR",
    is_active: true,
    hidden_by_user: false,
    is_manual: false,
    is_own_account: true,
    manual_account_kind: null,
    account_kind_source: null,
    settlement_iban: null,
    savings_goal: null,
    savings_target_date: null,
    low_balance_threshold: null,
    last_synced: "2026-08-01T10:00:00Z",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...over,
  }) as AccountRead;

describe("the hidden-accounts section", () => {
  it("draws nothing while nothing is hidden", () => {
    listed = [account({})];
    const { container } = render(<HiddenAccountsSection />);
    expect(container.textContent).toBe("");
  });

  it("names the count, shows the rows only behind the switch, and restores one row", () => {
    listed = [
      account({}),
      account({ id: "acc_h1", name: "Spaar", hidden_by_user: true, balance: 250 }),
      account({ id: "acc_h2", name: "Contant", hidden_by_user: true, is_manual: true }),
    ];
    render(<HiddenAccountsSection />);
    expect(screen.getByText("2 hidden accounts")).toBeInTheDocument();
    expect(screen.queryByTestId("hidden-accounts")).toBeNull();

    fireEvent.click(screen.getByRole("switch", { name: "Show hidden accounts" }));
    expect(screen.getByTestId("hidden-accounts")).toBeInTheDocument();
    expect(screen.getByText("Spaar")).toBeInTheDocument();
    expect(screen.queryByText("Betaalrekening")).toBeNull();

    const restore = screen.getAllByRole("button", { name: /Restore/ })[0];
    expect(restore).toBeDefined();
    fireEvent.click(restore as HTMLElement);
    expect(updateMutate).toHaveBeenCalledWith({ id: "acc_h1", body: { hidden_by_user: false } });
  });
});
