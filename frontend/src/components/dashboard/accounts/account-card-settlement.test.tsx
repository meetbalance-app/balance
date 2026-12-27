/**
 * A card's settlement account can be seen, changed and taken back from the card, and retyping an
 * account to a card asks for it (#413, #2048).
 *
 * BOTH DOORS WENT AWAY WITH #859. The account row in Settings showed the recorded IBAN with a
 * "change" and asked the question straight after a retype; when that row was removed neither moved
 * to the card. What was left opens the dialog only while the answer is MISSING, so once a
 * settlement account was recorded nothing could show it, change it or withdraw it, and a retype to
 * a card asked nothing.
 *
 * These assertions are about what opens and what is sent: the dialog by its heading, the request
 * by its body.
 */
import { cleanup } from "@testing-library/react";
import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AccountRead } from "@/lib/types";

const updates: Array<Record<string, unknown>> = [];
const outcome = { fail: false };

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));
vi.mock("@/components/ui/confirm-dialog", () => ({ useConfirm: () => vi.fn() }));

/* SPREAD THE REAL MODULE, as the sibling settings test does: the drawer reaches hooks a named list
   would miss. The mutation answers through the per-call options, which is where the retype's
   question is asked. */
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isFetching: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useInvestments: () => ({ data: [], isLoading: false }),
    useBalanceTrend: () => ({ data: [], isLoading: false }),
    useBalanceHistory: () => ({ data: [], isLoading: false }),
    useReconcile: () => ({ data: undefined, isLoading: false }),
    useTransactions: () => ({
      data: { items: [], total: 0, page: 1, page_size: 1000, pages: 1 },
      isLoading: false,
      isFetching: false,
    }),
    useSettlementCandidates: () => ({ data: [], isLoading: false }),
    useUpdateAccount: () => ({
      mutate: (
        vars: { id: string; body: Record<string, unknown> },
        opts?: { onSuccess?: () => void; onError?: () => void },
      ) => {
        updates.push(vars.body);
        if (outcome.fail) opts?.onError?.();
        else opts?.onSuccess?.();
      },
      isPending: false,
    }),
    useDeleteAccount: () => ({ mutate: vi.fn(), isPending: false }),
  };
});

import { AccountCard } from "./account-card";

const ISSUER = "NL99ICSB0000000099";
const DIALOG = /which payment settles this card\?/i;
const KNOWN = /settlement account NL99 ICSB 0000 0000 99 · change/i;

const account = (over: Partial<AccountRead>): AccountRead =>
  ({
    id: "acc_card",
    iban: "NL90ABNA0123456740",
    name: "Amex",
    balance: -250,
    currency: "EUR",
    is_active: true,
    is_manual: false,
    is_own_account: true,
    balance_source: "provider",
    balance_as_of: null,
    manual_account_kind: "card",
    account_kind_source: "bank",
    settlement_iban: null,
    savings_goal: null,
    savings_target_date: null,
    low_balance_threshold: null,
    last_synced: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...over,
  }) as AccountRead;

async function openDrawer() {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: /account settings/i }));
  return user;
}

const dialogHeading = () => screen.queryByRole("heading", { name: DIALOG });

beforeEach(() => {
  updates.length = 0;
  outcome.fail = false;
});
afterEach(cleanup);

