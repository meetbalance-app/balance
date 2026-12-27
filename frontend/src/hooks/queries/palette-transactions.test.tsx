/**
 * What the command palette asks the transaction list for (#1077, F20).
 *
 * Her answer of 20 September 2026: the palette finds transactions by counterparty and by amount.
 * Everything typed goes to the search the list itself uses, over all time and with transfers
 * included, and a figure is read there the way the list reads it (#1557): the amount within half
 * a cent and the start of one, so "45" offers the row of 45,67. Her answer of 26 September 2026
 * puts those amount hits first, in the palette alone, so the row stands in the five.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PaginatedTransactions, TransactionFilter, TransactionRead } from "@/lib/types";

const list = vi.hoisted(() => vi.fn());

vi.mock("@/lib/api", () => ({
  ApiError: class ApiError extends Error {},
  api: { transactions: { list } },
}));

import { usePaletteTransactions } from "./transactions";

function page(items: TransactionRead[]): PaginatedTransactions {
  return { items, total: items.length, page: 1, page_size: 20, pages: 1 };
}

function row(id: string, booking_date: string, amount: number): TransactionRead {
  return { id, booking_date, amount, currency: "EUR" } as TransactionRead;
}

function ask(query: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return renderHook(() => usePaletteTransactions(query), { wrapper });
}

const sent = () => list.mock.calls.map((call) => call[0] as TransactionFilter);

beforeEach(() => {
  list.mockReset();
  list.mockResolvedValue(page([]));
});

describe("what the palette asks the list for (#1077, F20)", () => {
  it("sends words to the list's own search, over all time and with transfers", async () => {
    const { result } = ask("albert");
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(sent()).toHaveLength(1);
    expect(sent()[0]).toMatchObject({ search: "albert", exclude_internal: false });
    expect(sent()[0]?.from_date).toBeUndefined();
    expect(sent()[0]?.min_amount).toBeUndefined();
  });

  it("sends a figure to the list's own search too, so 45 offers the row of 45,67", async () => {
    // What the list's search answers for "45" since #1557; it used to ask for 45,00 alone.
    list.mockImplementation(async (filter: TransactionFilter) =>
      page(filter.search === "45" ? [row("started", "2026-09-25", -45.67)] : []),
    );
    const { result } = ask("45");
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(sent()).toHaveLength(1);
    expect(sent()[0]).toMatchObject({ search: "45", exclude_internal: false });
    expect(sent()[0]?.min_amount).toBeUndefined();
    expect(result.current.data?.map((found) => found.id)).toEqual(["started"]);
  });

  it("asks for a figure's amount hits first, so 45,67 is in the five for 45", async () => {
    // Her answer of 26 September 2026 (#1557): in the palette alone, the rows of the amount come
    // before newer rows with "45" in their text. The server orders; the rows keep its order.
    const amountHit = row("amount", "2026-01-05", -45.67);
    const textHit = row("text", "2026-09-25", -9.99);
    list.mockImplementation(async (filter: TransactionFilter) =>
      page(filter.sort_by === "amount_first" ? [amountHit, textHit] : [textHit, amountHit]),
    );
    const { result } = ask("45");
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(sent()[0]).toMatchObject({ search: "45", sort_by: "amount_first" });
    expect(result.current.data?.map((found) => found.id)).toEqual(["amount", "text"]);
  });

  it("asks nothing for a single character", () => {
    ask("a");
    expect(list).not.toHaveBeenCalled();
  });
});
