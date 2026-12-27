/**
 * The transactions screen gives you your filters back for as long as the app is open (#773).
 *
 * THE DEFECT. All fourteen filter axes live in the URL and survive a reload and the browser's own
 * Back button — but the screen is reachable from eight-plus route changes in the chrome (the
 * header's links, the four bottom-nav tabs, three command-palette entries) and every one of them
 * navigates to a BARE `/transactions`. So the reader sets filters, opens Settings, comes back, and
 * the bar is empty although they changed nothing.
 *
 * THE RULING, 7 September: remember it for the SESSION and no longer. `sessionStorage` is that
 * ruling expressed in the API rather than in a timer — the browser drops it when the tab closes,
 * so "as long as the app is open" is enforced by the thing that knows.
 *
 * THE THIRD TEST IS THE ONE THAT MATTERS MOST. The command palette and every drilldown arrive WITH
 * `txn_*` params, and restoring over those would replace what the reader just asked for with what
 * they asked for earlier. A memory that overrides an explicit intent is worse than no memory.
 *
 * EACH TEST CLEARS `sessionStorage` ITSELF. It is global to the file, so a test that passed because
 * an earlier one seeded it would be true per file and false on its own — the shape this repo has
 * been caught by before.
 *
 * THE SECOND TEST IS THE ONE THE FIRST COULD NOT SEE. The first asserts the saved query reaches
 * `router.replace` — and it did, from the day #773 landed. What never happened was the filters
 * FOLLOWING: the restore wrote the URL after the fourteen initialisers had already read a bare one,
 * and only accounts and categories are synced from the URL after mount. So the search field stayed
 * empty, the writer stored that emptiness, and the round trip lost twelve of fourteen axes.
 * Measured on the running build on 20 September 2026 — the tester's "alle filters kwijt". The
 * second test asks the field itself, and the store after the writer ran; red before the memory
 * moved into the initialisers.
 *
 * THE LAST THREE ARE THE DASHBOARD'S. The same component is the dashboard's transactions card,
 * and the memory is the reader's, not the route's (the owner's route of 20 September 2026: a
 * search typed into the card, Settings, the brand mark back to the dashboard — the search must
 * still be there). With the URL-writing restore the card had WIPED the screen's memory — it stored
 * its own empty bar over it 400ms after landing; measured the same day. So the card is held to the
 * same two promises as the screen: it starts from what was remembered, and it writes back what it
 * has, never less.
 */
import type { ReactNode } from "react";

import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AccountRead, CategoryRead } from "@/lib/types";

const KEY = "balance:txn-filters";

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

const ACCOUNTS: AccountRead[] = [];
const CATEGORIES: CategoryRead[] = [];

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
});

