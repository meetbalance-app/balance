import type { ReactNode } from "react";

import { within } from "@testing-library/react";
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { CardDrawerProvider } from "@/components/ui/card-drawer";
import type { AccountRead, SafeToSpend } from "@/lib/types";
import { NOT_MEASURED } from "@/lib/utils";

import { SafeToSpendCard } from "./safe-to-spend-card";

/**
 * The card's own card rule — issue #410.
 *
 * The threshold warning under Safe-to-spend is computed IN THE BROWSER, from the account list,
 * and it has to describe the same set of accounts the server called "buffer". A card balance is
 * money already spent and not yet settled, so leaving `card` in that set would make this card's
 * warning contradict the figure printed directly above it.
 *
 * The backend half is pinned in `test_card_balance_sign.py`; this is the half that lives on the
 * other side of the API and cannot be reached from there. It was the last of the twenty-one money
 * sites with no card ever passing through it.
 */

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

vi.mock("@/hooks/use-api", () => ({
  useSafeToSpend: vi.fn(),
  useAccounts: vi.fn(),
  useFxRates: vi.fn(),
  useDashboardSummary: vi.fn(),
  useFirstWholeMonth: vi.fn(),
}));

const account = (over: Partial<AccountRead>): AccountRead => ({
  id: "acc",
  iban: "NL00BANK0000000000",
  name: "Account",
  balance: 0,
  currency: "EUR",
  is_active: true,
  hidden_by_user: false,
  is_manual: false,
  is_own_account: true,
  manual_account_kind: null,
  balance_source: "provider",
  balance_as_of: null,
  account_kind_source: null,
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  ...over,
});

/**
 * Upcoming bills of 300 against a 1000 current account: the low point is 700.
 *
 * `spentThisMonth` is a PARAMETER because this helper renders. Setting the summary mock after the
 * call and rendering again leaves both renders in the document, and a `queryBy…` then reads the
 * first one — which is how a withheld-figure test came back green against a card printing 73%.
 *
 * `firstWhole` is the first whole month the server names for the cashflow filter (#1744). The
 * default lies months before `as_of`, so the bar is drawn unless a test asks for a ledger that
 * began inside the month (#1538).
 */
function mount(
  accounts: AccountRead[],
  spentThisMonth: number | null = 1902,
  upcomingBills: number | null = 300,
  over: Partial<SafeToSpend> = {},
  firstWhole: string | null = "2026-02-01",
  fxRates: object = { rates: { EUR: 1 }, updated_at: {} },
) {
  vi.mocked(useApi.useSafeToSpend).mockReturnValue({
    data: {
      as_of: "2026-08-18",
      currency: "EUR",
      buffer: 1000,
      upcoming_bills: upcomingBills,
      safe_to_spend: 700,
      remaining_days: 13,
      per_day: 53.85,
      monthly_burn: 2000,
      runway_months: 0.5,
      bills: [],
      card_balances_due: 0,
      cards: [],
      ...over,
    } as unknown as SafeToSpend,
    isLoading: false,
    isFetching: false,
    isError: false,
    refetch: vi.fn(),
    dataUpdatedAt: Date.now(),
  } as unknown as ReturnType<typeof useApi.useSafeToSpend>);
  vi.mocked(useApi.useDashboardSummary).mockReturnValue({
    data: { total_expenses_month: spentThisMonth },
  } as unknown as ReturnType<typeof useApi.useDashboardSummary>);
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: accounts,
  } as unknown as ReturnType<typeof useApi.useAccounts>);
  vi.mocked(useApi.useFxRates).mockReturnValue({
    data: fxRates,
  } as unknown as ReturnType<typeof useApi.useFxRates>);
  vi.mocked(useApi.useFirstWholeMonth).mockReturnValue({
    data: { cashflow: firstWhole, spend: firstWhole },
  } as unknown as ReturnType<typeof useApi.useFirstWholeMonth>);
  // Inside the provider the board gives it, so a test can open the drawer.
  render(
    <CardDrawerProvider>
      <SafeToSpendCard />
    </CardDrawerProvider>,
  );
}

