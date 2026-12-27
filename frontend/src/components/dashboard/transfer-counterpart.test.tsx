/**
 * A transfer names the account it went to, whichever page it is on (#555).
 *
 * The table resolved the counterpart from `pageItems` — the rows it was rendering — so a
 * counterpart one page further along came back as nothing. Nothing about the transaction changed;
 * the page boundary did. The comment that used to sit beside the check said as much: with ten rows
 * to a page, a pair straddling the boundary is the ordinary case rather than an edge one.
 *
 * A transfer between your own accounts is usually one of the largest amounts in the list. Seen
 * without its counterpart it reads as money that left, which is the exact thing the
 * internal-transfer flag exists to prevent.
 *
 * THE SEEDED ROW HAS NO COUNTERPART IN THE PAGE, on purpose. `matched_transfer_id` names a
 * transaction the response does not contain, and `matched_transfer_account_id` — resolved by the
 * server, per transaction — is the only thing that can answer. A table that still looked at what
 * it was rendering would find nothing here.
 */
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import type { AccountRead, TransactionRead } from "@/lib/types";

/** Full rows, not casts: the table reads `name` off whichever account the counterpart names, and
 *  a partial object hides which fields it actually needs. Same shape as `transaction-table.test.tsx`. */
const ACCOUNTS: AccountRead[] = [
  {
    id: "acc_current",
    iban: "NL90ABNA0123456720",
    name: "Current",
    balance: 1000,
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
  },
  {
    id: "acc_savings",
    iban: "NL90ABNA0123456721",
    name: "Savings",
    balance: 5000,
    currency: "EUR",
    is_active: true,
    hidden_by_user: false,
    is_manual: true,
    is_own_account: true,
    manual_account_kind: "savings",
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
  },
];

/** One leg only. Its counterpart is `txn_in`, which is NOT in this page. */
const LEG: TransactionRead = {
  id: "txn_out",
  account_id: "acc_current",
  booking_date: "2026-07-01",
  value_date: "2026-07-01",
  amount: -750,
  currency: "EUR",
  counterparty_name: "Own savings",
  description: "To savings",
  is_internal_transfer: true,
  matched_transfer_id: "txn_in",
  matched_transfer_account_id: "acc_savings",
  category_id: null,
  splits: null,
  tags: null,
  notes: null,
  counterparty_iban: "NL90ABNA0123456721",
  raw_payload: { source: "test" },
  is_manual_override: false,
  categorization_source: null,
  default_category_id: null,
  categorization_confidence: null,
  created_at: "2026-07-01T10:00:00Z",
  updated_at: "2026-07-01T10:00:00Z",
  import_source: "psd2",
} as TransactionRead;

const page = { items: [LEG] as TransactionRead[] };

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
  usePathname: () => "/transactions",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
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
    useAccounts: () => ({ data: ACCOUNTS, isLoading: false }),
    useCategories: () => ({ data: [], isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useTransactions: () => ({
      data: { items: page.items, total: page.items.length, page: 1, page_size: 1, pages: 2 },
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
    }),
  };
});

import { TransactionTable } from "./transaction-table";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/txn.presets": NO_ANSWER }));

beforeEach(() => {
  page.items = [LEG];
});

describe("a transfer whose counterpart is on another page", () => {
  it("still names the account the money went to", async () => {
    render(<TransactionTable />);
    await waitFor(() => expect(screen.getByText("Own savings")).toBeInTheDocument());

    /* The destination account BY NAME, and since 12 September 2026 that name is the mark's
       accessible name rather than text on the row: the owner turned the account pills into icons
       and the name moved to the title and the label. The fact under test does not move with it —
       this row's counterpart is not on this page at all, so the only route to the answer is still
       the field the server resolved. Asserting the ROLE plus the name is what keeps that true; an
       assertion on visible text would now pass on an empty row. */
    expect(screen.getAllByRole("img", { name: "Savings" }).length).toBeGreaterThan(0);
  });

  it("says nothing when the server could not resolve one", async () => {
    // An older cached payload, or a leg whose partner was deleted: the field is absent. The row
    // must fall back to saying nothing rather than drawing an arrow at empty space.
    page.items = [{ ...LEG, matched_transfer_account_id: null }];
    render(<TransactionTable />);
    await waitFor(() => expect(screen.getByText("Own savings")).toBeInTheDocument());

    /* THE SAME QUERY AS THE TEST ABOVE, INVERTED — and it has to be, or this assertion is green
       for the wrong reason. Written as `queryByText("Savings")` it went on passing the moment the
       account stopped being text at all: it would have reported "the row says nothing" on a row
       that draws the mark perfectly well. An assertion that cannot fail is worse than none. */
    expect(screen.queryByRole("img", { name: "Savings" })).toBeNull();
  });
});
