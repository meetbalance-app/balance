/**
 * A linked account's drawer says WHY the balance moved, not only that it did (#556).
 *
 * The designer's build prompt, 24 August: three terms and the largest movements, over "this month
 * to date", for a LINKED account only. A manual account keeps the correction table it already has.
 *
 * THE SEED IS HER OWN EXAMPLE, and it is the shape that breaks a naive build. €2.180 in, €1.960
 * out, €562 moved to your own savings — net −€342. Three ways to get that wrong, and each lands on
 * a different believable number:
 *
 *   · leave the server default alone and `exclude_internal` is TRUE, so the transfer never
 *     arrives: no Overboekingen row and a net of +€220, which reads like a good month
 *   · count the transfer as an expense: Uitgaven −€2.522, and the split the block exists to make
 *     is gone
 *   · write the arithmetic as income − expenses − transfers with an already-negative transfers
 *     term: €1.124 out, because subtracting a negative adds
 *
 * So the assertions are on the filter AND on the three numbers AND on the net, not on any one of
 * them. A block that renders is not a block that counted.
 */
import { cleanup } from "@testing-library/react";
import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AccountFlows, AccountRead, TransactionRead } from "@/lib/types";
import { formatEur } from "@/lib/utils";

/** The server's three terms for her month (#1850): it sums them, in the base, over every row. */
const HER_FLOWS: AccountFlows = {
  base_currency: "EUR",
  count: 4,
  income: 2180,
  expenses: -1960,
  transfers: -562,
  net: -342,
};

const state = {
  rows: [] as TransactionRead[],
  flows: HER_FLOWS as AccountFlows | undefined,
  flowsFailed: false,
  refetchFlows: vi.fn(),
  lastFilter: undefined as Record<string, unknown> | undefined,
  lastPeriod: undefined as Record<string, unknown> | undefined,
};

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

vi.mock("@/components/ui/confirm-dialog", () => ({ useConfirm: () => vi.fn() }));

/* SPREAD THE REAL MODULE rather than listing hooks by name. The card's other test file lists seven
   explicitly and throws the moment the component reaches an eighth — which is exactly what this
   change does. */
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isFetching: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useInvestments: () => ({ data: [], isLoading: false }),
    useBalanceTrend: () => ({ data: [], isLoading: false }),
    useBalanceHistory: () => ({ data: [], isLoading: false }),
    useReconcile: () => ({ data: undefined, isLoading: false }),
    useAccountFlows: (_id: string, period: Record<string, unknown>) => {
      state.lastPeriod = period;
      return {
        data: state.flows,
        isLoading: false,
        isError: state.flowsFailed,
        refetch: state.refetchFlows,
      };
    },
    useTransactions: (filter: Record<string, unknown>) => {
      state.lastFilter = filter;
      return {
        data: { items: state.rows, total: state.rows.length, page: 1, page_size: 1000, pages: 1 },
        isLoading: false,
        isFetching: false,
      };
    },
  };
});

import { AccountCard } from "./account-card";

const txn = (over: Partial<TransactionRead>): TransactionRead =>
  ({
    id: Math.random().toString(36).slice(2),
    account_id: "acc_linked",
    booking_date: "2026-08-12",
    value_date: "2026-08-12",
    amount: -10,
    currency: "EUR",
    counterparty_name: "Someone",
    description: "",
    category_id: null,
    is_internal_transfer: false,
    is_manual_override: false,
    ...over,
  }) as TransactionRead;

const account = (over: Partial<AccountRead>): AccountRead =>
  ({
    id: "acc_linked",
    iban: "NL91ABNA0417164300",
    name: "Betaalrekening",
    balance: 1000,
    currency: "EUR",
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

/** Her example, to the euro. */
const HER_MONTH = [
  txn({ amount: 2180, counterparty_name: "Salaris" }),
  txn({ amount: -1100, counterparty_name: "Huur" }),
  txn({ amount: -860, counterparty_name: "Boodschappen" }),
  txn({ amount: -562, counterparty_name: "Eigen spaarrekening", is_internal_transfer: true }),
];

async function openDrawer() {
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: /account settings/i }));
}