describe("coming back to the transactions screen", () => {
  it("puts the filters back when the reader returns to a bare URL", async () => {
    window.sessionStorage.setItem(KEY, "txn_q=albert&txn_dir=debit");

    await mount();

    await waitFor(() =>
      expect(nav.replace).toHaveBeenCalledWith("/transactions?txn_q=albert&txn_dir=debit", {
        scroll: false,
      }),
    );
  });

  it("puts the filters THEMSELVES back — every axis, and the memory keeps them", async () => {
    window.sessionStorage.setItem(KEY, "txn_q=albert&txn_dir=debit&txn_min=10");

    await mount();

    // The field, not the address bar: what the reader typed is in the box again.
    expect((screen.getByPlaceholderText(/search/i) as HTMLInputElement).value).toBe("albert");
    // And after the writer's own tick the store still carries all three, not a reduced set.
    await waitFor(
      () =>
        expect(nav.replace).toHaveBeenCalledWith(
          "/transactions?txn_q=albert&txn_dir=debit&txn_min=10",
          { scroll: false },
        ),
      { timeout: 3000 },
    );
    expect(window.sessionStorage.getItem(KEY)).toBe("txn_q=albert&txn_dir=debit&txn_min=10");
  });

  it("does nothing at all when there is nothing remembered", async () => {
    await mount();
    /* WAIT FOR THE WRITER, not for a rendered word. The screen's own heading appears more than
       once, and "the component rendered" is not the event this test is about anyway: the writer's
       debounce firing is the last thing that touches the URL, so once it has, a restore either
       happened or never will. */
    await waitFor(() => expect(nav.replace).toHaveBeenCalled(), { timeout: 3000 });
    for (const call of nav.replace.mock.calls) {
      expect(String(call[0])).not.toContain("txn_q=albert");
    }
  });

  it("never overrides a filter the reader just asked for", async () => {
    // The command palette navigates in WITH a category; the memory holds something else entirely.
    window.sessionStorage.setItem(KEY, "txn_q=albert&txn_dir=debit");
    nav.searchParams = new URLSearchParams("txn_cats=cat_groceries");

    await mount();

    await waitFor(() => expect(nav.replace).toHaveBeenCalled(), { timeout: 3000 });
    for (const call of nav.replace.mock.calls) {
      expect(String(call[0])).not.toContain("txn_q=albert");
    }
  });

  it("remembers what it wrote, so the next visit has something to restore", async () => {
    /* `debit`, NOT a word of my own choosing. The screen validates this one —
       `v === "debit" || v === "credit"` — so an invented value is silently dropped and the test
       would then assert against a filter the screen never held. The first version used "out" and
       failed for exactly that reason, which is the fixture being wrong rather than the code. */
    nav.searchParams = new URLSearchParams("txn_dir=debit");

    await mount();

    // The writer is debounced; it stores the query string it assembled, empty or not.
    await waitFor(() => expect(window.sessionStorage.getItem(KEY)).not.toBeNull(), {
      timeout: 3000,
    });
    expect(window.sessionStorage.getItem(KEY)).toContain("txn_dir=debit");
  });
});

describe("the dashboard's transactions card", () => {
  it("finds the search in its own field after Settings and the brand mark — the owner's route", async () => {
    window.sessionStorage.setItem(KEY, "txn_q=coolblue");
    nav.pathname = "/";

    await mount();

    expect((screen.getByPlaceholderText(/search/i) as HTMLInputElement).value).toBe("coolblue");
  });

  it("writes back what it was handed, never its own empty bar", async () => {
    window.sessionStorage.setItem(KEY, "txn_q=albert&txn_dir=debit");
    nav.pathname = "/";

    await mount();

    /* WAIT OUT THE WRITER'S DEBOUNCE (400ms), not for a `replace` call: the old restore issued
       the very same call synchronously at mount, and a wait on it returned 400ms before the
       writer overwrote the store — two drafts of this test passed on the code they were written
       to catch. After the debounce the store holds either what was handed in or the card's empty
       bar, and only the first is right. */
    await new Promise((resolve) => setTimeout(resolve, 700));
    expect(nav.replace).toHaveBeenCalledWith("/?txn_q=albert&txn_dir=debit", { scroll: false });
    expect(window.sessionStorage.getItem(KEY)).toBe("txn_q=albert&txn_dir=debit");
  });

  it("still yields to a drilldown the dashboard arrived with", async () => {
    window.sessionStorage.setItem(KEY, "txn_q=albert");
    nav.pathname = "/";
    nav.searchParams = new URLSearchParams("txn_cat=cat_groceries");

    const { TransactionTable } = await import("./transaction-table");
    render(<TransactionTable drilldownCategoryId="cat_groceries" />);

    expect((screen.getByPlaceholderText(/search/i) as HTMLInputElement).value).toBe("");
    // A drilldown never writes the memory, so the reader's own filters survive it untouched.
    await new Promise((r) => setTimeout(r, 600));
    expect(window.sessionStorage.getItem(KEY)).toBe("txn_q=albert");
  });
});