describe("SafeToSpendCard — a card is not a payment account", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("does not let a card's debt drag the low point under the threshold", () => {
    // Current account 1000, threshold 500, bills 300 -> low point 700, comfortably above.
    // Count the card's -250 and the low point becomes 450, and the reader is warned about a
    // shortfall that does not exist — money they already spent, subtracted a second time.
    mount([
      account({
        id: "chk",
        name: "Betaalrekening",
        balance: 1000,
        manual_account_kind: "checking",
        low_balance_threshold: 500,
      }),
      account({
        id: "card",
        iban: "1c1c1c1c-1111-2222-3333-444444444444",
        name: "ICS Visa",
        balance: -250,
        manual_account_kind: "card",
      }),
    ]);

    expect(screen.queryByText(/under your floor|onder je ondergrens/i)).not.toBeInTheDocument();
  });

  it("broker cash does not pad the low point", () => {
    // Current account 1000, threshold 900, bills 300 → low point 700: UNDER the floor, warn.
    // Count the broker's parked 600 and the low point reads 1300 — the warning disappears
    // because of money the reader has explicitly set aside to invest.
    mount([
      account({
        id: "chk",
        name: "Betaalrekening",
        balance: 1000,
        manual_account_kind: "checking",
        low_balance_threshold: 900,
      }),
      account({
        id: "brk",
        iban: "2b2b2b2b-1111-2222-3333-444444444444",
        name: "DEGIRO",
        balance: 600,
        manual_account_kind: "broker",
      }),
    ]);

    expect(screen.getByText(/under your floor|onder je ondergrens/i)).toBeInTheDocument();
  });

  it("does not take its threshold from a card", () => {
    // A card carrying a low_balance_threshold must not set the floor for payment accounts: it is
    // not an account anyone spends from. With the card counted, the floor becomes 900 and a
    // 700 low point trips a warning that belongs to no real account.
    mount([
      account({
        id: "chk",
        name: "Betaalrekening",
        balance: 1000,
        manual_account_kind: "checking",
        low_balance_threshold: 500,
      }),
      account({
        id: "card",
        iban: "1c1c1c1c-1111-2222-3333-444444444444",
        name: "ICS Visa",
        balance: -250,
        manual_account_kind: "card",
        low_balance_threshold: 900,
      }),
    ]);

    expect(screen.queryByText(/under your floor|onder je ondergrens/i)).not.toBeInTheDocument();
  });

  it("counts the very same row when it is NOT typed as a card", () => {
    // THE NON-VACUITY PROOF, and the reason the two tests above mean anything. Identical numbers,
    // one field different: untyped, the server counts the row in its buffer (a NULL cannot be told
    // from a checking account, deliberately; 750 since #1850, the card reads the server's buffer),
    // the low point falls to 450 and the warning fires.
    mount(
      [
        account({
          id: "chk",
          name: "Betaalrekening",
          balance: 1000,
          manual_account_kind: "checking",
          low_balance_threshold: 500,
        }),
        account({
          id: "card",
          iban: "1c1c1c1c-1111-2222-3333-444444444444",
          name: "ICS Visa",
          balance: -250,
          manual_account_kind: null,
        }),
      ],
      1902,
      300,
      { buffer: 750 },
    );

    expect(screen.getByText(/under your floor|onder je ondergrens/i)).toBeInTheDocument();
  });

  it("still warns when a real payment account drops under its own floor", () => {
    // The other half of the guard: excluding cards must not silence the warning the card exists
    // for. 600 buffer, 300 bills -> low point 300, under the 500 floor.
    mount(
      [
        account({
          id: "chk",
          name: "Betaalrekening",
          balance: 600,
          manual_account_kind: "checking",
          low_balance_threshold: 500,
        }),
        account({
          id: "card",
          iban: "1c1c1c1c-1111-2222-3333-444444444444",
          name: "ICS Visa",
          balance: -250,
          manual_account_kind: "card",
        }),
      ],
      1902,
      300,
      { buffer: 600 },
    );

    expect(screen.getByText(/under your floor|onder je ondergrens/i)).toBeInTheDocument();
  });

  it("names no low point when the bills are withheld, and still warns from the balance (#1349)", () => {
    /* The bill total in a currency with no rate comes back null. `?? 0` made the low point the
       balance itself — "Lowest point € 400" — as if nothing were due. The balance is already under
       the floor and bills only take it lower, so the warning stands; its amount is the dash. */
    mount(
      [
        account({
          id: "chk",
          name: "Betaalrekening",
          balance: 400,
          manual_account_kind: "checking",
          low_balance_threshold: 500,
        }),
      ],
      1902,
      null,
      { buffer: 400 },
    );

    const warning = screen.getByText(/under your floor|onder je ondergrens/i);
    expect(warning.textContent).toContain("—");
    expect(warning.textContent).not.toMatch(/400/);
    // Her F13 line (B3): the dash in the warning is explained once, at the card's foot.
    expect(document.querySelectorAll("[data-dash-legend]")).toHaveLength(1);
  });

  it("reads the server's buffer, converted once in the base, not a sum of its own (#1850)", () => {
    /* A pound account and a browser with no pound rate: folded here, the balance was NaN and the
       warning never fired. The server's buffer is the pound balance in the base. */
    mount(
      [
        account({
          id: "gbp",
          name: "Current account",
          balance: 400,
          currency: "GBP",
          manual_account_kind: "checking",
          low_balance_threshold: 500,
        }),
      ],
      1902,
      300,
      { buffer: 380 },
    );

    const warning = screen.getByText(/under your floor|onder je ondergrens/i);
    expect(warning.textContent).toContain("€80");
  });

  it("names a currency whose rate was typed without an ECB quote as one without a rate (#1850)", () => {
    mount(
      [account({ id: "chf", currency: "CHF", manual_account_kind: "checking", balance: 400 })],
      1902,
      300,
      {},
      "2026-02-01",
      { base: "EUR", rates: { EUR: 1, CHF: 1.05 }, updated_at: {}, without_a_quote: ["CHF"] },
    );

    expect(screen.getByText(/Rate for CHF unknown/)).toBeInTheDocument();
  });
});