describe("a recorded settlement account is on the card", () => {
  it("shows the grouped IBAN under the kind, and the line opens the dialog", async () => {
    render(<AccountCard account={account({ settlement_iban: ISSUER })} />);
    const user = await openDrawer();

    const line = screen.getByRole("button", { name: KNOWN });
    expect(dialogHeading()).toBeNull();
    await user.click(line);
    expect(await screen.findByRole("heading", { name: DIALOG })).toBeInTheDocument();
    expect(updates).toEqual([]);
  });

  it("takes the answer back with I don't know yet, which sends an empty IBAN", async () => {
    render(<AccountCard account={account({ settlement_iban: ISSUER })} />);
    const user = await openDrawer();
    await user.click(screen.getByRole("button", { name: KNOWN }));

    await user.click(await screen.findByRole("button", { name: /i don't know yet/i }));
    expect(updates).toEqual([{ settlement_iban: "" }]);
    expect(dialogHeading()).toBeNull();
  });

  it("shows no recorded line on a card without one, and the warning line is unchanged", async () => {
    render(<AccountCard account={account({ settlement_iban: null })} />);
    await openDrawer();

    expect(screen.queryByRole("button", { name: /· change/i })).toBeNull();
    expect(
      screen.getByRole("button", {
        name: "settlement account unknown — this spending counts twice",
      }),
    ).toBeInTheDocument();
  });

  it("shows no recorded line on an account that is not a card, though it keeps an IBAN", async () => {
    render(
      <AccountCard
        account={account({ manual_account_kind: "checking", settlement_iban: ISSUER })}
      />,
    );
    await openDrawer();

    expect(screen.getByRole("radiogroup", { name: /account kind/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /· change/i })).toBeNull();
  });

  it("shows a named payee when no IBAN is recorded, and the line opens the dialog (#2507)", async () => {
    render(
      <AccountCard
        account={account({
          is_manual: true,
          balance_source: "user",
          settlement_payee: "Chase Autopay",
        })}
      />,
    );
    const user = await openDrawer();

    await user.click(
      screen.getByRole("button", { name: /card payment to Chase Autopay · change/i }),
    );
    expect(await screen.findByRole("heading", { name: DIALOG })).toBeInTheDocument();
    expect(screen.getByLabelText(/payee of the card payment/i)).toHaveValue("Chase Autopay");
  });
});

describe("retyping an account to a card asks which payment settles it", () => {
  it("asks on a linked account once the new kind is saved", async () => {
    render(<AccountCard account={account({ manual_account_kind: "checking" })} />);
    const user = await openDrawer();
    expect(dialogHeading()).toBeNull();

    await user.click(screen.getByRole("radio", { name: /credit card/i }));
    expect(updates).toEqual([{ manual_account_kind: "card" }]);
    expect(await screen.findByRole("heading", { name: DIALOG })).toBeInTheDocument();
  });

  it("asks on an account kept by hand too", async () => {
    render(
      <AccountCard
        account={account({
          is_manual: true,
          balance_source: "user",
          manual_account_kind: "checking",
          account_kind_source: "user",
        })}
      />,
    );
    const user = await openDrawer();

    await user.click(screen.getByRole("radio", { name: /credit card/i }));
    expect(updates).toEqual([{ manual_account_kind: "card" }]);
    expect(await screen.findByRole("heading", { name: DIALOG })).toBeInTheDocument();
  });

  it("does not ask when a settlement account is already recorded", async () => {
    render(
      <AccountCard
        account={account({ manual_account_kind: "checking", settlement_iban: ISSUER })}
      />,
    );
    const user = await openDrawer();

    await user.click(screen.getByRole("radio", { name: /credit card/i }));
    expect(updates).toEqual([{ manual_account_kind: "card" }]);
    expect(dialogHeading()).toBeNull();
  });

  it("does not ask on a retype to another kind", async () => {
    render(<AccountCard account={account({ manual_account_kind: "checking" })} />);
    const user = await openDrawer();

    await user.click(screen.getByRole("radio", { name: /savings account/i }));
    expect(updates).toEqual([{ manual_account_kind: "savings" }]);
    expect(dialogHeading()).toBeNull();
  });

  it("does not ask when the retype failed", async () => {
    outcome.fail = true;
    render(<AccountCard account={account({ manual_account_kind: "checking" })} />);
    const user = await openDrawer();

    await user.click(screen.getByRole("radio", { name: /credit card/i }));
    expect(updates).toEqual([{ manual_account_kind: "card" }]);
    expect(dialogHeading()).toBeNull();
  });
});
