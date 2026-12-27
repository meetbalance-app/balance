/**
 * A pot lists which transfers moved it since the stand the reader stated (#1196).
 */
import { describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";

import * as useApi from "@/hooks/use-api";
import type { AccountMovement, AccountRead } from "@/lib/types";
import { formatEur } from "@/lib/utils";

import { MovedByTransfers } from "./moved-by-transfers";

vi.mock("@/hooks/use-api", () => ({
  useAccountMovements: vi.fn(),
}));

const pot = (over: Partial<AccountRead> = {}): AccountRead => ({
  id: "pot",
  iban: "NL02ABNA0123456789",
  name: "Spaarrekening",
  balance: 4750,
  currency: "EUR",
  is_active: true,
  hidden_by_user: false,
  is_manual: true,
  is_own_account: true,
  manual_account_kind: "savings",
  balance_source: "transfers",
  balance_as_of: "2026-09-01",
  account_kind_source: "user",
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: null,
  created_at: "2026-05-31T00:00:00Z",
  updated_at: "2026-09-15T15:38:00Z",
  ...over,
});

function mount(acc: AccountRead, rows: AccountMovement[] | undefined) {
  vi.mocked(useApi.useAccountMovements).mockReturnValue({
    data: rows,
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useAccountMovements>);
  render(<MovedByTransfers account={acc} />);
}

describe("MovedByTransfers", () => {
  it("lists the transfers since the stated stand, with the source and the pot's own amount", () => {
    mount(pot(), [
      {
        transaction_id: "t-two",
        date: "2026-09-12",
        amount: -40,
        currency: "EUR",
        source_account_id: "chk",
        source_account_name: "Betaalrekening",
        description: "Terug van spaarpot",
      },
      {
        transaction_id: "t-one",
        date: "2026-09-05",
        amount: 250,
        currency: "EUR",
        source_account_id: "chk",
        source_account_name: "Betaalrekening",
        description: "Naar spaarpot",
      },
    ]);
    expect(screen.getByText(/Moved by transfers since/)).toBeInTheDocument();
    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("from Betaalrekening");
    expect(items[0]).toHaveTextContent("40");
    expect(items[1]).toHaveTextContent("250");
    expect(useApi.useAccountMovements).toHaveBeenCalledWith("pot", true);
  });

  it("writes each move in the pot's own currency, as the server sends it (#2004)", () => {
    mount(pot({ currency: "USD" }), [
      {
        transaction_id: "t-usd",
        date: "2026-09-05",
        amount: 12.5,
        currency: "USD",
        source_account_id: "chk",
        source_account_name: "Checking",
        description: null,
      },
    ]);
    const [item] = screen.getAllByRole("listitem");
    expect(item!.textContent).toContain(formatEur(12.5, "row", "USD"));
    expect(item!.textContent).not.toContain(formatEur(12.5, "row", "EUR"));
  });

  it("says when nothing moved it since the stand", () => {
    mount(pot(), []);
    expect(screen.getByText(/No transfer has moved this account since/)).toBeInTheDocument();
  });

  it("renders nothing, and asks nothing, for an account the pass has not moved", () => {
    mount(pot({ balance_source: "user" }), undefined);
    expect(screen.queryByText(/Moved by transfers/)).toBeNull();
    expect(useApi.useAccountMovements).toHaveBeenCalledWith("pot", false);
  });

  it("renders nothing for a linked account", () => {
    mount(pot({ is_manual: false, balance_source: "provider" }), undefined);
    expect(screen.queryByText(/Moved by transfers/)).toBeNull();
  });
});