describe("SafeToSpendCard — a closed or left-out account sets no floor (#1078)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  // Current account 1000 with no floor, bills 300: the low point is 700. A second payment account
  // with a floor of 900 puts 700 under the floor, while that account counts.
  const current = account({
    id: "chk",
    name: "Betaalrekening",
    balance: 1000,
    manual_account_kind: "checking",
  });
  const old = (over: Partial<AccountRead>) =>
    account({
      id: "old",
      iban: "NL00BANK0000001078",
      name: "Old current account",
      balance: 0,
      manual_account_kind: "checking",
      low_balance_threshold: 900,
      ...over,
    });

  it.each([
    ["closed", { closed_on: "2026-08-10" }],
    ["left out of the figures", { counts_in: false }],
  ])("raises no warning from an account %s under its floor", (_how, over) => {
    mount([current, old(over)]);

    expect(screen.queryByText(/under your floor|onder je ondergrens/i)).not.toBeInTheDocument();
  });

  it("warns from the same account while it is open and counted", () => {
    mount([current, old({ closed_on: null, counts_in: true })]);

    expect(screen.getByText(/under your floor|onder je ondergrens/i)).toBeInTheDocument();
  });

  it("waits, as with no account, when every account is closed or left out (#2172)", () => {
    mount([old({ closed_on: "2026-08-10" }), old({ id: "out", counts_in: false })]);

    expect(screen.getByText(/As soon as your first transactions arrive/)).toBeInTheDocument();
  });
});

/**
 * THE BAR ANSWERS THE QUESTION IT ASKS — "N% of your month's room used".
 *
 * It did not. The fill read `monthly_burn / (safe_to_spend + monthly_burn)`, and `monthly_burn` is
 * a SIX-MONTH TRIMMED MEAN of past months' expenses: a figure that does not move when you spend.
 * Its denominator added a balance to a historical flow. Measured on the live install — € 3.225 of
 * average against € 3.415 actually spent — the card printed "12% of your month's room used" for a
 * month that was essentially over.
 *
 * THIS IS NOT A DAY-ONE DEFECT, which is the whole reason it lasted eight months: with history the
 * two figures sit close together and the bar looks plausible. Day one is only where they separate
 * far enough to see — there it printed "0% of your month's room used" beside "97% of the month
 * gone", with € 157 spent.
 *
 * The definition is the designer's (`SPEC/orb-maandruimte.md`) and the orb beside this card has
 * always used it. `month-room.test.ts` pins the arithmetic and the complement; this pins that the
 * card is wired to it.
 */