beforeEach(() => {
  state.rows = [];
  state.flows = HER_FLOWS;
  state.flowsFailed = false;
  state.refetchFlows = vi.fn();
  state.lastFilter = undefined;
  state.lastPeriod = undefined;
});
afterEach(cleanup);

describe("why a linked account's balance moved", () => {
  it("asks for the internal transfers instead of taking the server's default", async () => {
    // THE ASSERTION THAT CATCHES THE QUIET ONE. `exclude_internal` defaults to TRUE on the server,
    // so a filter that does not say otherwise silently drops every transfer — and the block then
    // prints a net of +€220 with no Overboekingen row and no error anywhere.
    state.rows = HER_MONTH;
    render(<AccountCard account={account({})} />);
    await openDrawer();

    expect(state.lastFilter).toMatchObject({
      account_ids: ["acc_linked"],
      exclude_internal: false,
    });
  });

  it("splits the month into three terms that sum to the net", async () => {
    state.rows = HER_MONTH;
    render(<AccountCard account={account({})} />);
    await openDrawer();

    // 2180 in, 1960 out, 562 moved. The transfer is NOT an expense: it left this account, which is
    // why it is counted, and it did not leave the household, which is why it is counted apart.
    // TWICE, and that is the assertion: €2.180 is the Inkomen term AND the salary row under
    // "largest movements". One occurrence would mean one of the two halves did not render.
    expect(screen.getAllByText(/2[.,]180/)).toHaveLength(2);
    expect(screen.getByText(/1[.,]960/)).toBeInTheDocument();
    expect(screen.getByText(/562/)).toBeInTheDocument();
    // And the net is the signed sum. 1.124 would mean the transfers term was subtracted twice;
    // 220 would mean it never arrived.
    expect(screen.getByText(/342/)).toBeInTheDocument();
    expect(screen.queryByText(/1[.,]124/)).toBeNull();
    expect(screen.queryByText(/2[.,]522/)).toBeNull();
  });

  it("names the largest movements, biggest first", async () => {
    state.rows = HER_MONTH;
    render(<AccountCard account={account({})} />);
    await openDrawer();

    expect(screen.getByText("Salaris")).toBeInTheDocument();
    expect(screen.getByText("Huur")).toBeInTheDocument();
    // Third by magnitude is 860; the transfer at 562 is smaller and falls outside a top three.
    expect(screen.queryByText("Eigen spaarrekening")).toBeNull();
  });

  it("answers for a hand-kept account too, where the correction table cannot", async () => {
    /* IT USED TO ASSERT THE OPPOSITE, on her prompt's premise that "for a hand-kept account the
       corrections ARE the causes". #596 measured that false: a manual card with thirteen typed
       rows had moved € 29.960 while its correction table showed ZERO — a typed transaction moves
       `accounts.balance` and writes no `AccountBalanceAdjustment`. So the reader was handed an
       empty panel instead of the one that had the answer. */
    state.rows = HER_MONTH;
    render(<AccountCard account={account({ id: "acc_manual", is_manual: true })} />);
    await openDrawer();

    expect(screen.getByText(/why this changed/i)).toBeInTheDocument();
  });

  it("gives a nameless hand-typed row a dash, not an empty line", async () => {
    /* A row the reader typed carries no merchant, no counterparty and no description unless they
       chose to add them — the add dialog asks only for the sum. Since this panel started mounting
       on hand-kept accounts, such a row reaches "largest movements", and without a fallback it
       drew a figure beside nothing at all: a line that reads as a broken screen rather than as
       one without a name. The dash is what the account card's own rows already print. */
    state.rows = [
      txn({ amount: -1200, counterparty_name: null, description: null }),
      ...HER_MONTH.slice(0, 2),
    ];
    render(<AccountCard account={account({ id: "acc_manual_nameless", is_manual: true })} />);
    await openDrawer();

    const dash = screen.getByText("—");
    expect(dash).toBeInTheDocument();
    // Beside the figure it belongs to, not stranded somewhere else on the panel.
    expect(dash.parentElement?.textContent ?? "").toMatch(/1[.,]200/);
  });

  it("still shows nothing for a hand-kept account with no rows this month", async () => {
    /* The boundary the widening did NOT need new code for: between entries a hand-kept account has
       no rows, and this panel already renders nothing then. Asserted so that stays true — an empty
       "why this changed" would be worse than the empty correction table it replaces. */
    state.rows = [];
    render(<AccountCard account={account({ id: "acc_manual_empty", is_manual: true })} />);
    await openDrawer();

    expect(screen.queryByText(/why this changed/i)).toBeNull();
  });

  it("prints the server's three terms, over every row and every currency (#1850)", async () => {
    /* The rows on the page are in dollars and the browser holds no rate: a sum folded here was the
       dash on every term. The server converts each currency's total once, in the base, over the
       whole period rather than the page, and asks for the same month as the list. */
    state.rows = HER_MONTH.map((row) => ({ ...row, currency: "USD" }));
    state.flows = { ...HER_FLOWS, income: 2190, expenses: -1970, net: -342 };
    render(<AccountCard account={account({ id: "acc_usd" })} />);
    await openDrawer();

    expect(screen.getByText("€2,190")).toBeInTheDocument();
    expect(screen.getByText("−€1,970")).toBeInTheDocument();
    expect(screen.getByText("−€342")).toBeInTheDocument();
    expect(state.lastPeriod).toEqual({
      from_date: state.lastFilter?.from_date,
      to_date: state.lastFilter?.to_date,
    });
  });

  it("draws a withheld term as the dash, in the muted ink", async () => {
    state.rows = HER_MONTH;
    state.flows = { ...HER_FLOWS, expenses: null, net: null, unconvertible_currencies: ["CHF"] };
    render(<AccountCard account={account({ id: "acc_chf" })} />);
    await openDrawer();

    const dashes = screen.getAllByText("—");
    expect(dashes.length).toBeGreaterThanOrEqual(2);
    expect(dashes[0]!.className).toContain("text-text-muted");
  });

  it("prints each largest movement in its own currency (#1850)", async () => {
    state.rows = HER_MONTH.map((row) => ({ ...row, currency: "USD" }));
    render(<AccountCard account={account({ id: "acc_usd_rows", currency: "USD" })} />);
    await openDrawer();

    expect(screen.getByText("Salaris").parentElement?.textContent).toContain(
      formatEur(2180, "row", "USD"),
    );
    expect(screen.getByText("Huur").parentElement?.textContent).toContain(
      formatEur(-1100, "row", "USD"),
    );
    expect(screen.getByText("Huur").parentElement?.textContent).not.toContain("€");
  });

  it("keeps the largest movements when the three terms cannot be read (#1850)", async () => {
    state.rows = HER_MONTH;
    state.flows = undefined;
    state.flowsFailed = true;
    render(<AccountCard account={account({ id: "acc_flows_failed" })} />);
    await openDrawer();

    expect(screen.getByText("Salaris")).toBeInTheDocument();
    expect(screen.getByText("Huur")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("This card could not be updated.");
    await userEvent.setup().click(screen.getByRole("button", { name: "Try again" }));
    expect(state.refetchFlows).toHaveBeenCalledTimes(1);
  });

  it("says the three terms are loading rather than leaving the block out (#1850)", async () => {
    state.rows = HER_MONTH;
    state.flows = undefined;
    render(<AccountCard account={account({ id: "acc_flows_out" })} />);
    await openDrawer();

    const block = screen.getByText(/why this changed/i).parentElement;
    expect(block?.textContent).toContain("Loading…");
    expect(block?.textContent).not.toContain("—");
    expect(screen.getByText("Salaris")).toBeInTheDocument();
  });
});
