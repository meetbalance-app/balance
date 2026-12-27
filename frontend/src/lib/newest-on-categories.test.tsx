/**
 * An envelope's detail lists its branch's newest rows however many categories the branch holds
 * (#2904). The list answers 422 to more than a hundred category ids, and a branch that large read
 * "Transactions (0)" under a real Spent. Past the cap the hook asks a hundred at a time and keeps
 * the newest page of the answers, in the list's own order, a split row in two groups once.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "@/lib/api";
import type { PaginatedTransactions, TransactionFilter, TransactionRead } from "@/lib/types";
import { MAX_FILTER_IDS, useNewestOnCategories } from "./newest-on-categories";

const row = (id: string, booking_date: string) => ({ id, booking_date }) as TransactionRead;
const page = (items: TransactionRead[]): PaginatedTransactions => ({
  items,
  total: items.length,
  page: 1,
  page_size: 3,
  pages: 1,
});

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const ids = (count: number) =>
  Array.from({ length: count }, (_, n) => `cat_${String(n).padStart(4, "0")}`);
const base = {
  from_date: "2026-09-01",
  to_date: "2026-09-30",
  budget_scope: true,
  page_size: 3,
  sort_by: "booking_date",
  sort_dir: "desc",
} as const;

afterEach(() => {
  vi.restoreAllMocks();
});

describe("useNewestOnCategories", () => {
  it("asks once, as it was, for a hundred ids or fewer", async () => {
    const list = vi
      .spyOn(api.transactions, "list")
      .mockResolvedValue(page([row("a", "2026-09-03")]));
    const filter = { ...base, category_ids: ids(MAX_FILTER_IDS) };
    const { result } = renderHook(() => useNewestOnCategories(filter), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(list).toHaveBeenCalledTimes(1);
    expect(list).toHaveBeenCalledWith(filter);
    expect(result.current.data?.items.map((r) => r.id)).toEqual(["a"]);
  });

  it("asks a hundred ids at a time past the cap and keeps the newest page of the answers", async () => {
    const answers: Record<string, TransactionRead[]> = {
      cat_0000: [row("t_b", "2026-09-20"), row("t_split", "2026-09-12"), row("t_c", "2026-09-02")],
      cat_0100: [row("t_split", "2026-09-12"), row("t_z", "2026-09-12"), row("t_a", "2026-09-01")],
      cat_0200: [row("t_new", "2026-09-28")],
    };
    const list = vi
      .spyOn(api.transactions, "list")
      .mockImplementation(async (filter: TransactionFilter = {}) =>
        page(answers[filter.category_ids?.[0] ?? ""] ?? []),
      );
    const all = ids(2 * MAX_FILTER_IDS + 5);
    const { result } = renderHook(() => useNewestOnCategories({ ...base, category_ids: all }), {
      wrapper,
    });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const asked = list.mock.calls.map(([filter]) => filter?.category_ids ?? []);
    expect(asked.map((group) => group.length)).toEqual([100, 100, 5]);
    expect(asked.flat()).toEqual(all);
    // Newest first, then the higher id on one day, as the list orders; the split row once; three kept.
    expect(result.current.data?.items.map((r) => r.id)).toEqual(["t_new", "t_b", "t_z"]);
    expect(result.current.data?.total).toBe(3);
  });

  it("fails as a whole when one group fails, rather than listing part of the branch", async () => {
    vi.spyOn(api.transactions, "list")
      .mockResolvedValueOnce(page([row("t_b", "2026-09-20")]))
      .mockRejectedValueOnce(new Error("422"));
    const { result } = renderHook(
      () => useNewestOnCategories({ ...base, category_ids: ids(MAX_FILTER_IDS + 1) }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.isError).toBe(true));
  });

  it("keeps a split row filed in two groups once, and orders ids as the database does", async () => {
    const answers: Record<string, TransactionRead[]> = {
      cat_0000: [row("t_split", "2026-09-12"), row("t_\u{1F600}", "2026-09-10")],
      cat_0100: [row("t_split", "2026-09-12"), row("t_\uFF21", "2026-09-10")],
    };
    vi.spyOn(api.transactions, "list").mockImplementation(async (filter: TransactionFilter = {}) =>
      page(answers[filter.category_ids?.[0] ?? ""] ?? []),
    );
    const { result } = renderHook(
      () => useNewestOnCategories({ ...base, page_size: 4, category_ids: ids(MAX_FILTER_IDS + 1) }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    // U+1F600 is past U+FF21 in UTF-8 bytes, so it is the higher id and comes first, newest first.
    expect(result.current.data?.items.map((r) => r.id)).toEqual([
      "t_split",
      "t_\u{1F600}",
      "t_\uFF21",
    ]);
  });
});
