/**
 * A choice moves its own row and nothing else (#1563; a review of 25 September 2026): a save that
 * fails puts back that row's old value and leaves a row saved meanwhile alone, and an answer that
 * arrives after a new sample was drawn does not bring the old fifty back.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { TesterRow, TesterSample } from "@/lib/types";

const choose = vi.fn();
vi.mock("@/lib/api", () => ({
  api: { tester: { choose: (...args: unknown[]) => choose(...args) } },
}));

import { useSetTesterChoice } from "./tester";

const SAMPLE = ["tester", "sample"];
const rowOf = (id: string, choice: string | null = null): TesterRow => ({
  id,
  date: "2026-09-08",
  merchant: id,
  description: "",
  amount: -1,
  currency: "EUR",
  direction: "out",
  choice,
});

function setup(sample: TesterSample) {
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  qc.setQueryData(SAMPLE, sample);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return { qc, wrapper };
}

describe("useSetTesterChoice", () => {
  it("puts back only the failed row's old value, and keeps a row saved meanwhile", async () => {
    const { qc, wrapper } = setup({ rows: [rowOf("a"), rowOf("b")], answered: 0 });
    let failA: (reason: Error) => void = () => {};
    choose.mockImplementation((id: string) =>
      id === "a"
        ? new Promise((_resolve, reject) => {
            failA = reject;
          })
        : Promise.resolve({ rows: [rowOf("a"), rowOf("b", "cat_dining")], answered: 1 }),
    );
    const { result } = renderHook(() => useSetTesterChoice(), { wrapper });

    act(() => result.current.mutate({ id: "a", choice: "cat_groceries" }));
    await act(async () => {
      await result.current.mutateAsync({ id: "b", choice: "cat_dining" });
    });
    await act(async () => failA(new Error("timeout")));

    await waitFor(() => {
      const rows = qc.getQueryData<TesterSample>(SAMPLE)!.rows;
      expect(rows.map((row) => row.choice)).toEqual([null, "cat_dining"]);
    });
    expect(qc.getQueryData<TesterSample>(SAMPLE)!.answered).toBe(1);
  });

  it("does not bring an old sample back when its answer arrives after a new one was drawn", async () => {
    const { qc, wrapper } = setup({ rows: [rowOf("old")], answered: 0 });
    let answer: (sample: TesterSample) => void = () => {};
    choose.mockImplementation(
      () =>
        new Promise<TesterSample>((resolve) => {
          answer = resolve;
        }),
    );
    const { result } = renderHook(() => useSetTesterChoice(), { wrapper });

    act(() => result.current.mutate({ id: "old", choice: "cat_groceries" }));
    act(() => qc.setQueryData(SAMPLE, { rows: [rowOf("new")], answered: 0 }));
    await act(async () => answer({ rows: [rowOf("old", "cat_groceries")], answered: 1 }));

    expect(qc.getQueryData<TesterSample>(SAMPLE)!.rows.map((row) => row.id)).toEqual(["new"]);
  });
});
