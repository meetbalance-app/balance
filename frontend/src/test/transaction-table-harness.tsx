/**
 * THE TRANSACTION TABLE'S TEST HARNESS, shared by its five test files (#1842).
 *
 * `transaction-table.test.tsx` held 31 tests in one file: 9.7 s alone and 80 to 90 s in a full
 * run, where it fell over on a different wait each time. Measured beside a CPU hog (16 busy
 * processes on the two cores the run was held to), the one file took 83 to 96 s and its first test
 * ran out of its 20 s. It is five files now — the rows, what the search box reads, what the list
 * is asked for, the filters, and the URL — so a full run spreads them over its workers; under the
 * same hog each took 6 to 18 s. They share this: the mocked hooks and API, the sample ledger and
 * the helpers every test used.
 *
 * IMPORTED FIRST, before the table itself: the `vi.mock` calls below are hoisted to the top of
 * THIS module, so they stand before any module the table imports is loaded.
 *
 * EVERY WAIT IN THESE FILES ALLOWS FIVE SECONDS. The search and the URL settle behind a debounce
 * of 250 and 400 ms, and under that load one re-render of the whole table took up to 2.5 s; the
 * one-second default of `waitFor` and `findBy` is what fell over. A wait that is met returns at
 * once, so this costs nothing on a quiet box.
 *
 * THE FIRST RENDER IS PAID BEFORE THE FIRST TEST (`warmUpTable`). The first test of a file
 * carried the table's first render and its first filter panel — about 9 s under that load —
 * inside its own 20 s. Each file pays it once in `beforeAll`, under a limit of its own.
 */
import type { ReactNode } from "react";

