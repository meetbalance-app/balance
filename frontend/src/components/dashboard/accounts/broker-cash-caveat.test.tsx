/**
 * Broker cash that may be counted twice says so, and only when it may be (#550 · #440).
 *
 * Cash sits on a hand-kept broker account, the purchase never reached the app, and the `Investment`
 * row adds the same money again — so net worth counts it twice for as long as it is left that way,
 * and nothing checked. The help said it outright and was reachable from nowhere.
 *
 * A STATE, NEVER AN AMOUNT, and that is what most of these assertions are about. The owner's ruling:
 * a euro bound would also fire on every legitimate large balance, and a caveat that cries too often
 * is one nobody reads — which loses the honesty it was built to add. So the condition is exactly the
 * state that makes the double count possible: a manual broker account, holding a balance, while
 * holdings exist. Three parts, and this file removes each one in turn.
 *
 * WHAT IT DOES NOT CHECK: whether the money really is counted twice. Nothing can — the purchase
 * either reached the app or it did not, and only the operator knows. The caveat says "may be", and
 * the assertions below are about when the app is entitled to say even that.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import type { AccountRead, Investment } from "@/lib/types";

const BROKER: AccountRead = {
  id: "acc_broker",
  iban: "NL90ABNA0123456730",
  name: "Broker",
  balance: 2500,
  balance_source: "user",
  currency: "EUR",
  is_active: true,
  is_manual: true,
  is_own_account: true,
  manual_account_kind: "broker",
  account_kind_source: "user",
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
} as AccountRead;

const HOLDING = { id: "inv_1", name: "World ETF", kind: "etf", is_active: true } as Investment;

const state = {
  account: BROKER,
  investments: [HOLDING] as Investment[],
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
    useInvestments: () => ({ data: state.investments, isLoading: false }),
    useBalanceTrend: () => ({ data: [] }),
    useBalanceHistory: () => ({ data: [], isLoading: false }),
  };
});

import { AccountCard } from "./account-card";

/** The clause, by its English text — the one thing a reader actually sees. */
const CLAUSE = /both counted/i;

function show() {
  render(<AccountCard account={state.account} />);
}

beforeEach(() => {
  state.account = BROKER;
  state.investments = [HOLDING];
});

describe("broker cash that may be counted twice", () => {
  it("says so, and links to the page that explains it", () => {
    show();
    expect(screen.getByText(CLAUSE)).toBeInTheDocument();
    // THE SECOND HALF, and the half that was missing everywhere: the explanation is reachable.
    // The help was right and complete and linked from nowhere.
    const link = screen.getAllByRole("link").find((a) => a.getAttribute("href")?.includes("/help"));
    expect(link).toHaveAttribute("href", "/help?p=brokers-and-investments");
  });

  it("stays quiet when there are no holdings to double-count against", () => {
    // Cash on a broker account with nothing bought is just cash. Saying anything here would be the
    // caveat crying at a state that is not wrong.
    state.investments = [];
    show();
    expect(screen.queryByText(CLAUSE)).toBeNull();
  });

  it("stays quiet when every holding is inactive", () => {
    state.investments = [{ ...HOLDING, is_active: false } as Investment];
    show();
    expect(screen.queryByText(CLAUSE)).toBeNull();
  });

  it("stays quiet on an emptied broker account", () => {
    // Nothing left as cash means nothing left to count twice.
    state.account = { ...BROKER, balance: 0 } as AccountRead;
    show();
    expect(screen.queryByText(CLAUSE)).toBeNull();
  });

  it("stays quiet on a balance nobody ever stated", () => {
    // `balance_source: "absent"` means the column holds a placeholder rather than a figure, so
    // there is no measured cash to be double-counted — `measuredBalance` is the same rule the
    // server uses, and reading `balance` raw here would have fired on a number that is not one.
    state.account = { ...BROKER, balance_source: "absent" } as AccountRead;
    show();
    expect(screen.queryByText(CLAUSE)).toBeNull();
  });

  it("stays quiet on a savings account holding the same money", () => {
    // The state is about a BROKER: cash whose value moves without a transaction. A savings account
    // with holdings beside it is not the double count this describes.
    state.account = { ...BROKER, manual_account_kind: "savings" } as AccountRead;
    show();
    expect(screen.queryByText(CLAUSE)).toBeNull();
  });

  it("stays quiet on a synced broker account", () => {
    // A synced account's cash arrives with its transactions, so the purchase reaches the app and
    // the double count cannot arise the same way.
    state.account = { ...BROKER, is_manual: false } as AccountRead;
    show();
    expect(screen.queryByText(CLAUSE)).toBeNull();
  });
});
