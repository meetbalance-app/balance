import { cleanup } from "@testing-library/react";
import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import type { AccountRead } from "@/lib/types";

/**
 * THE BALANCE CHECK SPEAKS THE ACCOUNT'S CURRENCY, AND SAYS WHY IT CANNOT RUN. Both figures in the
 * panel are in the account's own currency, and they were printed with a euro sign. And since
 * #1727 the server refuses the check with 409 when a currency on the account has no rate: the
 * panel then stayed empty, with nothing to say why.
 */

const state = {
  reconcile: { data: undefined, isLoading: false, error: null } as Record<string, unknown>,
};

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
    useBalanceHistory: () => ({ data: [], isLoading: false }),
    useReconcile: () => state.reconcile,
    useTransactions: () => ({
      data: { items: [], total: 0, page: 1, page_size: 1000, pages: 1 },
      isLoading: false,
      isFetching: false,
    }),
  };
});

import { AccountCard } from "./account-card";

const account = (over: Partial<AccountRead>): AccountRead =>
  ({
    id: "acc_usd",
    iban: "NL91ABNA0417164300",
    name: "Dollar account",
    balance: 500,
    currency: "USD",
    is_active: true,
    is_manual: false,
    is_own_account: true,
    balance_source: "provider",
    manual_account_kind: null,
    account_kind_source: "bank",
    settlement_iban: null,
    savings_goal: null,
    savings_target_date: null,
    low_balance_threshold: null,
    last_synced: "2026-08-24T06:00:00Z",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...over,
  }) as AccountRead;

async function openBalanceCheck() {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: /account settings/i }));
  await user.click(await screen.findByRole("button", { name: /balance check/i }));
}

beforeEach(() => {
  state.reconcile = { data: undefined, isLoading: false, error: null };
});
afterEach(cleanup);

describe("the balance check", () => {
  it("prints both figures and the difference in the account's own currency", async () => {
    state.reconcile = {
      data: { stored_balance: 500, derived_balance: 300, difference: 200 },
      isLoading: false,
      error: null,
    };
    render(<AccountCard account={account({})} />);
    await openBalanceCheck();

    const panel = screen.getByText(/stored balance/i).closest("div.space-y-1\\.5");
    expect(panel, "the panel with the three rows").not.toBeNull();
    expect(panel!.textContent).not.toContain("€");
    expect(panel!.textContent).toMatch(/\$/);
  });

  it("calls a dinar account three fils off not reconciled, and an exact zero reconciled (#1850)", async () => {
    state.reconcile = {
      data: { stored_balance: 1.5, derived_balance: 1.497, difference: 0.003 },
      isLoading: false,
      error: null,
    };
    render(<AccountCard account={account({ currency: "KWD" })} />);
    await openBalanceCheck();
    expect(screen.queryByText("Balance is correct")).toBeNull();
    cleanup();

    state.reconcile = {
      data: { stored_balance: 1.5, derived_balance: 1.5, difference: 0 },
      isLoading: false,
      error: null,
    };
    render(<AccountCard account={account({ currency: "KWD" })} />);
    await openBalanceCheck();
    expect(screen.getByText("Balance is correct")).toBeInTheDocument();
  });

  it("says why it cannot run when a currency has no rate", async () => {
    state.reconcile = {
      data: undefined,
      isLoading: false,
      error: new ApiError(409, "No exchange rate for XAU."),
    };
    render(<AccountCard account={account({})} />);
    await openBalanceCheck();

    const reason = document.querySelector("[data-reconcile-unavailable]");
    expect(reason, "an empty panel says nothing").not.toBeNull();
    expect(reason!.textContent).toMatch(/no exchange rate/i);
  });
});