describe("the month's room", () => {
  it("measures the fill against what was actually spent this month", () => {
    // safe 700, spent 300 -> room 1000, so 30% used. The old arithmetic gave
    // 2000 / (700 + 2000) = 74% on this same response, whatever had been spent.
    mount([account({ balance: 1000 })], 300);
    expect(screen.getByText(/\b30\s*%/)).toBeInTheDocument();
    expect(screen.queryByText(/\b74\s*%/), "the six-month mean is not this month").toBeNull();
  });

  it("moves when the month's spending moves — the whole point of the figure", () => {
    // safe 700, spent 2100 -> room 2800 -> 75%. Under the old denominator this response and the
    // one above printed the identical 74%, because neither read what was spent.
    mount([account({ balance: 1000 })], 2100);
    expect(screen.getByText(/\b75\s*%/)).toBeInTheDocument();
  });

  it("draws no bar at all when the month's spending is withheld", () => {
    // WITHHELD IS NOT ZERO: `?? 0` here would fill the bar to nothing and call it a measurement.
    mount([account({ balance: 1000 })], null);
    /* ON THE WORDS, NOT ON THE PER-CENT SIGN. The card splits this sentence around its figure —
       a bold "73%" in one span and " of your month's room used" in the next — so a matcher
       spanning the two matches no single text node and passes whatever the card renders. */
    expect(screen.queryByText(/room used|maandruimte gebruikt/i)).toBeNull();
  });

  it("still prints the amount when the bar is withheld — the sum stays", () => {
    mount([account({ balance: 1000 })], null);
    // The 40px answer, which is what the card exists for. `getAllByText` because 700 also stands
    // in the drawer's own breakdown, and a bar that is withheld must take neither of them with it.
    const answer = screen.getAllByText(/700/)[0];
    expect(answer, "the card's own answer does not depend on the bar").toBeInTheDocument();
  });
});

/**
 * THE PACE WAITS FOR A MONTH THE LEDGER SAW WHOLE (#1538).
 *
 * Measured on a fresh install whose first booking fell on 23 September, with today the 25th: the
 * fill stood at 6% under a tick at 83%, and the full card says the same in words — a pace for a
 * month nobody had watched. Decision A: under the minimum the card says nothing, so the bar and
 * both sentences leave and nothing new takes their place. The figure above them stays.
 */
describe("the pace waits for a whole month (#1538)", () => {
  beforeEach(() => vi.clearAllMocks());
  // The measured day one: € 2.418,10 safe to spend, € 156,90 spent, the 25th of a 30-day month.
  const DAY_ONE = { as_of: "2026-09-25", safe_to_spend: 2418.1, remaining_days: 6 };
  const fill = () => document.querySelector('[class*="transition-[width]"]');
  const tick = () => document.querySelector("span.absolute.bg-warn");

  it("draws no bar and says no pace when the ledger began inside the month", () => {
    // A ledger from 23 September: its first whole month is October.
    mount([account({ balance: 2418.1 })], 156.9, 0, DAY_ONE, "2026-10-01");
    expect(fill(), "the fill").toBeNull();
    expect(tick(), "the tick").toBeNull();
    // On the words, not on the per-cent sign: the figure sits in a span of its own.
    expect(screen.queryByText(/room used/i)).toBeNull();
    expect(screen.queryByText(/month gone/i)).toBeNull();
    expect(
      screen.getAllByText(/2[.,]418/)[0],
      "the answer is not part of the pace",
    ).toBeInTheDocument();
  });

  it("draws both once the ledger holds the month's 1st", () => {
    // The non-vacuity proof: the same figures and the same matchers, on a ledger that began on
    // the 1st itself, so "on or before" is pinned at its edge as well.
    mount([account({ balance: 2418.1 })], 156.9, 0, DAY_ONE, "2026-09-01");
    expect(fill()).not.toBeNull();
    expect(tick()).not.toBeNull();
    expect(screen.getByText(/room used/i)).toBeInTheDocument();
    expect(screen.getByText(/month gone/i)).toBeInTheDocument();
  });
});

/**
 * Her F13 line under the card — her answer B3 of 24 September 2026: once per card while it prints
 * a dash, and gone when it prints none.
 */
describe("her line for the dash (B3)", () => {
  beforeEach(() => vi.clearAllMocks());
  const legends = () => document.querySelectorAll("[data-dash-legend]");

  it("stands once under the card when the bills are withheld, in the shape the server sends", () => {
    /* `safe_to_spend.py` returns no figure once the bills are unknown: the headline and the foot's
       committed total both print the dash. One line for both. */
    mount([account({ balance: 1000 })], 300, null, {
      safe_to_spend: null,
      per_day: null,
      bills: [{ label: "Rent", amount: null, expected_date: "2026-08-25" }],
    } as unknown as Partial<SafeToSpend>);
    expect(legends()).toHaveLength(1);
  });

  it("stands for a runway nobody could measure, the one dash on an otherwise whole card", () => {
    mount([account({ balance: 1000 })], 300, 300, { runway_months: null });
    expect(legends()).toHaveLength(1);
  });

  it("is gone when every figure on the card was measured", () => {
    mount([account({ balance: 1000 })], 300);
    expect(legends()).toHaveLength(0);
  });
});

