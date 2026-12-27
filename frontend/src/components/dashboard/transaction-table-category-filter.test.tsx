/**
 * The transaction list's category filter is the one category picker with ticks — her answer A2 of
 * 24 September 2026: "Meerdere categorieën: één vorm, de kiezer met vinkjes", on the desktop for
 * the transaction list. The trigger reads the first choice plus the count, and a parent's tick is
 * its whole family, which the list then asks the server for id by id (the server matches exactly).
 *
 * The mocks are the session-filters file's, because the screen is the same one.
 */
import type { ReactNode } from "react";

import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AccountRead, CategoryRead } from "@/lib/types";

const nav = vi.hoisted(() => ({
  searchParams: new URLSearchParams(),
  replace: vi.fn(),
  pathname: "/transactions",
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => nav.searchParams,
  useRouter: () => ({ replace: nav.replace, push: vi.fn() }),
  usePathname: () => nav.pathname,
}));

vi.mock("@/lib/api", () => ({
  api: { transactions: { exportCsv: vi.fn() } },
}));

vi.mock("@tanstack/react-query", async () => {
  const actual =
    await vi.importActual<typeof import("@tanstack/react-query")>("@tanstack/react-query");
  return { ...actual, useQueryClient: () => ({ invalidateQueries: vi.fn() }) };
});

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

vi.mock("@/hooks/queries/categories", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useCategoryUsage: () => ({ data: undefined }),
}));

const cat = (id: string, name: string, parent_id: string | null = null): CategoryRead =>
  ({ id, name, parent_id, icon: "tag", monthly_budget: 0, is_archived: false }) as CategoryRead;

const ACCOUNTS: AccountRead[] = [];
const CATEGORIES: CategoryRead[] = [
  cat("c_food", "Food"),
  cat("c_super", "Supermarket", "c_food"),
  cat("c_bakery", "Bakery", "c_food"),
  cat("c_rent", "Rent"),
];

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useTransactions: () => ({
      data: { items: [], total: 0, page: 1, page_size: 10 },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    }),
    useAccounts: () => ({ data: ACCOUNTS, isLoading: false }),
    useCategories: () => ({ data: CATEGORIES, isLoading: false }),
    useArchivedCategories: () => ({ data: undefined, isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useDuplicateSuspects: () => ({ data: [], isLoading: false }),
    useCategoryUsage: () => ({ data: undefined }),
  };
});

async function mount() {
  const { TransactionTable } = await import("./transaction-table");
  render(<TransactionTable />);
}

beforeEach(() => {
  nav.searchParams = new URLSearchParams();
  nav.replace.mockReset();
  nav.pathname = "/transactions";
  window.sessionStorage.clear();
  window.localStorage.clear();
});

describe("the category filter is the picker with ticks", () => {
  it("reads the first choice plus the count on its trigger", async () => {
    nav.searchParams = new URLSearchParams("txn_cats=c_food,c_super");

    await mount();

    expect(await screen.findByRole("button", { name: "Food +1" })).toBeInTheDocument();
  });

  it("ticks a whole family from its parent, and the list asks for every id in it", async () => {
    nav.searchParams = new URLSearchParams("txn_cats=c_food,c_super");
    const user = userEvent.setup();

    await mount();
    await user.click(await screen.findByRole("button", { name: "Food +1" }));
    const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
    const parent = within(dialog).getByRole("checkbox", { name: /^Food/ });

    expect(parent).toHaveAttribute("aria-checked", "mixed");
    // A row re-renders on hover, so the click is fired on the row itself, as the picker tests do.
    fireEvent.click(parent);

    await waitFor(
      () =>
        expect(
          nav.replace.mock.calls.some(([url]) =>
            decodeURIComponent(String(url)).includes("txn_cats=c_food,c_super,c_bakery"),
          ),
        ).toBe(true),
      { timeout: 3000 },
    );
  });

  it("merges a whole family into one label, and its cross takes the family off", async () => {
    // Her answer C7 of 25 September 2026: the button and the labels count per family. Food with
    // both its children is ONE choice beside Rent, so "Food +1" and two labels, not four.
    nav.searchParams = new URLSearchParams("txn_cats=c_food,c_super,c_bakery,c_rent");

    await mount();

    expect(await screen.findByRole("button", { name: "Food +1" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Category: / })).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: /^Category: Food/ }));

    await waitFor(
      () =>
        expect(
          nav.replace.mock.calls.some(([url]) => {
            const next = decodeURIComponent(String(url));
            return next.includes("txn_cats=c_rent") && !next.includes("c_food");
          }),
        ).toBe(true),
      { timeout: 3000 },
    );
  });
});
