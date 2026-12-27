/**
 * The line that states the missing settlement account says something true of THIS card (#606, #600).
 *
 * "settlement account unknown — this spending counts twice" is true of a linked card: its purchases
 * are expenses, and the monthly payment to the issuer is an expense again. On a **hand-kept** card
 * it is false in both halves — nothing syncs it, so the purchases that would be counted the first
 * time never arrive, and what the reader types on it sits outside the cashflow scope entirely.
 *
 * WHY THIS FILE EXISTS AT ALL, and it is the finding rather than the fix: #600 removed that claim
 * from the notification by adding one condition to the QUERY, and this line kept making it, because
 * the condition lives here a second time. Measured after the deploy: `GET /dashboard/alerts`
 * returned `[]` while the screen still said it. One condition in two places, and nothing compared
 * them — the third instance in a week (#597, #582).
 *
 * The line stays a BUTTON in both cases: it is the way into the settlement dialog, and after #600
 * the notification no longer offers a hand-kept card one. So this asserts the sentence, never the
 * presence — a test that checked "a line is rendered" would have passed throughout the defect.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import type { AccountRead } from "@/lib/types";

const CARD: AccountRead = {
  id: "acc_card",
  iban: "NL90ABNA0123456740",
  name: "Amex",
  balance: -250,
  balance_source: "provider",
  currency: "EUR",
  is_active: true,
  is_manual: false,
  is_own_account: true,
  manual_account_kind: "card",
  account_kind_source: "bank",
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: "2026-08-24T00:00:00Z",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
} as AccountRead;

const state = { account: CARD };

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
    useTransactions: () => ({ data: { items: [], total: 3 }, isLoading: false }),
  };
});

import { AccountCard } from "./account-card";

const COUNTS_TWICE = /counts twice/i;
const COUNTS_AS_SPENDING = /counts as spending/i;

function show() {
  render(<AccountCard account={state.account} />);
}

beforeEach(() => {
  state.account = CARD;
});

describe("the settlement-unknown line", () => {
  it("tells a LINKED card its spending counts twice", () => {
    show();
    expect(screen.getByText(COUNTS_TWICE)).toBeInTheDocument();
    expect(screen.queryByText(COUNTS_AS_SPENDING)).not.toBeInTheDocument();
  });

  it("tells a HAND-KEPT card that the payment counts as spending, not that it counts twice", () => {
    // The measured truth: without a settlement account the payment to the card is an expense ONCE
    // (€ 2.500 against € 0). The double count needs the purchases, and they never arrive here.
    state.account = { ...CARD, is_manual: true, balance_source: "user", balance: 30000 };
    show();
    expect(screen.getByText(COUNTS_AS_SPENDING)).toBeInTheDocument();
    expect(screen.queryByText(COUNTS_TWICE)).not.toBeInTheDocument();
  });

  it("stays a way into the dialog on a hand-kept card", () => {
    // After #600 the notification no longer offers one, so removing this line would leave Settings
    // as the only route. The sentence changed; the door did not.
    state.account = { ...CARD, is_manual: true, balance_source: "user", balance: 30000 };
    show();
    expect(screen.getByText(COUNTS_AS_SPENDING).closest("button")).toBeInTheDocument();
  });

  it("says nothing at all once a settlement account is recorded", () => {
    state.account = { ...CARD, settlement_iban: "NL99ICSB0000000099" };
    show();
    expect(screen.queryByText(COUNTS_TWICE)).not.toBeInTheDocument();
    expect(screen.queryByText(COUNTS_AS_SPENDING)).not.toBeInTheDocument();
  });

  it("says nothing on an account that is not a card", () => {
    state.account = { ...CARD, manual_account_kind: "savings", is_manual: true, balance: 5000 };
    show();
    expect(screen.queryByText(COUNTS_TWICE)).not.toBeInTheDocument();
    expect(screen.queryByText(COUNTS_AS_SPENDING)).not.toBeInTheDocument();
  });
});
