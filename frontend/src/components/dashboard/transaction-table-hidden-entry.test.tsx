/**
 * THE WAY INTO HIDDEN STAYS WHILE ANYTHING IS HIDDEN (#2054).
 *
 * The help promises that a hidden duplicate, a row hidden by hand and a row of an undone import
 * can always be put back under Possible duplicate transactions → Hidden. The only button into that
 * dialog on the Transactions card stood there only while a suspect pair was open, so with no pair
 * a hidden row could not be reached at all. The button now stays while any row is hidden, carries
 * no number when no pair is open, and then opens on Hidden.
 *
 * The real table and the real dialog; only the server is stood in for. The count is the real hook
 * over that server: one row of the hidden list, read for its total.
 *
 * EVERY WAIT ALLOWS FIVE SECONDS AND THE FIRST RENDER IS PAID BEFORE THE FIRST TEST, as in the
 * table's own harness (`src/test/transaction-table-harness.tsx`), whose mocks this file cannot
 * share. On a loaded runner the first test carried the table's first render inside the one-second
 * default of `findByRole` and did not find the button (merge-queue run 39388435561, 20 Oct 2026).
 * A wait that is met returns at once, so this costs nothing on a quiet box.
 */
import type { ReactNode } from "react";

import { configure } from "@testing-library/react";
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  DuplicateSuspects,
  ImportRunRead,
  PaginatedTransactions,
  TransactionRead,
} from "@/lib/types";

const server = vi.hoisted(() => ({
  suspects: undefined as unknown,
  hidden: undefined as unknown,
}));

const list = vi.fn((): Promise<PaginatedTransactions> =>
  server.hidden === "pending"
    ? new Promise(() => {})
    : Promise.resolve(server.hidden as PaginatedTransactions),
);
const unmergeDuplicates = vi.fn(() => Promise.resolve({ restored: 1 }));
const importRuns = vi.fn((): Promise<ImportRunRead[]> => Promise.resolve([]));

vi.mock("@/lib/api", async (importOriginal) => ({
  // The real module for everything but the calls, as the dialog's own test has it.
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    transactions: {
      list: (...a: unknown[]) => list(...(a as [])),
      unmergeDuplicates: (...a: unknown[]) => unmergeDuplicates(...(a as [])),
      importRuns: (...a: unknown[]) => importRuns(...(a as [])),
    },
  },
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/transactions",
}));

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        return ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }) =>
          React.createElement(tag, props, children);
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("@/hooks/queries/dashboard", () => ({
  usePinRecurring: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
  useDeleteRecurringOverride: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useTransactions: () => ({
      data: { items: [], total: 0, page: 1, page_size: 10, pages: 1 },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    }),
    useAccounts: () => ({ data: [{ id: "acc_1", name: "Betaalrekening" }], isLoading: false }),
    useCategories: () => ({ data: [], isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useCategoryUsage: () => ({ data: undefined }),
    useDuplicateSuspects: () => ({ data: server.suspects, isLoading: false }),
    // The real count, over the server above.
    useHiddenCount: actual.useHiddenCount,
  };
});

import { TransactionTable } from "./transaction-table";

function txn(id: string, booking_date: string, extra: Partial<TransactionRead> = {}) {
  return {
    id,
    account_id: "acc_1",
    booking_date,
    value_date: booking_date,
    amount: -42.5,
    currency: "EUR",
    counterparty_name: "Coffee Shop",
    counterparty_iban: null,
    description: "Koffie",
    category_id: null,
    is_manual_override: false,
    is_internal_transfer: false,
    tags: null,
    import_source: "psd2",
    created_at: "2026-06-01T00:00:00Z",
    updated_at: "2026-06-01T00:00:00Z",
    ...extra,
  } as TransactionRead;
}

const NO_PAIR: DuplicateSuspects = {
  groups: [],
  total_groups: 0,
  returned_groups: 0,
  truncated: false,
};

const TWO_PAIRS: DuplicateSuspects = {
  groups: [[txn("t_old", "2026-06-01"), txn("t_new", "2026-06-02")]],
  total_groups: 2,
  returned_groups: 1,
  truncated: false,
};

/** One row the reader hid by hand: it stands behind itself. */
function hiddenList(count: number): PaginatedTransactions {
  const items = count > 0 ? [txn("t_hidden", "2026-06-05", { duplicate_of_id: "t_hidden" })] : [];
  return { items, total: count, page: 1, pages: count > 0 ? 1 : 0, page_size: 200 };
}

const BUTTON = "Possible duplicate transactions";

configure({ asyncUtilTimeout: 5000 });

/** How long the warm-up may take: the table's first render measured about 9 s under a full run's load. */
const WARM_UP_MS = 60_000;

// The table's first render, drawn once with nothing hidden and thrown away.
beforeAll(async () => {
  server.suspects = NO_PAIR;
  server.hidden = hiddenList(0);
  const { unmount } = render(<TransactionTable />);
  await waitFor(() => expect(list).toHaveBeenCalled());
  unmount();
}, WARM_UP_MS);

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
});

describe("the way into Hidden (#2054)", () => {
  it("stays without a pair while a row is hidden, carries no number, and opens on Hidden where the row goes back", async () => {
    server.suspects = NO_PAIR;
    server.hidden = hiddenList(1);
    const user = userEvent.setup();
    render(<TransactionTable />);

    const button = await screen.findByRole("button", { name: BUTTON });
    expect(button).toHaveTextContent(/^$/);
    expect(list).toHaveBeenCalledWith({ merged_only: true, exclude_internal: false, page_size: 1 });

    await user.click(button);
    // Hidden is open without its tab being pressed: the row is listed with its Put back.
    const putBack = await screen.findByRole("button", { name: "Put back" });
    await user.click(putBack);
    await waitFor(() => expect(unmergeDuplicates).toHaveBeenCalledWith(["t_hidden"]));
  });

  it("counts the open pairs, and opens on them, while rows are hidden as well", async () => {
    server.suspects = TWO_PAIRS;
    server.hidden = hiddenList(1);
    const user = userEvent.setup();
    render(<TransactionTable />);

    const button = await screen.findByRole("button", { name: BUTTON });
    expect(button).toHaveTextContent("2");

    await user.click(button);
    expect(await screen.findByRole("button", { name: "Merge" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Put back" })).toBeNull();
  });

  it("is not there without a pair and without a hidden row", async () => {
    server.suspects = NO_PAIR;
    server.hidden = hiddenList(0);
    render(<TransactionTable />);

    await waitFor(() =>
      expect(list).toHaveBeenCalledWith({
        merged_only: true,
        exclude_internal: false,
        page_size: 1,
      }),
    );
    // The count has come back as nothing hidden, and still no button.
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.queryByRole("button", { name: BUTTON })).toBeNull();
  });

  it("is not there, and nothing breaks, while the count has not come back", async () => {
    server.suspects = NO_PAIR;
    server.hidden = "pending";
    render(<TransactionTable />);

    await waitFor(() =>
      expect(list).toHaveBeenCalledWith({
        merged_only: true,
        exclude_internal: false,
        page_size: 1,
      }),
    );
    expect(screen.queryByRole("button", { name: BUTTON })).toBeNull();
    expect(screen.getByRole("button", { name: "Import" })).toBeInTheDocument();
  });
});