/**
 * Her F13 line in the drawer — her answer of 25 September 2026: the drawer is a surface of its
 * own, so a bill it could not convert earns one line at its foot.
 */
describe("her line for the dash in the drawer", () => {
  beforeEach(() => vi.clearAllMocks());
  const RENT = { label: "Rent", expected_date: "2026-08-25", category_id: null };

  const openDrawer = () => {
    fireEvent.click(screen.getByRole("button", { name: "More options" }));
    return screen.getByRole("region", { name: /upcoming bills/i });
  };

  it("stands once at the drawer's foot when a bill there could not be converted", () => {
    mount([account({ balance: 1000 })], 300, null, {
      safe_to_spend: null,
      per_day: null,
      bills: [{ ...RENT, amount: null }],
    });
    const drawer = openDrawer();
    const lines = drawer.querySelectorAll("[data-dash-legend]");
    expect(lines).toHaveLength(1);
    expect(drawer.lastElementChild).toBe(lines[0]);
  });

  it("is not in a drawer whose every figure was measured", () => {
    mount([account({ balance: 1000 })], 300, 300, { bills: [{ ...RENT, amount: 300 }] });
    expect(openDrawer().querySelector("[data-dash-legend]")).toBeNull();
  });
});

/**
 * A WITHHELD FIGURE HAS NO DIRECTION (#1458). With a bill in a currency without a rate the server
 * sends no safe-to-spend at all, and `!positive` read that as negative: the dash stood in the
 * expense ink under "Short of this month's known bills", a shortfall nobody had measured, and the
 * drawer printed its minus in front of the bill's dash — a negative nothing. Her F13 sets the dash
 * in the muted ink.
 */
describe("a withheld figure is not a shortfall (#1458)", () => {
  beforeEach(() => vi.clearAllMocks());
  const withheld = {
    safe_to_spend: null,
    per_day: null,
    bills: [{ label: "Rent", amount: null, expected_date: "2026-08-25" }],
  } as unknown as Partial<SafeToSpend>;
  const short = /short of this month|tekort voor de bekende/i;
  const answer = () => {
    const spans = Array.from(document.querySelectorAll("span"));
    return spans.find((el) => el.className.includes("text-[40px]"))!;
  };

  it("sets the answer's dash in the muted ink and names no shortfall", () => {
    mount([account({ balance: 1000 })], 300, null, withheld);
    expect(answer().textContent).toBe(NOT_MEASURED);
    expect(answer()).toHaveClass("text-text-muted");
    // The foot's committed total prints the dash too; neither may wear the expense ink.
    const dashes = screen.getAllByText(NOT_MEASURED);
    expect(dashes.length).toBeGreaterThanOrEqual(2);
    for (const dash of dashes) expect(dash).not.toHaveClass("text-expense");
    expect(screen.queryByText(short)).toBeNull();
  });

  it("still names a measured shortfall, in the expense ink", () => {
    // The non-vacuity proof: the same matchers find the sentence and the ink below zero.
    mount([account({ balance: 1000 })], 300, 300, { safe_to_spend: -120 });
    expect(answer()).toHaveClass("text-expense");
    expect(screen.getByText(short)).toBeInTheDocument();
  });

  it("prints no minus in front of a withheld bill in the drawer", () => {
    mount([account({ balance: 1000 })], 300, null, withheld);
    fireEvent.click(screen.getByRole("button", { name: "More options" }));
    const drawer = screen.getByRole("region", { name: /upcoming bills/i });
    expect(drawer.textContent).toContain("Rent");
    expect(drawer.textContent).not.toContain(`\u2212${NOT_MEASURED}`);
  });
});

/**
 * WHAT IS OPEN ON THE CARDS, ITS OWN LINE UNDER THE BILLS (#1824). The owner's decision of 30
 * September 2026: safe to spend subtracts the open credit-card balance, and the drawer says so as
 * *Card balances due*, with its total and one row per card. The server sets the card's own payment
 * out of the bills, so the drawer lists that money once, and its closing line is what the figure
 * above already holds back: the bills and the cards together.
 */
