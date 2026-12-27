/**
 * Every setting an account has is reachable from its own card.
 *
 * IT WAS EDITABLE IN TWO PLACES WITH DIFFERENT POWERS, which is how a tester found it. The kind
 * and the savings goal lived in Settings and not here; the alert threshold and the own-account
 * switch lived here and not there; the balance lived in both, through two different parsers — and
 * only one of them carried the #412 escape from an unmeasured account. Two copies of one field is
 * how one of them gets repaired alone.
 *
 * These assertions are about REACHABILITY and about what is sent. The three fields are pinned to
 * the request bodies they produce, because a control that renders is not a control that saves.
 */
import { cleanup, within } from "@testing-library/react";
import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { AccountRead, SavingsGoal } from "@/lib/types";
import { todayIso } from "@/lib/dates";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { formatBalanceInput } from "@/lib/money-input";
import { formatEur } from "@/lib/utils";

const updates: Array<Record<string, unknown>> = [];

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));
vi.mock("@/components/ui/confirm-dialog", () => ({ useConfirm: () => vi.fn() }));

/* SPREAD THE REAL MODULE. Listing hooks by name throws the moment the drawer reaches one that is
   not listed — the trap the sibling test file documents, and the drawer is exactly what this file
   opens. */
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
      mutate: (vars: { id: string; body: Record<string, unknown> }) => updates.push(vars.body),
      isPending: false,
    }),
    useDeleteAccount: () => ({ mutate: vi.fn(), isPending: false }),
  };
});

import { AccountCard } from "./account-card";

