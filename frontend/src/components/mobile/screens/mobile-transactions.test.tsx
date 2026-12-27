/**
 * The phone shell copied the data and not the rules (#463, #477).
 *
 * Two things this screen never learned, and they are here in one file because they are one pass
 * over one component.
 *
 * AN INTERNAL TRANSFER HAS NO DIRECTION. Moving your own money between your own accounts is
 * neither income nor an expense, and colouring it green or red says it is. The desktop row has
 * branched on `is_internal_transfer` for months and takes `--c-transfer`, the one colour that means
 * "this is a move"; the phone picked its class from the sign alone. It is the single distinction
 * the transaction list exists to make visible.
 *
 * AND THE URL IS THE INTENT. `grep -n searchParams` on this file returned nothing, so a shared or
 * bookmarked filtered link opened unfiltered on a phone and `?new=1` opened the tab with no form.
 * The five states were already here; only the reading was missing. The parameter names are the
 * desktop's, because a link has to mean the same thing on both.
 */
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";

import type { TransactionRead } from "@/lib/types";
import { formatEur } from "@/lib/utils";

const txn = (over: Partial<TransactionRead>): TransactionRead =>
  ({
    id: "txn_1",
    account_id: "acc_current",
    booking_date: "2026-07-01",
    value_date: "2026-07-01",
    amount: -42.5,
    currency: "EUR",
    counterparty_name: "Coffee Shop",
    counterparty_iban: "NL12TEST0000000012",
    description: "Koffie",
    raw_payload: { source: "test" },
    category_id: null,
    is_manual_override: false,
    is_internal_transfer: false,
    matched_transfer_id: null,
    notes: null,
    tags: null,
    splits: null,
    categorization_source: null,
    default_category_id: null,
    categorization_confidence: null,
    created_at: "2026-07-01T10:00:00Z",
    updated_at: "2026-07-01T10:00:00Z",
    import_source: "psd2",
    ...over,
  }) as TransactionRead;

const state = {
  rows: [] as TransactionRead[],
  params: new URLSearchParams(""),
  lastFilter: undefined as Record<string, unknown> | undefined,
  /** Every search the screen asked for, in order — one per render. */
  searches: [] as unknown[],
  /** The pages as the server answered them, when a test answers them badly (#1788). */
  pages: undefined as unknown[] | undefined,
};

