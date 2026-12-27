/**
 * A pot the transfer pass moved says so, instead of "updated" (#1185).
 *
 * A manual account follows every transfer to or from a linked account (`balance_source:
 * "transfers"`). The card then read "updated 15 Sep" — an action of the reader's — over a figure
 * nobody typed, and the line under it said "Manually updated". The owner read six moved savings
 * balances as "the sync broke my savings accounts"; laid beside the bank, the arithmetic was
 * exact and the gap was interest and pot-to-pot transfers, which the app cannot see.
 */
import { describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";

import * as useApi from "@/hooks/use-api";
import type { AccountRead } from "@/lib/types";

import { AccountCard } from "./account-card";

vi.mock("@/hooks/use-api", () => ({
  useUpdateAccount: vi.fn(),
  useDeleteAccount: vi.fn(),
  useReconcile: vi.fn(),
  useBalanceHistory: vi.fn(),
  useBalanceTrend: vi.fn(),
  useInvestments: vi.fn(),
  useSettlementCandidates: vi.fn(),
  // The card reads the last sync's per-account verdict (#716); nothing failed in these cases.
  useSyncStatus: () => ({ data: undefined }),
  // And the panel's summary, for a currency with no rate (#2130); none here.
  useAccountsSummary: () => ({ data: undefined }),
  useRegionOptions: () => ({ data: undefined }),
}));

vi.mock("@/components/ui/confirm-dialog", () => ({
  useConfirm: () => vi.fn(),
}));

const pot = (over: Partial<AccountRead>): AccountRead => ({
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
  balance_as_of: null,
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

function mount(acc: AccountRead) {
  const mutation = { mutate: vi.fn(), isPending: false };
  const empty = { data: [], isLoading: false };
  vi.mocked(useApi.useUpdateAccount).mockReturnValue(
    mutation as unknown as ReturnType<typeof useApi.useUpdateAccount>,
  );
  vi.mocked(useApi.useDeleteAccount).mockReturnValue(
    mutation as unknown as ReturnType<typeof useApi.useDeleteAccount>,
  );
  vi.mocked(useApi.useReconcile).mockReturnValue({
    data: undefined,
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useReconcile>);
  vi.mocked(useApi.useBalanceHistory).mockReturnValue(
    empty as unknown as ReturnType<typeof useApi.useBalanceHistory>,
  );
  vi.mocked(useApi.useBalanceTrend).mockReturnValue({ data: [] } as unknown as ReturnType<
    typeof useApi.useBalanceTrend
  >);
  vi.mocked(useApi.useInvestments).mockReturnValue(
    empty as unknown as ReturnType<typeof useApi.useInvestments>,
  );
  vi.mocked(useApi.useSettlementCandidates).mockReturnValue(
    empty as unknown as ReturnType<typeof useApi.useSettlementCandidates>,
  );
  render(<AccountCard account={acc} />);
}

describe("a manual account the transfer pass moved", () => {
  it("says it was moved by a transfer, and what it cannot see", () => {
    mount(pot({}));
    expect(screen.getByText(/moved by a transfer/i)).toBeInTheDocument();
    expect(screen.queryByText(/^updated \d/i)).toBeNull();
    expect(screen.getByText(/follows transfers from your linked accounts/i)).toBeInTheDocument();
    expect(screen.queryByText("Updated manually")).toBeNull();
  });

  it("still says 'updated' when the reader typed the figure", () => {
    mount(pot({ balance_source: "user" }));
    expect(screen.getByText(/^updated \d/i)).toBeInTheDocument();
    expect(screen.queryByText(/moved by a transfer/i)).toBeNull();
    expect(screen.getByText("Updated manually")).toBeInTheDocument();
  });
});
