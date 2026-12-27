/**
 * The account card names what the last sync could not do for THIS account (#716).
 *
 * `SyncStatus.account_errors` is per account and no screen read it — `grep account_errors
 * frontend/src` gave 0 — so a bank whose link lapsed sat under "updated 3 days ago" while the
 * rest of the board refreshed. Both branches, because "show nothing" also passes on a card that
 * never reads the field.
 */
import { describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";

import * as useApi from "@/hooks/use-api";
import type { AccountRead, SyncStatus } from "@/lib/types";

import { AccountCard } from "./account-card";

vi.mock("@/hooks/use-api", () => ({
  useUpdateAccount: vi.fn(),
  useDeleteAccount: vi.fn(),
  useReconcile: vi.fn(),
  useBalanceHistory: vi.fn(),
  useBalanceTrend: vi.fn(),
  useInvestments: vi.fn(),
  useSettlementCandidates: vi.fn(),
  useSyncStatus: vi.fn(),
  useAccountsSummary: () => ({ data: undefined }),
  useRegionOptions: () => ({ data: undefined }),
}));

vi.mock("@/components/ui/confirm-dialog", () => ({
  useConfirm: () => vi.fn(),
}));

const linked = (over: Partial<AccountRead> = {}): AccountRead => ({
  id: "acc-abn",
  iban: "NL02ABNA0123456789",
  name: "Betaalrekening",
  balance: 1200,
  currency: "EUR",
  is_active: true,
  hidden_by_user: false,
  is_manual: false,
  is_own_account: true,
  manual_account_kind: null,
  balance_source: "provider",
  balance_as_of: null,
  account_kind_source: "bank",
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  // Naive UTC, as the API sends it: no zone on the stamp.
  last_synced: "2026-09-12T06:00:00",
  created_at: "2026-05-31T00:00:00Z",
  updated_at: "2026-09-12T06:00:00Z",
  ...over,
});

function mount(acc: AccountRead, accountErrors: Record<string, string> | undefined) {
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
  const status = { account_errors: accountErrors, is_syncing: false } as unknown as SyncStatus;
  vi.mocked(useApi.useSyncStatus).mockReturnValue({ data: status } as unknown as ReturnType<
    typeof useApi.useSyncStatus
  >);
  render(<AccountCard account={acc} />);
}

describe("the card names the last sync's failure for this account", () => {
  it("a lapsed link reads as lapsed, with the loop's own words under it", () => {
    mount(linked(), {
      "acc-abn": "session_expired: consent for ABN AMRO lapsed on 2026-08-30; link the bank again",
    });
    expect(screen.getByText(/bank link lapsed/i)).toBeInTheDocument();
    expect(screen.queryByText(/^updated /i)).toBeNull();
    expect(screen.getByRole("note")).toHaveTextContent("consent for ABN AMRO lapsed on 2026-08-30");
  });

  it("a provider refusal reads as the bank not answering, quoting the provider", () => {
    mount(linked(), {
      "acc-abn":
        'provider_error: Enable Banking API error 401 for /accounts: {"code":401,"message":"Wrong signature"}',
    });
    expect(screen.getByText(/the bank did not answer this account/i)).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("Wrong signature");
  });

  it("transactions a later sync does not fetch read as missing, not as retried (#1776)", () => {
    mount(linked(), {
      "acc-abn":
        "transactions_missing: the bank refused the window from 2026-05-01 and listed transactions from 2026-07-02 only",
    });
    expect(screen.getByText(/^some transactions missing$/i)).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("listed transactions from 2026-07-02 only");
  });

  it("another account's failure is not this card's", () => {
    mount(linked(), { "acc-other": "database_error" });
    expect(screen.queryByText(/sync failed|did not answer|lapsed/i)).toBeNull();
    expect(screen.queryByRole("note")).toBeNull();
    expect(screen.getByText(/^updated /i)).toBeInTheDocument();
  });

  it("no errors means nothing is shown", () => {
    mount(linked(), undefined);
    expect(screen.queryByRole("note")).toBeNull();
    expect(screen.getByText(/^updated /i)).toBeInTheDocument();
  });

  it("a hand-kept account never reads a sync failure, whatever the status says", () => {
    mount(linked({ id: "pot", is_manual: true, manual_account_kind: "savings" }), {
      pot: "database_error",
    });
    expect(screen.queryByText(/sync failed/i)).toBeNull();
  });
});

/* #1399: the bank delivered the transactions and refused the balance. The card kept the last
   figure, so it has to say how old that figure is: while the server still holds the note, and
   after a restart, when only the two dates on the row are left. Her answer C9 of 25 September 2026
   made the line shorter — "saldo van 10 sep." where "updated" stood — and put the reason in its
   tooltip: "De bank gaf vandaag geen saldo." */
describe("a balance older than the sync says its date", () => {
  /** Naive UTC, as the API sends it, for a sync that ran today. */
  const syncedNow = () => new Date().toISOString().slice(0, 19);

  it("a refused balance reads as the day of the figure the card still shows", () => {
    mount(linked({ balance_as_of: "2026-09-10" }), {
      "acc-abn": "balance_unavailable: status=500 code=ASPSP_ERROR at 2026-09-12T06:00Z",
    });
    expect(screen.getByText(/^balance of .*10/i)).toBeInTheDocument();
    // Shorter, her answer: the refusal no longer leads the line.
    expect(screen.queryByText(/bank sent no balance|value as of/i)).toBeNull();
    expect(screen.queryByText(/^updated /i)).toBeNull();
    expect(screen.getByRole("note")).toHaveTextContent("status=500 code=ASPSP_ERROR");
  });

  it("says why in the line's tooltip, on the day of the sync that brought no balance", () => {
    mount(linked({ balance_as_of: "2026-09-10", last_synced: syncedNow() }), {
      "acc-abn": "balance_unavailable: status=500 code=ASPSP_ERROR at 2026-09-12T06:00Z",
    });
    expect(screen.getByText(/^balance of .*10/i)).toHaveAttribute(
      "title",
      "The bank gave no balance today.",
    );
  });

  it("keeps the tooltip off on a later day, where her 'today' would no longer be true", () => {
    mount(linked({ balance_as_of: "2026-09-10" }), {
      "acc-abn": "balance_unavailable: status=500 code=ASPSP_ERROR at 2026-09-12T06:00Z",
    });
    expect(screen.getByText(/^balance of .*10/i)).not.toHaveAttribute("title");
  });

  it("after a restart the note is gone and the dates still say it, the reason too", () => {
    mount(linked({ balance_as_of: "2026-09-10", last_synced: syncedNow() }), undefined);
    expect(screen.getByText(/^balance of .*10/i)).toHaveAttribute(
      "title",
      "The bank gave no balance today.",
    );
    expect(screen.queryByText(/^updated /i)).toBeNull();
  });

  it("a figure stated on the day of the sync still reads as updated", () => {
    mount(linked({ balance_as_of: "2026-09-12" }), undefined);
    expect(screen.getByText(/^updated /i)).toBeInTheDocument();
    expect(screen.queryByText(/balance of/i)).toBeNull();
  });
});
