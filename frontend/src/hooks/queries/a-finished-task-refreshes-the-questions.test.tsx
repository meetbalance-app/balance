/**
 * A FINISHED TASK REFRESHES THE QUESTIONS (#1891). The question screen and the question pill read
 * one share (`questions._counts`) through two caches, `["questions","overview"]` and
 * `["questions","strip"]`. Start over first hands every row back as Uncategorised and then files the
 * ledger again; a read in between said "Balance files 0.0% itself", and after the task only the
 * transactions, the dashboard, the categories, the accounts and the system were refetched — so the
 * screen kept its 0.0% beside a pill that said 69%. The rules go too: Start over removes the reader's
 * and keeps or puts back the shipped ones (#1889), and the rules list caches for five minutes.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { useInvalidateAfterTask } from "./tasks";

describe("what a finished task refreshes", () => {
  it("refreshes both question caches and the rules with the rest", () => {
    const qc = new QueryClient();
    const invalidate = vi.spyOn(qc, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useInvalidateAfterTask(), { wrapper });

    result.current();

    const keys = invalidate.mock.calls.map(([filters]) => JSON.stringify(filters?.queryKey));
    for (const key of ["questions", "rules", "transactions", "dashboard", "categories"]) {
      expect(keys).toContain(JSON.stringify([key]));
    }
  });

  it("reaches the screen's cache and the pill's under the one prefix", async () => {
    const qc = new QueryClient();
    qc.setQueryData(["questions", "overview"], { share: 0 });
    qc.setQueryData(["questions", "strip"], { share: 0.69 });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useInvalidateAfterTask(), { wrapper });

    result.current();

    expect(qc.getQueryState(["questions", "overview"])?.isInvalidated).toBe(true);
    expect(qc.getQueryState(["questions", "strip"])?.isInvalidated).toBe(true);
  });
});
