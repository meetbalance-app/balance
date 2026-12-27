/**
 * audit13 MOB: a desktop link opens a different list on the phone although the phone has the filter.
 *
 * The desktop writes every axis into the address (transaction-table.tsx:357-445 reads them back:
 * txn_min, txn_max, txn_subs, txn_fixed, txn_sort, txn_sort_d, ...). The phone reads four of them
 * (mobile-transactions.tsx: txn_q, txn_dir, txn_accs, txn_cats), although it offers the amount
 * range, the two quick filters and the sort itself (#477: "a link has to mean the same thing on both").
 */
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import type { TransactionRead } from "@/lib/types";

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

describe("audit13 MOB: a desktop address means the same list on the phone", () => {
  it("keeps the quick filter, the amount bound and the sort the link names", async () => {
    // "Subscriptions of 50 or more, largest first", as the desktop table writes it into its address.
    state.params = new URLSearchParams("txn_subs=1&txn_min=50&txn_sort=amount");
    render(<MobileTransactions />);
    await waitFor(() => expect(state.lastFilter).toBeDefined());
    expect(
      {
        only_subscriptions: state.lastFilter?.only_subscriptions,
        min_amount: state.lastFilter?.min_amount,
        sort_by: state.lastFilter?.sort_by,
      },
      `the desktop lists subscriptions of 50 or more by amount for this address; the phone asks ` +
        `${JSON.stringify(state.lastFilter)} - every row, by date, under a net line over all of them`,
    ).toEqual({ only_subscriptions: true, min_amount: 50, sort_by: "amount" });
  });

  it("keeps the upper bound, the fixed-costs filter and best match", async () => {
    state.params = new URLSearchParams("txn_fixed=1&txn_max=200&txn_sort=best_match");
    render(<MobileTransactions />);
    await waitFor(() => expect(state.lastFilter).toBeDefined());
    expect(state.lastFilter).toMatchObject({
      only_fixed_costs: true,
      max_amount: 200,
      sort_by: "best_match",
    });
    expect(state.lastFilter?.only_subscriptions).toBeUndefined();
  });

  it("control: a sort the phone does not offer, or none, is the date order", async () => {
    state.params = new URLSearchParams("txn_sort=description&txn_sort_d=asc");
    render(<MobileTransactions />);
    await waitFor(() => expect(state.lastFilter).toBeDefined());
    expect(state.lastFilter).toMatchObject({ sort_by: "booking_date", sort_dir: "desc" });
    expect(state.lastFilter?.min_amount).toBeUndefined();
    expect(state.lastFilter?.only_fixed_costs).toBeUndefined();
  });
});

/* The two keys the desktop gained after MOB-8: `txn_big` (#2905, TXN-4) and the direction
   `txn_sort_d` (#2900). A desktop "High value" link opened every row on the phone, and "amount,
   lowest first" opened highest first. */
describe("audit13 MOB: the phone reads High value and the sort's direction", () => {
  it("keeps High value as a size, in or out, and shows it on in the sheet", async () => {
    const user = userEvent.setup({ delay: null });
    state.params = new URLSearchParams("txn_big=1");
    render(<MobileTransactions />);
    await waitFor(() => expect(state.lastFilter).toBeDefined());
    expect(
      state.lastFilter?.min_size,
      `the desktop lists rows of 100 or more in or out for this address; the phone asks ` +
        `${JSON.stringify(state.lastFilter)}`,
    ).toBe(100);
    expect(state.lastFilter?.min_amount).toBeUndefined();

    await user.click(screen.getByRole("button", { name: /^Filters/ }));
    const chip = screen.getByRole("button", { name: "High value" });
    expect(chip.className).toContain("bg-text-primary");
    await user.click(chip);
    expect(state.lastFilter?.min_size).toBeUndefined();
  });

  it("keeps the amount sort's ascending direction, and the sheet names it", async () => {
    const user = userEvent.setup({ delay: null });
    state.params = new URLSearchParams("txn_sort=amount&txn_sort_d=asc");
    render(<MobileTransactions />);
    await waitFor(() => expect(state.lastFilter).toBeDefined());
    expect(state.lastFilter).toMatchObject({ sort_by: "amount", sort_dir: "asc" });

    await user.click(screen.getByRole("button", { name: /^Filters/ }));
    expect(screen.getByRole("button", { name: "Lowest first" }).className).toContain(
      "bg-text-primary",
    );
    await user.click(screen.getByRole("button", { name: "Highest first" }));
    expect(state.lastFilter).toMatchObject({ sort_by: "amount", sort_dir: "desc" });
  });

  it("keeps the date sort's oldest first", async () => {
    state.params = new URLSearchParams("txn_sort=booking_date&txn_sort_d=asc");
    render(<MobileTransactions />);
    await waitFor(() => expect(state.lastFilter).toBeDefined());
    expect(state.lastFilter).toMatchObject({ sort_by: "booking_date", sort_dir: "asc" });
  });

  it("control: best match, or a direction with no sort, stays newest first", async () => {
    state.params = new URLSearchParams("txn_sort=best_match&txn_sort_d=asc");
    const first = render(<MobileTransactions />);
    await waitFor(() => expect(state.lastFilter).toBeDefined());
    expect(state.lastFilter).toMatchObject({ sort_by: "best_match", sort_dir: "desc" });
    first.unmount();

    state.lastFilter = undefined as typeof state.lastFilter;
    state.params = new URLSearchParams("txn_sort_d=asc");
    render(<MobileTransactions />);
    await waitFor(() => expect(state.lastFilter).toBeDefined());
    expect(state.lastFilter).toMatchObject({ sort_by: "booking_date", sort_dir: "desc" });
    expect(state.lastFilter?.min_size).toBeUndefined();
  });

  it("Reset takes both off", async () => {
    const user = userEvent.setup({ delay: null });
    state.params = new URLSearchParams("txn_big=1&txn_sort=amount&txn_sort_d=asc");
    render(<MobileTransactions />);
    await user.click(screen.getByRole("button", { name: /^Filters/ }));
    await user.click(screen.getByRole("button", { name: "Reset" }));
    expect(state.lastFilter?.min_size).toBeUndefined();
    expect(state.lastFilter).toMatchObject({ sort_by: "booking_date", sort_dir: "desc" });
  });
});
