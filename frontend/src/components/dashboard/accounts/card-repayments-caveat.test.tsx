/**
 * A hand-kept card whose balance is only its repayments says so, and only then (#550 · #594).
 *
 * Nothing syncs a card you keep by hand, so its purchases never arrive. Record the monthly
 * repayments and the balance climbs with every one of them while the spending they settled is
 * nowhere — the figure stops being what you owe, and net worth carries it as money held. The help
 * has always said the balance is yours to keep current; it was reachable from nowhere.
 *
 * A STATE, NEVER AN AMOUNT, which is what most of these assertions are about. The condition has
 * four parts — hand-kept, kind `card`, a balance above zero, and no expense EVER recorded — and
 * this file removes each one in turn. No euro bound anywhere: one would fire on a legitimately
 * prepaid card and miss a small one.
 *
 * WHAT IT DOES NOT CHECK: whether the reader really has spent the money. Nothing can — the
 * purchases either reached the app or they did not. The clause says the balance is not what is
 * owed, and these assertions are about when the app is entitled to say even that.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import type { AccountRead } from "@/lib/types";

const CARD: AccountRead = {
  id: "acc_card",
  iban: "NL90ABNA0123456740",
  name: "Amex",
  balance: 30000,
  balance_source: "user",
  currency: "EUR",
  is_active: true,
  is_manual: true,
  is_own_account: true,
  manual_account_kind: "card",
  account_kind_source: "user",
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
} as AccountRead;

const state = {
  account: CARD,
  /** What `GET /transactions?direction=debit` reports: how many expenses this card has ever seen. */
  debits: 0 as number | undefined,
};

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useInvestments: () => ({ data: [], isLoading: false }),
    useBalanceTrend: () => ({ data: [] }),
    useBalanceHistory: () => ({ data: [], isLoading: false }),
    // The caveat's own query. `undefined` models a page that has not answered yet.
    useTransactions: () => ({
      data: state.debits === undefined ? undefined : { items: [], total: state.debits },
      isLoading: false,
    }),
  };
});

import { AccountCard } from "./account-card";

/** The clause by its English text — the one thing a reader actually sees. */
const CLAUSE = /not what you owe/i;

function show() {
  render(<AccountCard account={state.account} />);
}

beforeEach(() => {
  state.account = CARD;
  state.debits = 0;
});

describe("a hand-kept card whose balance is only its repayments", () => {
  it("says so, and links to the page that explains it", () => {
    show();
    expect(screen.getByText(CLAUSE)).toBeInTheDocument();
    // THE SECOND HALF, and the half that was missing everywhere: the explanation is reachable.
    const link = screen.getAllByRole("link").find((a) => a.getAttribute("href")?.includes("/help"));
    expect(link).toHaveAttribute("href", "/help?p=credit-cards");
  });

  it("stays quiet once a single expense has been recorded on the card", () => {
    // One purchase and the balance means something again: it is a debt the reader is tracking.
    state.debits = 1;
    show();
    expect(screen.queryByText(CLAUSE)).not.toBeInTheDocument();
  });

  it("stays quiet on a card the reader typed a DEBT into", () => {
    // The correct way to keep such a card is one negative number from the statement. Firing there
    // would be the caveat crying at the very state it is trying to encourage.
    state.account = { ...CARD, balance: -750 };
    show();
    expect(screen.queryByText(CLAUSE)).not.toBeInTheDocument();
  });

  it("stays quiet on a settled card sitting at a rounding residue", () => {
    // Money is Float (ADR-0003), so "settled" is not exactly zero. Half a cent is the server's own
    // band on this same field, and a card inside it owes nothing worth a sentence.
    state.account = { ...CARD, balance: 0.004 };
    show();
    expect(screen.queryByText(CLAUSE)).not.toBeInTheDocument();
  });

  it("stays quiet on a SYNCED card, whose purchases do arrive", () => {
    // The whole limitation is that nothing syncs a hand-kept card. A linked one gets its spending
    // from the bank, so its balance is exactly what the bank says it is.
    state.account = { ...CARD, is_manual: false, balance_source: "provider" };
    show();
    expect(screen.queryByText(CLAUSE)).not.toBeInTheDocument();
  });

  it("stays quiet on a hand-kept SAVINGS account holding the same amount", () => {
    // Money arriving on a savings account IS money arriving, and the transfer pass counts it from
    // the balance the reader typed. The clause is about cards, not about hand-kept accounts.
    state.account = { ...CARD, manual_account_kind: "savings" };
    show();
    expect(screen.queryByText(CLAUSE)).not.toBeInTheDocument();
  });

  it("stays quiet while the answer is still outstanding", () => {
    // A pending or failed query must not produce a caveat built on an empty page — the difference
    // between "no expenses exist" and "we have not looked yet".
    state.debits = undefined;
    show();
    expect(screen.queryByText(CLAUSE)).not.toBeInTheDocument();
  });
});
