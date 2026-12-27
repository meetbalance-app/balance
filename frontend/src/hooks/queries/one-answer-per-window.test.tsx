/**
 * FEWER VARIANTS ON THE FIRST LOAD, THE SAME FIGURES (#2696).
 *
 * The cards anchored to the calendar month asked the summary with no dates, and the band beside
 * them asked the same window, the 1st to today, by its dates: two requests for one answer. The
 * undated one is now asked by those dates, so the two share one entry. The year-earlier summary
 * is asked only once the comparison that shows it is switched on. That the server's answers are
 * the same field for field is `backend/tests/test_the_dashboard_first_load_shares_its_answers.py`.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const summary = vi.hoisted(() => vi.fn(async () => ({ base_currency: "EUR" })));
const txnSummary = vi.hoisted(() => vi.fn(async () => ({ base_currency: "EUR" })));
vi.mock("@/lib/api", () => ({
  api: { dashboard: { summary }, transactions: { summary: txnSummary } },
}));

import { useDashboardSummary, useDashboardSummaryYoy } from "./dashboard";
import { useTransactionSummary } from "./transactions";

function wrapper() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }
  return Wrapper;
}

beforeEach(() => {
  summary.mockClear();
  txnSummary.mockClear();
  // Noon in Amsterdam, the default installation's zone: the installation's day is the 9th.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-09T11:00:00Z"));
});

afterEach(() => vi.useRealTimers());

describe("one answer per window (#2696)", () => {
  it("asks the undated summary as the month to date, and shares it with the band's", async () => {
    const Wrapper = wrapper();
    renderHook(
      () => {
        useDashboardSummary();
        useDashboardSummary({ from_date: "2026-11-01", to_date: "2026-11-09" });
      },
      { wrapper: Wrapper },
    );
    await waitFor(() => expect(summary).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(summary.mock.calls).toEqual([[{ from_date: "2026-11-01", to_date: "2026-11-09" }]]);
  });

  it("keeps another window its own request", async () => {
    renderHook(
      () => {
        useDashboardSummary();
        useDashboardSummary({ from_date: "2026-10-01", to_date: "2026-10-09" });
      },
      { wrapper: wrapper() },
    );
    await waitFor(() => expect(summary).toHaveBeenCalledTimes(2));
  });

  it("asks the year-earlier summary only when the comparison is on", async () => {
    const period = { from_date: "2026-11-01", to_date: "2026-11-09" };
    renderHook(() => useDashboardSummaryYoy(period, false), { wrapper: wrapper() });
    await new Promise((r) => setTimeout(r, 20));
    expect(summary).not.toHaveBeenCalled();

    renderHook(() => useDashboardSummaryYoy(period, true), { wrapper: wrapper() });
    await waitFor(() => expect(summary).toHaveBeenCalledWith(period, "yoy"));
  });

  it("asks the transactions summary with its sides when asked to, and without them otherwise", async () => {
    const filter = { search: "albert" };
    renderHook(
      () => {
        useTransactionSummary(filter);
        useTransactionSummary(filter, true, true);
      },
      { wrapper: wrapper() },
    );
    await waitFor(() => expect(txnSummary).toHaveBeenCalledTimes(2));
    expect(txnSummary.mock.calls).toEqual(
      expect.arrayContaining([
        [filter, false],
        [filter, true],
      ]),
    );
  });
});