import { configure, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { AccountRead, CategoryRead, TransactionFilter, TransactionRead } from "@/lib/types";
import { TransactionTable } from "@/components/dashboard/transaction-table";
import { renderWithI18n } from "@/test/render";

configure({ asyncUtilTimeout: 5000 });

export const exportCsvMock = vi.fn();

/* The URL is the screen's memory, so the tests need to be able to set it and to watch it being
   written. Not `vi.hoisted`, which cannot be exported: the factory below reads it only when the
   table imports `next/navigation`, after this module has run. */
export const nav = {
  searchParams: new URLSearchParams(),
  replace: vi.fn(),
};

vi.mock("next/navigation", () => ({
  useSearchParams: () => nav.searchParams,
  useRouter: () => ({ replace: nav.replace, push: vi.fn() }),
  usePathname: () => "/",
}));

vi.mock("@/lib/api", async (importOriginal) => ({
  // The refusals the table reads off an error are the real ones (#2120).
  ...(({ ApiError, isLoanInCredit }) => ({ ApiError, isLoanInCredit }))(
    await importOriginal<typeof import("@/lib/api")>(),
  ),
  api: {
    // The category filter is the one picker now, and it reads how often each category is used.
    categories: { usage: vi.fn(async () => ({})) },
    transactions: {
      exportCsv: (filter: unknown) => exportCsvMock(filter),
    },
  },
}));

vi.mock("@tanstack/react-query", async () => {
  const actual =
    await vi.importActual<typeof import("@tanstack/react-query")>("@tanstack/react-query");
  return { ...actual, useQueryClient: () => ({ invalidateQueries: vi.fn() }) };
});

vi.mock("framer-motion", async () => {
  const React = await import("react");

  // One component per tag, kept: a new one on every access remounts the filter panel on every
  // keystroke, and typing into its amount boxes would land nowhere once the box lost its focus.
  const made = new Map<string, unknown>();
  const motion = new Proxy(
    {},
    {
      get: (_target, key) => {
        const tag = typeof key === "string" ? key : "div";
        if (!made.has(tag)) {
          made.set(
            tag,
            ({ children, ...props }: { children?: ReactNode; [key: string]: unknown }) =>
              React.createElement(tag, props, children),
          );
        }
        return made.get(tag);
      },
    },
  );

  return {
    AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>,
    motion,
  };
});

vi.mock("@/hooks/queries/dashboard", () => ({
  usePinRecurring: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
  useDeleteRecurringOverride: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
}));

vi.mock("@/hooks/use-api", () => ({
  useHideTransaction: () => ({ hide: { mutate: vi.fn() }, restore: { mutate: vi.fn() } }),
  useUndoImportRun: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useTransactions: vi.fn(),
  useTransactionSummary: vi.fn(() => ({ data: undefined })),
  useCategories: vi.fn(),
  useArchivedCategories: vi.fn(() => ({ data: undefined, isLoading: false })),
  usePatchTransaction: vi.fn(),
  useDeleteManualTransaction: () => ({ mutate: vi.fn(), isPending: false }),
  useAccounts: vi.fn(),
  useBankImportPreflight: vi.fn(() => ({ mutateAsync: vi.fn(), isPending: false })),
  useStartImport: vi.fn(() => ({ mutateAsync: vi.fn(), isPending: false })),
  useTask: vi.fn(() => undefined),
  useCreateAccountForce: vi.fn(() => ({ mutateAsync: vi.fn(), isPending: false })),
  useTransactionSuggestions: vi.fn(),
  useMerchantSearch: vi.fn(),
  useTransactionAttachments: vi.fn(),
  useUploadAttachment: vi.fn(),
  useDeleteAttachment: vi.fn(),
  useUnlinkAttachment: vi.fn(),
  useTransactionSubscriptionProfile: vi.fn(),
  useUpsertTransactionSubscriptionProfile: vi.fn(),
  useDeleteTransactionSubscriptionProfile: vi.fn(),
  useCategorizationExplain: vi.fn(() => ({
    data: null,
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  })),
  useCategorySuggest: vi.fn(),
  // The row's category cell opens the shared picker, which orders its list by how often each
  // category is used. Only fetched while the panel is open; these tests never open one.
  useCategoryUsage: vi.fn(() => ({ data: undefined })),
  useCreateRule: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
  useCategoryName: vi.fn(() => (_id: string, fallback: string) => fallback),
  useDuplicateSuspects: vi.fn(() => ({ data: [], isLoading: false })),
  useHiddenCount: vi.fn(() => ({ data: undefined })),
  useTransactionsDateRange: vi.fn(),
  useTransactionTags: vi.fn(() => ({ data: undefined })),
  useBalanceCorrections: vi.fn(() => ({
    data: undefined,
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  })),
}));

const SAMPLE_ACCOUNTS: AccountRead[] = [
  {
    id: "acc_main",
    iban: "NL91ABNA0417164300",
    name: "Checking account",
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
    iban: "NL44RABO0123456789",
    name: "Savings account",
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

export const SAMPLE_CATEGORIES: CategoryRead[] = [
  {
    id: "cat_groceries",
    name: "Boodschappen",
    color: "#f59e0b",
    icon: "shopping-cart",
    base_currency: "EUR",
    monthly_budget: 400,
    is_system: false,
  },
  {
    id: "cat_internal",
    name: "Interne Overboeking",
    color: "#71717a",
    icon: "arrow-left-right",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: true,
  },
];

export const SAMPLE_TRANSACTION: TransactionRead = {
  id: "txn_1",
  account_id: "acc_main",
  booking_date: "2026-05-10",
  value_date: "2026-05-10",
  amount: -42.5,
  currency: "EUR",
  counterparty_name: "Coffee Shop",
  counterparty_iban: "NL12TEST0000000012",
  description: "Koffie",
  raw_payload: { source: "test" },
  category_id: "cat_groceries",
  is_manual_override: false,
  is_internal_transfer: false,
  matched_transfer_id: null,
  notes: null,
  tags: null,
  splits: null,
  categorization_source: null,
  default_category_id: null,
  categorization_confidence: null,
  created_at: "2026-05-10T10:00:00Z",
  updated_at: "2026-05-10T10:00:00Z",
  import_source: "psd2",
};

export let lastFilter: TransactionFilter | undefined;
/** Every search the list was asked for, in order — one per render, typed or settled. */
export const searchesSent: (string | undefined)[] = [];
const refetchTransactionsMock = vi.fn();

export function configureHookMocks(
  suggestions: string[] = ["Coffee Shop", "Coop"],
  transactions: TransactionRead[] = [SAMPLE_TRANSACTION],
): void {
  vi.mocked(useApi.useTransactions).mockImplementation((filter: TransactionFilter) => {
    lastFilter = filter;
    searchesSent.push(filter.search);
    return {
      data: {
        items: transactions,
        total: 1,
        page: 1,
        page_size: 50,
        pages: 1,
      },
      isLoading: false,
      isError: false,
      error: null,
      refetch: refetchTransactionsMock,
    } as never;
  });

  vi.mocked(useApi.useCategories).mockReturnValue({
    data: SAMPLE_CATEGORIES,
  } as never);

  vi.mocked(useApi.usePatchTransaction).mockReturnValue({
    mutate: vi.fn(),
  } as never);

  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: SAMPLE_ACCOUNTS,
  } as never);

  vi.mocked(useApi.useBankImportPreflight).mockReturnValue({
    mutateAsync: vi.fn(),
    isPending: false,
  } as never);

  vi.mocked(useApi.useStartImport).mockReturnValue({
    mutateAsync: vi.fn(),
    isPending: false,
  } as never);

  vi.mocked(useApi.useCreateAccountForce).mockReturnValue({
    mutateAsync: vi.fn(),
    isPending: false,
  } as never);

  vi.mocked(useApi.useTransactionSuggestions).mockImplementation(
    (query: string) =>
      ({
        data: {
          suggestions: query.trim().length >= 2 ? suggestions : [],
        },
      }) as never,
  );

  vi.mocked(useApi.useMerchantSearch).mockReturnValue({
    data: [],
    isFetching: false,
  } as never);

  vi.mocked(useApi.useTransactionAttachments).mockReturnValue({
    data: [],
  } as never);

  vi.mocked(useApi.useUploadAttachment).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as never);

  vi.mocked(useApi.useDeleteAttachment).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as never);

  vi.mocked(useApi.useUnlinkAttachment).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as never);

  vi.mocked(useApi.useTransactionSubscriptionProfile).mockReturnValue({
    data: null,
    isLoading: false,
    isError: false,
  } as never);

  vi.mocked(useApi.useUpsertTransactionSubscriptionProfile).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as never);

  vi.mocked(useApi.useDeleteTransactionSubscriptionProfile).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as never);

  vi.mocked(useApi.useCategorySuggest).mockReturnValue({
    data: { category_id: null },
    isLoading: false,
  } as never);

  // A ledger that exists — the sample row's own day — so an empty list is an empty period.
  vi.mocked(useApi.useTransactionsDateRange).mockReturnValue({
    data: { earliest: "2026-05-10", latest: "2026-05-10" },
  } as never);
}

export async function openFilters(user: ReturnType<typeof userEvent.setup>) {
  await user.click(
    screen.getByRole("button", {
      name: "Search by name, amount, date or IBAN…",
    }),
  );
}

/** A clean table for each test: nothing remembered, nothing recorded, the sample ledger mocked. */
export function resetTable(): void {
  lastFilter = undefined;
  searchesSent.length = 0;
  exportCsvMock.mockReset();
  refetchTransactionsMock.mockReset();
  nav.searchParams = new URLSearchParams();
  nav.replace.mockReset();
  window.localStorage.clear();
  /* The table remembers its filters for the session — on every mount, the dashboard card's
     included (20 September 2026). Left standing, one test's typed counterparty seeds the next
     test's bar, its advanced panel opens by itself, and `openFilters` then closes it. */
  window.sessionStorage.clear();
  configureHookMocks();
}

/** How long `warmUpTable` may take: the first render measured about 9 s under a full run's load. */
export const WARM_UP_MS = 60_000;

/** The table's first render and its first filter panel, drawn once and thrown away. */
export async function warmUpTable(): Promise<void> {
  resetTable();
  const { unmount } = renderWithI18n(<TransactionTable />);
  await openFilters(userEvent.setup({ delay: null }));
  unmount();
}
