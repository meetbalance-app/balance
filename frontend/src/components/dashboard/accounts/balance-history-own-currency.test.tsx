/**
 * A hand-kept account's balance history is written in the account's own currency (#2004).
 *
 * "Changes in balances" printed each correction and the balance it left in the base: a dollar pot
 * corrected by $250 read "+€250.00", and a dinar pot lost its third decimal.
 */
import { cleanup } from "@testing-library/react";
import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AccountRead } from "@/lib/types";
import { formatEur } from "@/lib/utils";

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));
vi.mock("@/components/ui/confirm-dialog", () => ({ useConfirm: () => vi.fn() }));

/* The real module spread, as `account-card-settings.test.tsx` does: the drawer reaches hooks a
   list by name would miss. */
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isFetching: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useInvestments: () => ({ data: [], isLoading: false }),
    useBalanceTrend: () => ({ data: [], isLoading: false }),
    useBalanceHistory: () => ({
      data: [
        {
          id: 1,
          account_id: "acc_kwd",
          old_balance: 1,
          new_balance: 1.234,
          delta: 0.234,
          reason: null,
          created_at: "2026-09-03T09:15:00",
        },
      ],
      isLoading: false,
    }),
    useReconcile: () => ({ data: undefined, isLoading: false }),
    useTransactions: () => ({
      data: { items: [], total: 0, page: 1, page_size: 1000, pages: 1 },
      isLoading: false,
      isFetching: false,
    }),
    useSettlementCandidates: () => ({ data: [], isLoading: false }),
    useUpdateAccount: () => ({ mutate: vi.fn(), isPending: false }),
    useDeleteAccount: () => ({ mutate: vi.fn(), isPending: false }),
  };
});

import { AccountCard } from "./account-card";

const POT = {
  id: "acc_kwd",
  iban: "NL91ABNA0417164300",
  name: "Dinar pot",
  balance: 9.999,
  currency: "KWD",
  is_active: true,
  is_manual: true,
  is_own_account: true,
  balance_source: "user",
  manual_account_kind: "savings",
  account_kind_source: "user",
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
} as unknown as AccountRead;

afterEach(cleanup);

describe("a hand-kept account's balance history (#2004)", () => {
  it("writes each correction and the balance it left in the account's currency", async () => {
    render(<AccountCard account={POT} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /account settings/i }));
    await user.click(screen.getByRole("button", { name: "Changes in balances" }));

    const text = document.body.textContent ?? "";
    expect(text).toContain(formatEur(0.234, "exact", "KWD"));
    expect(text).toContain(formatEur(1.234, "exact", "KWD"));
    expect(text).not.toContain(formatEur(1.234, "exact", "EUR"));
  });
});