vi.mock("framer-motion", async () => {
  const React = await import("react");
  // One component per tag: a new one at every read is a new type at every render, and React
  // remounts the sheet under it, so a field loses its focus after the first letter.
  const made = new Map<string, unknown>();
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        if (!made.has(tag)) {
          const Comp = React.forwardRef(
            ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
              React.createElement(tag, { ...props, ref }, children),
          );
          Comp.displayName = `motion.${tag}`;
          made.set(tag, Comp);
        }
        return made.get(tag);
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => state.params,
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useAccounts: () => ({ data: [], isLoading: false }),
    useCategories: () => ({ data: [], isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    // The screen reads pages (#795): one page holding the fixture rows, and no next one.
    useTransactionPages: (filter: Record<string, unknown>) => {
      state.lastFilter = filter;
      state.searches.push(filter.search);
      return {
        data: {
          pages: state.pages ?? [
            { items: state.rows, total: state.rows.length, page: 1, page_size: 50, pages: 1 },
          ],
          pageParams: [1],
        },
        isLoading: false,
        isFetching: false,
        isFetchingNextPage: false,
        hasNextPage: false,
        fetchNextPage: vi.fn(),
        isError: false,
        refetch: vi.fn(),
      };
    },
    useTransactionSummary: () => ({ data: undefined, isLoading: false, isError: false }),
  };
});

import { MobileTransactions } from "./mobile-transactions";

beforeEach(() => {
  state.rows = [];
  state.params = new URLSearchParams("");
  state.lastFilter = undefined;
  state.searches = [];
  state.pages = undefined;
});

describe("a transfer on the phone", () => {
  it("is drawn in the transfer colour, not as income or as spending", async () => {
    // The same €750 as an ordinary payment would be red, and as an incoming one green. It is
    // neither: the money did not leave.
    state.rows = [txn({ amount: -750, is_internal_transfer: true, counterparty_name: "Savings" })];
    render(<MobileTransactions />);

    await waitFor(() => expect(screen.getByText("Savings")).toBeInTheDocument());
    const amount = screen.getByText(/750/);
    expect(amount.className).toContain("text-transfer");
    expect(amount.className).not.toContain("text-expense");
    expect(amount.className).not.toContain("text-income");
  });

  it("still colours an ordinary payment as spending", () => {
    // The branch must not swallow the case it was added beside.
    state.rows = [txn({ amount: -42.5 })];
    render(<MobileTransactions />);
    const amount = screen.getByText(/42/);
    expect(amount.className).toContain("text-expense");
  });

  it("still colours money coming in as income", () => {
    // A figure the screen prints ONCE: it also shows the net of the loaded rows above the list, so
    // a round number matches twice and the assertion picks whichever came first.
    state.rows = [txn({ amount: 1234.56, counterparty_name: "Salary" })];
    render(<MobileTransactions />);
    const amount = screen.getByText(/1[.,]?234/);
    expect(amount.className).toContain("text-income");
  });
});

describe("a phone row is named as the desktop row is", () => {
  it("stands under the reader's own name for the counterparty", () => {
    // The name the phone's own detail panel saves; the row kept the bank's code under it.
    state.rows = [
      txn({
        counterparty_name: "CCV*BAKKERIJ 0412 AMSTERDAM",
        counterparty_label: "Bakery on the corner",
      }),
    ];
    render(<MobileTransactions />);

    expect(screen.getByText("Bakery on the corner")).toBeInTheDocument();
    expect(screen.queryByText("CCV*BAKKERIJ 0412 AMSTERDAM")).not.toBeInTheDocument();
  });

  it("names a row without a counterparty by its description, not as uncategorized", () => {
    // Bank interest, bank costs, many card rows: no counterparty. Every one read "Uncategorized".
    state.rows = [
      txn({
        amount: 1.23,
        counterparty_name: null,
        counterparty_iban: null,
        description: "Rente over het 3e kwartaal",
      }),
    ];
    render(<MobileTransactions />);

    expect(screen.getByText("Rente over het 3e kwartaal")).toBeInTheDocument();
    expect(screen.queryByText("Uncategorized")).not.toBeInTheDocument();
  });
});

describe("a row in another currency (#2004)", () => {
  it("carries its own currency's sign, and all of its decimals", () => {
    // Every row was written in the base: $12.50 read €12.50, and a dinar row lost its third decimal.
    state.rows = [
      txn({ id: "t_usd", amount: -12.5, currency: "USD", counterparty_name: "Diner" }),
      txn({ id: "t_kwd", amount: -1.234, currency: "KWD", counterparty_name: "Souk" }),
    ];
    render(<MobileTransactions />);
    const diner = screen.getByText("Diner").closest("button")!.textContent;
    expect(diner).toContain(formatEur(12.5, "exact", "USD"));
    expect(diner).not.toContain(formatEur(12.5, "exact", "EUR"));
    expect(screen.getByText("Souk").closest("button")!.textContent).toContain(
      formatEur(1.234, "exact", "KWD"),
    );
  });
});

describe("a link into the phone transactions screen", () => {
  it("arrives with the filters it named", async () => {
    // THE ASSERTION #477 WAS FILED FOR. A shared or bookmarked link opened unfiltered.
    state.params = new URLSearchParams(
      "txn_q=coffee&txn_accs=acc_a,acc_b&txn_cats=cat_x&txn_dir=debit",
    );
    render(<MobileTransactions />);

    await waitFor(() => expect(state.lastFilter).toBeDefined());
    expect(state.lastFilter).toMatchObject({
      search: "coffee",
      account_ids: ["acc_a", "acc_b"],
      category_ids: ["cat_x"],
      direction: "debit",
    });
  });

  it("opens the form when the link asks for it", () => {
    state.params = new URLSearchParams("new=1");
    render(<MobileTransactions />);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("opens the statement import when the link asks for it (#1832)", () => {
    state.params = new URLSearchParams("import=1");
    render(<MobileTransactions />);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("opens no form and no filters when the link asks for nothing", () => {
    // The half that keeps the others honest: an unparameterised visit must be untouched.
    render(<MobileTransactions />);
    expect(screen.queryByRole("dialog")).toBeNull();
    // The filter OMITS what is empty rather than sending it blank, so absence is the assertion.
    expect(state.lastFilter).not.toHaveProperty("search");
    expect(state.lastFilter).not.toHaveProperty("direction");
    expect(state.lastFilter).not.toHaveProperty("account_ids");
  });

  it("ignores a direction it does not know", () => {
    // `?txn_dir=sideways` is not a third direction; it is a typo, and the screen falls back to all.
    state.params = new URLSearchParams("txn_dir=sideways");
    render(<MobileTransactions />);
    expect(state.lastFilter).not.toHaveProperty("direction");
    expect(state.lastFilter).not.toHaveProperty("kind");
  });

  it("leaves transfers between your own accounts out of Expenses and Income, as the desktop does", async () => {
    /* The direction alone listed every transfer to savings under Expenses (and every transfer in
       under Income), beside a net line that leaves them out: the kind goes with it. */
    state.params = new URLSearchParams("txn_dir=debit");
    const { unmount } = render(<MobileTransactions />);
    await waitFor(() =>
      expect(state.lastFilter).toMatchObject({ direction: "debit", kind: "spending" }),
    );
    unmount();

    state.params = new URLSearchParams("txn_dir=credit");
    render(<MobileTransactions />);
    await waitFor(() =>
      expect(state.lastFilter).toMatchObject({ direction: "credit", kind: "income" }),
    );
  });
});

describe("searching and filtering on the phone (#1389)", () => {
  it("asks for a typed search once the typing rests, not for every letter", async () => {
    const user = userEvent.setup({ delay: null });
    render(<MobileTransactions />);

    await user.type(screen.getByPlaceholderText(/^Search by/), "heijn");

    await waitFor(() => expect(state.lastFilter).toMatchObject({ search: "heijn" }));
    // Every letter used to send a page and a summary: "h", "he", "hei" and on.
    expect(state.searches).not.toContain("hei");
  });

  it("reads a comma in the amount range, and sends nothing for an amount it cannot read", async () => {
    // `Number("12,50")` is NaN, and NaN went to the server as text.
    const user = userEvent.setup({ delay: null });
    render(<MobileTransactions />);
    await user.click(screen.getByRole("button", { name: "Filters" }));

    const min = screen.getByPlaceholderText("Min");
    await user.type(min, "12,50");
    expect(state.lastFilter).toMatchObject({ min_amount: 12.5 });

    await user.clear(min);
    await user.type(min, "twaalf");
    expect(state.lastFilter).not.toHaveProperty("min_amount");
    await user.tab();
    expect(screen.getByText("I can't read that amount.")).toHaveAttribute("role", "alert");
    expect(min).toHaveAttribute("aria-invalid", "true");
  });

  it("offers best match beside the date and the amount in the sort", async () => {
    const user = userEvent.setup({ delay: null });
    render(<MobileTransactions />);
    await user.click(screen.getByRole("button", { name: "Filters" }));

    await user.click(screen.getByRole("button", { name: "Best match" }));

    expect(state.lastFilter).toMatchObject({ sort_by: "best_match" });
  });
});

describe("the line above the list (#1538)", () => {
  it("prints no net over a list with no rows, and the net once there is a row", () => {
    /* An empty instance read "0 shown · net +€ 0": the sum of nothing, which the desktop foot has
       never printed. The count stays; the net waits for a row to be the net of. */
    const { unmount } = render(<MobileTransactions />);
    expect(screen.getByText("0 shown")).toBeInTheDocument();
    expect(screen.queryByText("net")).toBeNull();
    unmount();

    state.rows = [txn({})];
    render(<MobileTransactions />);
    expect(screen.getByText("net")).toBeInTheDocument();
  });
});

describe("a page answered in the wrong shape (#1788)", () => {
  /* `pages.flatMap((page) => page.items)` took a page without `items` as a row of `undefined`, and
     the list then read `booking_date` off it: the app-wide error screen replaced the phone shell.
     Measured by `e2e/bad-api-answers.spec.ts` on its "empty" and "wrong shape" answers. */
  it.each([
    ["an empty object", [{}]],
    ["a list where the page belongs", [[{ items: [txn({})], total: 1, page: 1, pages: 1 }]]],
  ])("reads %s as no rows, under the load-failed sentence", (_what, pages) => {
    state.pages = pages;
    render(<MobileTransactions />);

    expect(screen.getByText("Could not load transactions.")).toBeInTheDocument();
    expect(screen.getByText("0 shown")).toBeInTheDocument();
    expect(screen.queryByText("No transactions found")).toBeNull();
  });
});
