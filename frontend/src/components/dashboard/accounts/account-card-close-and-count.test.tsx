/**
 * Close an account and leave one out, on its own card (#1078, F21 and F41).
 *
 * The designer's answer of 20 September 2026: one place to tidy an account up, on its row in the
 * accounts panel. These pin what each control SENDS, because a switch that renders is not a switch
 * that saves, and what the card SAYS about an account that no longer counts: a closed account is
 * synced no more, so its line names the closing day and never warns that it is behind.
 */
import { cleanup } from "@testing-library/react";
import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AccountRead } from "@/lib/types";
import { countsToday } from "@/lib/account-counts";
import { todayIso } from "@/lib/dates";

const updates: Array<Record<string, unknown>> = [];

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));
vi.mock("@/components/ui/confirm-dialog", () => ({ useConfirm: () => async () => true }));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isFetching: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useInvestments: () => ({ data: [], isLoading: false }),
    useBalanceTrend: () => ({ data: [], isLoading: false }),
    useBalanceHistory: () => ({ data: [], isLoading: false }),
    useReconcile: () => ({ data: undefined, isLoading: false }),
    useSettlementCandidates: () => ({ data: [], isLoading: false }),
    useUpdateAccount: () => ({
      mutate: (vars: { id: string; body: Record<string, unknown> }) => updates.push(vars.body),
      isPending: false,
    }),
    useDeleteAccount: () => ({ mutate: vi.fn(), isPending: false }),
  };
});

import { AccountCard } from "./account-card";

const account = (over: Partial<AccountRead>): AccountRead =>
  ({
    id: "acc_old",
    iban: "NL91ABNA0417164300",
    name: "Oude rekening",
    balance: 300,
    currency: "EUR",
    is_active: true,
    hidden_by_user: false,
    is_manual: false,
    is_own_account: true,
    balance_source: "provider",
    balance_as_of: "2026-01-02",
    manual_account_kind: "checking",
    account_kind_source: "bank",
    settlement_iban: null,
    savings_goal: null,
    savings_target_date: null,
    low_balance_threshold: null,
    // Two months without a sync: an open account says it is behind.
    last_synced: "2026-01-02T08:00:00",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    counts_in: true,
    closed_on: null,
    ...over,
  }) as AccountRead;

async function openDrawer() {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: /account settings/i }));
  return user;
}

beforeEach(() => {
  updates.length = 0;
});
afterEach(cleanup);

describe("counted in, or left out (F41)", () => {
  it("leaves a counted account out, and says what that costs", async () => {
    render(<AccountCard account={account({})} />);
    const user = await openDrawer();

    const toggle = screen.getByRole("switch", { name: /counts in your figures/i });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await user.click(toggle);
    expect(updates).toEqual([{ counts_in: false }]);
  });

  it("counts a left-out account again, and its row says it is not counted", async () => {
    render(<AccountCard account={account({ counts_in: false })} />);
    expect(screen.getByText("Not counted in your figures")).toBeInTheDocument();
    const user = await openDrawer();

    const toggle = screen.getByRole("switch", { name: /counts in your figures/i });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    await user.click(toggle);
    expect(updates).toEqual([{ counts_in: true }]);
  });
});

describe("closed, and reopened (F21)", () => {
  it("closes on the day it shows, today unless the reader picks another", async () => {
    render(<AccountCard account={account({})} />);
    const user = await openDrawer();

    await user.click(screen.getByRole("button", { name: /^close$/i }));
    expect(updates).toEqual([{ closed_on: todayIso() }]);
  });

  it("names the closing day where the sync's age stood, never warns, and reopens", async () => {
    render(<AccountCard account={account({ closed_on: "2026-02-28" })} />);
    expect(screen.getByText(/closed/i, { selector: ".label-micro" })).toBeInTheDocument();
    expect(document.querySelector(".label-micro.text-warn")).toBeNull();
    const user = await openDrawer();

    await user.click(screen.getByRole("button", { name: /reopen/i }));
    expect(updates).toEqual([{ closed_on: null }]);
  });

  it("the control: an open account two months unsynced does warn", () => {
    render(<AccountCard account={account({})} />);
    expect(document.querySelector(".label-micro.text-warn")).not.toBeNull();
  });
});

describe("what counts today", () => {
  it("is an active account, not hidden, counted in and open", () => {
    expect(countsToday(account({}))).toBe(true);
    expect(countsToday(account({ counts_in: false }))).toBe(false);
    expect(countsToday(account({ closed_on: "2026-02-28" }))).toBe(false);
    expect(countsToday(account({ hidden_by_user: true }))).toBe(false);
    expect(countsToday(account({ is_active: false }))).toBe(false);
    // A row from before the two fields counts, as the server reads its defaults.
    expect(countsToday(account({ counts_in: undefined, closed_on: undefined }))).toBe(true);
  });
});
