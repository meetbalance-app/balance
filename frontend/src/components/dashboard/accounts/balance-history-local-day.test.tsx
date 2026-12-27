import { cleanup } from "@testing-library/react";
import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AccountRead } from "@/lib/types";
import { formatDate } from "@/lib/utils";

/**
 * A HAND-KEPT ACCOUNT'S CHANGES ARE DATED BY THE INSTALLATION'S DAY (#1973). The list cut the
 * server's stamp at its "T", and the stamp is naive UTC: a balance typed at half past midnight in
 * Amsterdam was listed under the day before.
 */

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

vi.mock("@/components/ui/confirm-dialog", () => ({ useConfirm: () => vi.fn() }));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isFetching: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useInvestments: () => ({ data: [], isLoading: false }),
    useBalanceTrend: () => ({ data: [], isLoading: false }),
    // 22:30 UTC on the 21st is 00:30 on the 22nd in Amsterdam.
    useBalanceHistory: () => ({
      data: [{ id: 1, created_at: "2026-09-21T22:30:00", delta: 25, new_balance: 125 }],
      isLoading: false,
    }),
    useTransactions: () => ({
      data: { items: [], total: 0, page: 1, page_size: 1000, pages: 1 },
      isLoading: false,
      isFetching: false,
    }),
  };
});

import { AccountCard } from "./account-card";

const MANUAL = {
  id: "acc_cash",
  iban: "2d2d2d2d-1111-2222-3333-444444444444",
  name: "Cash",
  balance: 125,
  currency: "EUR",
  is_active: true,
  is_manual: true,
  is_own_account: true,
  balance_source: "manual",
  manual_account_kind: "cash",
  account_kind_source: "user",
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-09-21T22:30:00",
} as unknown as AccountRead;

afterEach(cleanup);

describe("the balance changes of a hand-kept account", () => {
  it("lists a change under the installation's day it was made", async () => {
    render(<AccountCard account={MANUAL} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /account settings/i }));
    await user.click(await screen.findByRole("button", { name: /changes in balances/i }));

    expect(await screen.findByText(formatDate("2026-09-22"))).toBeInTheDocument();
    expect(screen.queryByText(formatDate("2026-09-21"))).toBeNull();
  });
});