describe("card balances due (#1824)", () => {
  beforeEach(() => vi.clearAllMocks());
  const RENT = { label: "Rent", amount: 1000, expected_date: "2026-08-28", category_id: null };
  const VISA = {
    account_id: "card_visa",
    name: "Visa",
    currency: "EUR",
    native_amount: 900,
    amount: 900,
  };
  const openDrawer = () => {
    fireEvent.click(screen.getByRole("button", { name: "More options" }));
    return screen.getByRole("region", { name: /upcoming bills/i });
  };

  it("lists each card under the bills, with the cards' total, and closes on both together", () => {
    mount([account({ balance: 3000 })], 300, 1000, {
      buffer: 3000,
      safe_to_spend: 1100,
      card_balances_due: 900,
      bills: [RENT],
      cards: [VISA],
    });
    const drawer = openDrawer();

    const line = within(drawer).getByText("Card balances due");
    expect(line.parentElement?.textContent).toMatch(/900/);
    const row = within(drawer).getByText("Visa").closest("li");
    expect(row?.textContent).toMatch(/900/);
    // Under the bills: the rent's row comes before the card's line in the drawer.
    const rent = within(drawer).getByText("Rent");
    expect(rent.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // The closing line is what the figure above holds back: 1,000 of bills and 900 on the card.
    const closing = within(drawer).getByText(/already deducted/i).parentElement;
    expect(closing?.textContent).toMatch(/1[.,]?900/);
    expect(drawer.querySelector("[data-dash-legend]")).toBeNull();
  });

  it("opens on the cards alone when no bill is due", () => {
    mount([account({ balance: 3000 })], 300, 0, {
      buffer: 3000,
      safe_to_spend: 2100,
      card_balances_due: 900,
      bills: [],
      cards: [VISA],
    });
    const drawer = openDrawer();
    expect(within(drawer).getByText("Visa")).toBeInTheDocument();
  });

  it("prints the dash for a card it could not convert, and her line at the drawer's foot", () => {
    mount([account({ balance: 3000 })], 300, 0, {
      buffer: 3000,
      safe_to_spend: null,
      per_day: null,
      card_balances_due: null,
      bills: [],
      cards: [{ ...VISA, name: "Barclaycard", currency: "GBP", native_amount: 500, amount: null }],
    });
    const drawer = openDrawer();
    const row = within(drawer).getByText("Barclaycard").closest("li");
    expect(row?.textContent).toContain(NOT_MEASURED);
    expect(row?.textContent).not.toContain(`\u2212${NOT_MEASURED}`);
    expect(within(drawer).getByText("Card balances due").parentElement?.textContent).toContain(
      NOT_MEASURED,
    );
    expect(drawer.querySelectorAll("[data-dash-legend]")).toHaveLength(1);
  });

  it("holds the cards in the foot's Committed, so Buffer − Committed is the figure above (#1883)", () => {
    mount([account({ balance: 3000 })], 300, 1000, {
      buffer: 3000,
      safe_to_spend: 1100,
      card_balances_due: 900,
      bills: [RENT],
      cards: [VISA],
    });
    const foot = document.querySelector("[data-committed]");
    expect(foot?.textContent).toContain("Committed to 1 recurring charge and your card balances");
    // 1,000 of bills and 900 on the card: 3,000 − 1,900 = 1,100, the answer at the top.
    expect(foot?.textContent).toMatch(/1[.,]?900/);
  });

  it("says the drawer's money is still leaving the account, not only this month (#1883)", () => {
    mount([account({ balance: 3000 })], 300, 1000, {
      buffer: 3000,
      safe_to_spend: 1100,
      card_balances_due: 900,
      bills: [RENT],
      cards: [VISA],
    });
    expect(within(openDrawer()).getByText("still leaving your account")).toBeInTheDocument();
  });

  it("says nothing about cards when there is none", () => {
    mount([account({ balance: 1000 })], 300, 300, { bills: [{ ...RENT, amount: 300 }] });
    expect(within(openDrawer()).queryByText("Card balances due")).toBeNull();
  });

  it("asks under a loan's installment about the payment read as an extra (#2953)", () => {
    const doubt = { transaction_id: "tx_loan", booking_date: "2026-06-21", amount: 500 };
    mount([account({ balance: 1000 })], 300, 800, {
      bills: [
        { ...RENT, amount: 300 },
        { ...RENT, label: "Mortgage", amount: 500, payment_in_doubt: doubt },
      ],
    });
    const drawer = within(openDrawer());
    expect(drawer.getAllByText(/an installment or an extra repayment/)).toHaveLength(1);
    expect(drawer.getByRole("button", { name: "An installment" })).toBeInTheDocument();
  });

  it("asks once, on the payee's first bill, whether two bills to it are one (#2991)", () => {
    const duplicate = {
      key_kind: "iban",
      key_value: "NL11PLAN2991101",
      streams: "monthly:4:0:,monthly:25:0:",
      state: "suspected" as const,
    };
    mount([account({ balance: 1000 })], 300, 397.47, {
      bills: [
        { ...RENT, amount: 300 },
        { ...RENT, label: "Netflix", amount: 67.48, duplicate },
        { ...RENT, label: "Netflix", amount: 29.99 },
      ],
    });
    const drawer = within(openDrawer());
    expect(drawer.getAllByText(/more than one bill/)).toHaveLength(1);
    expect(drawer.getByRole("button", { name: "Same bill, merge" })).toBeInTheDocument();
    expect(drawer.getByRole("button", { name: "Different bills, keep both" })).toBeInTheDocument();
  });
});

/**
 * THE CARDS ARE IN THE FLOOR AND IN THE SHORTFALL (#2011). The owner's decision of 30 September
 * 2026 put what is open on the cards into Safe to spend (#1824), and two lines on this card kept
 * the old sum: the floor warning's lowest point was the buffer minus the bills alone, and the
 * shortfall said "Short of this month's known bills" for a figure the cards had taken below zero.
 */
describe("the cards in the lowest point and in the shortfall (#2011)", () => {
  beforeEach(() => vi.clearAllMocks());
  const VISA = {
    account_id: "card_visa",
    name: "Visa",
    currency: "EUR",
    native_amount: 250,
    amount: 250,
  };
  const checking = (balance: number) =>
    account({ id: "chk", balance, manual_account_kind: "checking", low_balance_threshold: 500 });

  it("takes what is open on the cards off the lowest point", () => {
    // 1,000 buffer, 300 of bills, 250 on the card: the lowest point is 450, under the 500 floor.
    // Without the card it read 700 and no warning stood.
    mount([checking(1000)], 1902, 300, {
      buffer: 1000,
      safe_to_spend: 450,
      card_balances_due: 250,
      cards: [VISA],
    });
    const warning = screen.getByText(/under your floor|onder je ondergrens/i);
    expect(warning.textContent).toContain("€450");
  });

  it("names no lowest point when the cards are withheld, and still warns from the balance", () => {
    // The buffer is already under the floor. Without the cards the warning named 400 − 300 = 100.
    mount([checking(400)], 1902, 300, {
      buffer: 400,
      safe_to_spend: null,
      per_day: null,
      card_balances_due: null,
      cards: [{ ...VISA, currency: "GBP", amount: null }],
    });
    const warning = screen.getByText(/under your floor|onder je ondergrens/i);
    expect(warning.textContent).toContain(NOT_MEASURED);
    expect(warning.textContent).not.toMatch(/100/);
  });

  it.each([
    ["the bills and the cards", 300, [{ label: "Rent", amount: 300, expected_date: "2026-08-28" }]],
    ["the cards alone", 0, []],
  ])("names %s in the shortfall when a card is open", (_case, bills, rows) => {
    mount([checking(1000)], 1902, bills, {
      buffer: 1000,
      safe_to_spend: -120,
      // 1,000 − bills − cards = −120.
      card_balances_due: 1120 - bills,
      bills: rows,
      cards: [VISA],
    } as unknown as Partial<SafeToSpend>);
    const said = bills > 0 ? /known bills and your card balances/i : /short of your card balances/i;
    expect(screen.getByText(said)).toBeInTheDocument();
  });
});

/**
 * A ROW ITS CARD COVERS IS NO BILL (#3065). After "same", a card payee's bills keep one row at zero, only
 * to carry the answer: its card's balance is what is set aside for it. The drawer lists it, where the
 * answer is changed, and the foot and the shortfall name the cards alone, as they did before that row
 * stayed.
 */
describe("a row its card covers (#3065)", () => {
  beforeEach(() => vi.clearAllMocks());
  const COVERED = {
    label: "ICS Card Services",
    amount: 0,
    expected_date: "2026-08-20",
    category_id: null,
    covered_by_card: true,
  };
  const ICS = {
    account_id: "card_ics",
    name: "ICS",
    currency: "EUR",
    native_amount: 50,
    amount: 50,
  };

  it("names the cards alone in the foot, and the drawer still lists the row", () => {
    mount([account({ balance: 1000 })], 300, 0, {
      buffer: 1000,
      safe_to_spend: 950,
      card_balances_due: 50,
      bills: [COVERED],
      cards: [ICS],
    });
    const foot = document.querySelector("[data-committed]");
    expect(foot?.textContent).toContain("Committed to your card balances");
    expect(foot?.textContent).not.toContain("recurring charge");
    fireEvent.click(screen.getByRole("button", { name: "More options" }));
    const drawer = screen.getByRole("region", { name: /upcoming bills/i });
    expect(within(drawer).getByText("ICS Card Services")).toBeInTheDocument();
  });

  it("names the cards alone in the shortfall", () => {
    mount([account({ balance: 1000 })], 1902, 0, {
      buffer: 1000,
      safe_to_spend: -120,
      card_balances_due: 1120,
      bills: [COVERED],
      cards: [ICS],
    } as unknown as Partial<SafeToSpend>);
    expect(screen.getByText(/short of your card balances/i)).toBeInTheDocument();
    expect(screen.queryByText(/known bills and your card balances/i)).toBeNull();
  });
});

/** How old the figure is, beside it: a bank read days ago leaves out what was spent since. */
describe("SafeToSpendCard — the age of the amount", () => {
  const ago = (hours: number) =>
    new Date(Date.now() - hours * 3_600_000).toISOString().slice(0, 19);
  const linked = (over: Partial<AccountRead>) =>
    account({ manual_account_kind: "checking", ...over });

  it("says when the oldest linked account behind it was read", () => {
    mount([linked({ id: "a", last_synced: ago(0) }), linked({ id: "b", last_synced: ago(5) })]);
    expect(screen.getByText("updated 5 hours ago")).toBeInTheDocument();
  });

  it("names the one account that runs behind, and drops the reassuring line", () => {
    mount([
      linked({ id: "a", name: "ING", last_synced: ago(1) }),
      linked({ id: "b", name: "Triodos", last_synced: ago(24 * 5) }),
    ]);
    expect(screen.getByText(/^Triodos, last updated: 5 days ago\./)).toBeInTheDocument();
    expect(screen.queryByText(/^updated /)).not.toBeInTheDocument();
  });

  it("counts them when there are more", () => {
    mount([
      linked({ id: "a", last_synced: ago(24 * 4) }),
      linked({ id: "card", manual_account_kind: "card", last_synced: ago(24 * 6) }),
    ]);
    expect(
      screen.getByText(/^2 accounts are behind\. Oldest update: 6 days ago\./),
    ).toBeInTheDocument();
  });

  it("names the day itself once it is more than a week ago", () => {
    mount([linked({ name: "ING", last_synced: ago(24 * 30) })]);
    expect(screen.getByText(/^ING, last updated: \d+ \w+\.? /)).toBeInTheDocument();
  });

  it("takes the day of the balance when the bank renewed the account without one", () => {
    mount([linked({ name: "ING", last_synced: ago(1), balance_as_of: ago(24 * 5).slice(0, 10) })]);
    expect(screen.getByText(/^ING, last updated: 5 days ago\./)).toBeInTheDocument();
  });

  it("reads nothing off an account that is not in the figure, or that no bank updates", () => {
    mount([
      linked({ id: "hand", is_manual: true, last_synced: ago(24 * 9) }),
      linked({ id: "sav", manual_account_kind: "savings", last_synced: ago(24 * 9) }),
      linked({ id: "own", is_manual: true, last_synced: null }),
      linked({ id: "pot", manual_account_kind: "savings", last_synced: null }),
    ]);
    expect(screen.queryByText(/updated|first sync/)).not.toBeInTheDocument();
  });

  it("names a linked account whose first sync never finished, and vouches for none of the others", () => {
    mount([
      linked({ id: "a", name: "ING", last_synced: ago(0) }),
      linked({ id: "card", name: "Visa", manual_account_kind: "card", last_synced: null }),
    ]);
    expect(screen.getByText(/^The first sync of Visa has not finished/)).toBeInTheDocument();
    expect(screen.queryByText(/updated/)).not.toBeInTheDocument();
  });

  it("counts them when there are more without a first sync", () => {
    mount([linked({ id: "a", last_synced: null }), linked({ id: "b", last_synced: null })]);
    expect(screen.getByText(/^The first sync of 2 accounts has not finished/)).toBeInTheDocument();
  });

  it("says both when one runs behind and another had no first sync", () => {
    mount([
      linked({ id: "a", name: "ING", last_synced: ago(24 * 5) }),
      linked({ id: "b", name: "Triodos", last_synced: null }),
    ]);
    expect(screen.getByText(/^ING, last updated: 5 days ago\./)).toBeInTheDocument();
    expect(screen.getByText(/^The first sync of Triodos has not finished/)).toBeInTheDocument();
  });
});
