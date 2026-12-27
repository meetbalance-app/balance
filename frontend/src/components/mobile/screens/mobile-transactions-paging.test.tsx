/**
 * THE PHONE LIST PAGINATES, AND ITS HEADER IS THE SERVER'S FIGURE (#795).
 *
 * "Load more" used to add 50 to `page_size` and ask for page 1 again: every tap re-downloaded the
 * rows already on screen, and the server's 1,000-row ceiling was a wall — someone with 8,000
 * rows could reach 1,000 of them. Before that (#776's predecessor) the same button emptied the
 * screen on the 21st tap with a 422 and no error branch.
 *
 * Three properties are pinned here, against the REAL hooks and a mocked API, so the requests are
 * the ones the screen actually makes: reaching row 8,000 costs 160 requests of 50 and no request
 * larger than one page; the net line under the title is the server's aggregate and does not
 * move when more pages load; and a request that fails still says so and offers the way back.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { act, renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useTransactionPages } from "@/hooks/use-api";
import { beforeEach, describe, expect, it, vi } from "vitest";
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
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => state.params,
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    useAccounts: () => ({ data: [], isLoading: false }),
    useCategories: () => ({ data: [], isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      transactions: {
        ...(actual.api.transactions as Record<string, unknown>),
        list: (filter: Record<string, unknown>) => {
          state.requests.push({
            page: filter.page as number | undefined,
            page_size: filter.page_size as number | undefined,
          });
          if (state.isError) return Promise.reject(new Error("boom"));
          const page = (filter.page as number | undefined) ?? 1;
          const size = (filter.page_size as number | undefined) ?? 50;
          const pages = Math.max(1, Math.ceil(state.total / size));
          const start = (page - 1) * size;
          const items = Array.from(
            { length: Math.max(0, Math.min(size, state.total - start)) },
            (_, i) =>
              txn({
                id: `txn_${start + i}`,
                counterparty_name: `Shop ${start + i}`,
                amount: -42.5,
              }),
          );
          return Promise.resolve({ items, total: state.total, page, page_size: size, pages });
        },
        summary: () => {
          state.summaryCalls += 1;
          return Promise.resolve({
            count: state.total,
            counterparties: 1,
            total_abs_base: null,
            net_base: state.netEur,
            unconvertible_currencies: [],
          });
        },
      },
    },
  };
});
import { MobileTransactions } from "./mobile-transactions";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/tasks": NO_ANSWER }));

const state = {
  total: 0,
  netEur: null as number | null,
  isError: false,
  params: new URLSearchParams(""),
  requests: [] as { page: number | undefined; page_size: number | undefined }[],
  summaryCalls: 0,
};

beforeEach(() => {
  state.total = 0;
  state.netEur = null;
  state.isError = false;
  state.params = new URLSearchParams("");
  state.requests = [];
  state.summaryCalls = 0;
});

// The button by its text, not by role: a role lookup works out the role and visibility of every
// element on screen, and with 150-200 rows one lookup took 0.5-1.5 s against 5-17 ms for this one
// (measured in jsdom). Repeated for every tap, they ran three taps past the 20 s budget on a loaded
// runner.
const loadMore = () => screen.queryByText(/load more/i, { selector: "button" });

async function tapLoadMoreUntilGone(limit: number): Promise<number> {
  let taps = 0;
  for (; taps < limit; taps++) {
    // Wait for the previous page to land: the button is disabled while a page is in flight.
    await waitFor(() => {
      const button = loadMore();
      expect(button === null || !button.hasAttribute("disabled")).toBe(true);
    });
    const button = loadMore();
    if (!button) break;
    fireEvent.click(button);
  }
  return taps;
}

describe("the phone list and its pages", () => {
  it("reaches row 8,000 in 160 requests of 50, and never asks for more than one page", async () => {
    // The issue's acceptance sentence, measured on the hook the screen taps through — the same
    // mocked API, no DOM: rendering 8,000 rows in jsdom is a minute of layout, not a finding.
    state.total = 8000;
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useTransactionPages({ exclude_internal: false }), {
      wrapper,
    });
    await waitFor(() => expect(result.current.data?.pages).toHaveLength(1));
    while (result.current.hasNextPage) {
      await act(async () => {
        await result.current.fetchNextPage();
      });
    }
    expect(result.current.data?.pages).toHaveLength(160);
    expect(result.current.data?.pages.flatMap((page) => page.items)).toHaveLength(8000);
    expect(state.requests).toHaveLength(160);
    expect(state.requests.map((r) => r.page)).toEqual(Array.from({ length: 160 }, (_, i) => i + 1));
    expect(new Set(state.requests.map((r) => r.page_size))).toEqual(new Set([50]));
  });

  it("keeps the pages it loaded: three taps show 200 rows and the pill keeps the server's total", async () => {
    state.total = 1000;
    render(<MobileTransactions />);
    await waitFor(() => expect(screen.getByText(/^50 shown$/)).toBeInTheDocument());
    await tapLoadMoreUntilGone(3);
    await waitFor(() => expect(screen.getByText(/^200 shown$/)).toBeInTheDocument());
    expect(screen.getByText(/^1[.,]000$/)).toBeInTheDocument();
    expect(state.requests.map((r) => r.page)).toEqual([1, 2, 3, 4]);
  });
});

describe("the net line under the title", () => {
  it("is the server's aggregate and does not move when more pages load", async () => {
    state.total = 1000;
    state.netEur = -1234.56;
    render(<MobileTransactions />);
    // The loaded rows sum to -2,125.00 after one page and -8,500.00 after four; the header says
    // neither, before or after, because it is not a sum over rows. Printed by the app's own
    // formatter, so whatever it decides about rounding and the symbol still holds.
    const shown = (v: number) => new RegExp(formatEur(v, "row").replace(/[.\s]/g, "."));
    await waitFor(() => expect(screen.getByText(shown(1234.56))).toBeInTheDocument());
    expect(screen.queryByText(shown(2125))).not.toBeInTheDocument();
    await tapLoadMoreUntilGone(3);
    await waitFor(() => expect(screen.getByText(/^200 shown$/)).toBeInTheDocument());
    expect(screen.getByText(shown(1234.56))).toBeInTheDocument();
    expect(screen.queryByText(shown(8500))).not.toBeInTheDocument();
    expect(state.summaryCalls).toBe(1);
  });

  it("prints the dash when a currency in the selection has no rate", async () => {
    state.total = 3;
    state.netEur = null;
    render(<MobileTransactions />);
    await waitFor(() => expect(screen.getByText(/^3 shown$/)).toBeInTheDocument());
    const net = screen.getByText(/^net$/i).closest("span");
    expect(net?.textContent).toMatch(/—/);
    expect(net?.textContent).not.toMatch(/127[.,]5/);
  });
});

describe("the phone list when the request fails", () => {
  it("says so, and offers the way back", async () => {
    state.isError = true;
    render(<MobileTransactions />);
    // Not the empty state: an empty screen that will not say why is what the tester read as
    // "tapping does nothing". Waited for by its text, then held to its role once: the first role
    // lookup in a process is cold (400-900 ms alone, measured, up to 3 s on a loaded runner), and
    // inside the wait it ran past the wait's one second.
    await waitFor(() =>
      expect(screen.getByText(/try again/i, { selector: "button" })).toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: /try again/i })).toBeInTheDocument();
    expect(screen.queryByText(/no transactions/i)).not.toBeInTheDocument();
  });
});