const account = (over: Partial<AccountRead>): AccountRead =>
  ({
    id: "acc_pot",
    iban: "NL91ABNA0417164300",
    name: "Vakantiepot",
    balance: 250,
    currency: "EUR",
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

describe("an account's settings live on its own card", () => {
  it("offers the account type, which the card could read in six places and write in none", async () => {
    render(<AccountCard account={account({})} />);
    const user = await openDrawer();

    const picker = await screen.findByRole("radiogroup", { name: /account kind|soort rekening/i });
    expect(picker).toBeInTheDocument();

    // Retyping is the point: the kind decides whether the balance is a debt, whether a settlement
    // account is needed, and whether the account moves without a transaction.
    await user.click(screen.getByRole("radio", { name: /credit card|creditcard/i }));
    expect(updates).toContainEqual({ manual_account_kind: "card" });
  });

  it("does not send the kind it already has", async () => {
    render(<AccountCard account={account({ manual_account_kind: "savings" })} />);
    const user = await openDrawer();
    await user.click(screen.getByRole("radio", { name: /savings account|spaarrekening/i }));
    expect(updates).toEqual([]);
  });

  /* A PAYMENT SERVICE IS A LINKED ACCOUNT'S KIND (#1395): the matcher pairs its payment with the
     bank line that funded it, and a hand-kept account's rows are outside the figures that fixes. */
  it("offers a linked account the payment-service kind, and sends it", async () => {
    render(
      <AccountCard account={account({ is_manual: false, manual_account_kind: "checking" })} />,
    );
    const user = await openDrawer();
    await user.click(screen.getByRole("radio", { name: /payment service|betaaldienst/i }));
    expect(updates).toContainEqual({ manual_account_kind: "payment_service" });
  });

  it("does not offer it on an account kept by hand", async () => {
    render(<AccountCard account={account({ manual_account_kind: "checking" })} />);
    await openDrawer();
    expect(
      screen.queryByRole("radio", { name: /payment service|betaaldienst/i }),
    ).not.toBeInTheDocument();
  });

  it("offers the savings goal through its one editor, empty when there is none", async () => {
    render(<AccountCard account={account({})} />);
    const user = await openDrawer();

    // Her answer A4 of 24 September 2026: the way in is "Set a goal", and it opens the same
    // popover as the goal row on the Savings goals card.
    await user.click(screen.getByRole("button", { name: /set a goal|doel instellen/i }));
    const editor = await screen.findByRole("dialog");
    await user.type(within(editor).getByLabelText(/target amount|doelbedrag/i), "1000");
    await user.click(within(editor).getByRole("button", { name: /^(save|opslaan)$/i }));

    expect(updates).toContainEqual({ savings_goal: 1000, savings_target_date: null });
  });

  it("sends a zero to clear the goal, because that is what the endpoint reads as empty", async () => {
    render(<AccountCard account={account({ savings_goal: 1000 })} />);
    const user = await openDrawer();

    // With a goal, the progress line is the way in, filled with what is stored, and it is named
    // by what it does (her answer of 25 September 2026).
    const entry = screen.getByRole("button", {
      name: /adjust the goal of vakantiepot|doel van vakantiepot aanpassen/i,
    });
    expect(entry.textContent).toContain(formatEur(1000, "row", "EUR"));
    await user.click(entry);
    const editor = await screen.findByRole("dialog");
    const amount = within(editor).getByLabelText(/target amount|doelbedrag/i);
    expect(amount).toHaveValue(formatBalanceInput(1000));
    await user.click(within(editor).getByRole("button", { name: /remove goal|doel weghalen/i }));

    // A JSON null is "field not sent" to this endpoint; only a zero removes the goal.
    expect(updates).toContainEqual({ savings_goal: 0, savings_target_date: null });
  });

  it("hides the goal on an account that is not a savings account", async () => {
    render(<AccountCard account={account({ manual_account_kind: "checking" })} />);
    await openDrawer();
    expect(screen.queryByLabelText(/goal|doel/i)).not.toBeInTheDocument();
    const entry = screen.queryByRole("button", { name: /set a goal|doel instellen/i });
    expect(entry).not.toBeInTheDocument();
  });

  it("keeps the alert threshold and the own-account switch it already had", async () => {
    render(<AccountCard account={account({})} />);
    await openDrawer();
    expect(screen.getByLabelText(/warn me below|waarschuw me onder/i)).toBeInTheDocument();
    // By name: the counted-in switch stands beside it since #1078.
    expect(screen.getByRole("switch", { name: /own account|eigen rekening/i })).toBeInTheDocument();
  });

  it("says where a linked account's type came from, and stays silent when nobody recorded it", async () => {
    const { unmount } = render(
      <AccountCard account={account({ is_manual: false, account_kind_source: "name" })} />,
    );
    await openDrawer();
    expect(
      screen.getByText(/derived from the account name|afgeleid uit de naam/i),
    ).toBeInTheDocument();
    unmount();

    // `bank` is the case that needs no checking, and a line on every row would hide the one that
    // matters. `null` cannot be reconstructed, so it is silent rather than guessed.
    render(<AccountCard account={account({ is_manual: false, account_kind_source: null })} />);
    await openDrawer();
    expect(screen.queryByText(/set by you|door jou ingesteld/i)).not.toBeInTheDocument();
  });

  /* HER ANSWER B1 OF 24 SEPTEMBER 2026: "Overal de weigerzin." An amount the card cannot read is
     refused under its field and nothing is sent; the sentence goes on the next keystroke. */
  const REFUSAL = /can't read that amount|kan ik niet lezen/i;

  it("refuses an alert threshold it cannot read, under the field, and sends nothing", async () => {
    render(<AccountCard account={account({})} />);
    const user = await openDrawer();
    const field = screen.getByLabelText(/warn me below|waarschuw me onder/i);
    await user.type(field, "twaalf");
    await user.tab();

    const refusal = screen.getByText(REFUSAL);
    expect(refusal).toHaveAttribute("role", "alert");
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveAttribute("aria-describedby", refusal.id);
    expect(field).toHaveValue("twaalf");
    expect(updates).toEqual([]);

    await user.clear(field);
    expect(screen.queryByText(REFUSAL)).toBeNull();
    await user.type(field, "12,50");
    await user.tab();
    expect(updates).toContainEqual({ low_balance_threshold: 12.5 });
  });

  it("puts the threshold's refusal on its hint's place, and the hint gives way", async () => {
    // Her answer of 25 September 2026: the sentence replaces the hint, so nothing moves (R10).
    render(<AccountCard account={account({})} />);
    const user = await openDrawer();
    const HINT = /we pick one ourselves|we kiezen zelf/i;
    const slot = screen.getByText(HINT).parentElement!;
    await user.type(screen.getByLabelText(/warn me below|waarschuw me onder/i), "twaalf");
    await user.tab();

    expect(screen.queryByText(HINT)).toBeNull();
    expect(screen.getByText(REFUSAL).parentElement).toBe(slot);
  });

  it("keeps a manual balance it cannot read open, with the refusal under it", async () => {
    render(<AccountCard account={account({})} />);
    const user = userEvent.setup();
    await user.click(screen.getByTitle(/adjust balance manually/i));
    const field = screen.getByLabelText(/edit balance for vakantiepot/i);
    await user.clear(field);
    await user.type(field, "twaalf{Enter}");

    const refusal = screen.getByText(REFUSAL);
    expect(field).toBeInTheDocument();
    expect(field).toHaveValue("twaalf");
    expect(field).toHaveAttribute("aria-describedby", refusal.id);
    expect(updates).toEqual([]);

    await user.type(field, "x");
    expect(screen.queryByText(REFUSAL)).toBeNull();
  });

  /* THE OWNER, 24 SEPTEMBER 2026: "Eigen zin per geval. Nooit stil weigeren." A figure that can be
     read but is not allowed says which rule it breaks, and the field keeps it. */
  it("says a negative threshold is refused, and sends nothing", async () => {
    render(<AccountCard account={account({})} />);
    const user = await openDrawer();
    const field = screen.getByLabelText(/warn me below|waarschuw me onder/i);
    await user.type(field, "-5");
    await user.tab();

    const refusal = screen.getByText(/threshold can't be negative/i);
    expect(field).toHaveAttribute("aria-describedby", refusal.id);
    expect(field).toHaveValue("-5");
    expect(updates).toEqual([]);
  });

  it("keeps a positive balance on a loan open, with its own sentence", async () => {
    render(<AccountCard account={account({ manual_account_kind: "debt" })} />);
    const user = userEvent.setup();
    await user.click(screen.getByTitle(/adjust balance manually/i));
    const field = screen.getByLabelText(/edit balance for vakantiepot/i);
    await user.clear(field);
    await user.type(field, "250{Enter}");

    const refusal = screen.getByText(/loan can't have a positive balance/i);
    expect(field).toBeInTheDocument();
    expect(field).toHaveValue("250");
    expect(field).toHaveAttribute("aria-describedby", refusal.id);
    expect(updates).toEqual([]);
  });

  /* ON THE ACCOUNT'S OWN GRID (#1906). The field opened on two decimals whatever the currency, so a
     dinar balance of 1.234 opened as 1.23 and Enter on the untouched field stored 1.23. */
  it("opens a dinar balance with its fils, and an untouched save sends nothing", async () => {
    render(
      <AccountCard
        account={account({ balance: 1.234, currency: "KWD", balance_as_of: todayIso() })}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByTitle(/adjust balance manually/i));
    const field = screen.getByLabelText(/edit balance for vakantiepot/i);
    expect(field).toHaveValue(formatBalanceInput(1.234, "KWD"));
    expect((field as HTMLInputElement).value).toMatch(/^1[.,]234$/);
    await user.type(field, "{Enter}");
    expect(updates).toEqual([]);
  });

  // Since #2047 an untouched confirm on a new day WRITES, so the round trip is a stored figure.
  it("sends a dinar balance back with its fils when an untouched confirm is a new day", async () => {
    render(
      <AccountCard
        account={account({ balance: 1.234, currency: "KWD", balance_as_of: "2026-09-01" })}
      />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByTitle(/adjust balance manually/i));
    await user.type(screen.getByLabelText(/edit balance for vakantiepot/i), "{Enter}");
    expect(updates).toEqual([{ balance: 1.234, balance_as_of: todayIso() }]);
  });

  it("opens a yen balance in whole yen", async () => {
    render(<AccountCard account={account({ balance: 1200, currency: "JPY" })} />);
    const user = userEvent.setup();
    await user.click(screen.getByTitle(/adjust balance manually/i));
    expect(screen.getByLabelText(/edit balance for vakantiepot/i)).toHaveValue("1200");
  });
});

/* THE SAME NUMBER ON A NEW DAY IS A MEASUREMENT (#626, #2047). The help says typing the figure back
   counts and moves the day Balance counts from; the card sent nothing unless the number changed. */
describe("confirming a manual balance is a measurement", () => {
  async function confirmBalance(typed?: string) {
    const user = userEvent.setup();
    await user.click(screen.getByTitle(/adjust balance manually/i));
    const field = screen.getByLabelText(/edit balance for vakantiepot/i);
    if (typed !== undefined) await user.clear(field);
    await user.type(field, `${typed ?? ""}{Enter}`);
  }

  it("sends the same amount with today's day when the stored day is older", async () => {
    render(<AccountCard account={account({ balance: 250, balance_as_of: "2026-09-01" })} />);
    await confirmBalance();
    expect(updates).toEqual([{ balance: 250, balance_as_of: todayIso() }]);
  });

  it("sends nothing for the same amount on the day already stored", async () => {
    render(<AccountCard account={account({ balance: 250, balance_as_of: todayIso() })} />);
    await confirmBalance();
    expect(updates).toEqual([]);
  });

  it("sends a changed amount on the day already stored", async () => {
    render(<AccountCard account={account({ balance: 250, balance_as_of: todayIso() })} />);
    await confirmBalance("300");
    expect(updates).toEqual([{ balance: 300, balance_as_of: todayIso() }]);
  });

  it("sends a zero on an account nobody has measured (#412)", async () => {
    render(
      <AccountCard
        account={account({ balance_source: "absent", balance: 0, balance_as_of: null })}
      />,
    );
    await confirmBalance("0");
    expect(updates).toEqual([{ balance: 0, balance_as_of: todayIso() }]);
  });
});

describe("the alert threshold is in the base (#1850)", () => {
  afterEach(() => setInstallationRegion(DEFAULT_REGION));

  it("carries the base's sign in its field, not the euro and not the account's own", async () => {
    setInstallationRegion({ ...DEFAULT_REGION, country: "US", chosen: true, baseCurrency: "USD" });
    render(<AccountCard account={account({ currency: "GBP" })} />);
    await openDrawer();

    const field = screen.getByLabelText(/warn me below|waarschuw me onder/i).parentElement!;
    expect(field.textContent).toContain("$");
    expect(field.textContent).not.toMatch(/[€£]/);
  });
});

describe("the goal line is the server's, in the base (#1850)", () => {
  const AMERICAN = { ...DEFAULT_REGION, country: "US", chosen: true, baseCurrency: "USD" };
  const pound = account({ currency: "GBP", balance: 250, savings_goal: 1000 });
  const answer = (over: Partial<ReturnType<typeof useApi.useSavingsGoals>>) =>
    vi.mocked(useApi.useSavingsGoals).mockReturnValue({
      data: undefined,
      isLoading: false,
      isFetching: false,
      isError: false,
      ...over,
    } as ReturnType<typeof useApi.useSavingsGoals>);
  const entry = () => screen.getByRole("button", { name: /adjust the goal of vakantiepot/i });

  afterEach(() => {
    setInstallationRegion(DEFAULT_REGION);
    answer({});
  });

  it("draws the server's progress and writes both figures in the base, not a pound fraction", async () => {
    setInstallationRegion(AMERICAN);
    const goal: SavingsGoal = {
      base_currency: "USD",
      account_id: "acc_pot",
      name: "Vakantiepot",
      current_balance: 317.5,
      goal: 1000,
      progress: 0.3175,
      target_date: null,
      months_remaining: null,
      required_monthly: null,
      recent_monthly_rate: null,
      projected_completion: null,
      on_track: null,
    };
    answer({ data: [goal] } as never);
    render(<AccountCard account={pound} />);
    await openDrawer();

    const fill = entry().querySelector<HTMLElement>("[style*='width']")!;
    expect(fill.style.width).toBe("32%");
    expect(entry().textContent).toContain(formatEur(317.5, "row", "USD"));
    expect(entry().textContent).toContain(formatEur(1000, "row", "USD"));
    expect(entry().textContent).not.toContain("£");
  });

  it("says it is loading while the answer is on its way, and draws no fraction", async () => {
    setInstallationRegion(AMERICAN);
    answer({ isLoading: true, isFetching: true });
    render(<AccountCard account={pound} />);
    await openDrawer();

    expect(entry().textContent).toMatch(/loading/i);
    expect(entry().querySelector("[style*='width']")).toBeNull();
  });

  it("says the read failed when the answer did, and draws no fraction", async () => {
    setInstallationRegion(AMERICAN);
    answer({ isError: true });
    render(<AccountCard account={pound} />);
    await openDrawer();

    expect(entry().textContent).toMatch(/went wrong while loading/i);
    expect(entry().querySelector("[style*='width']")).toBeNull();
  });
});
