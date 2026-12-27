import type { ReactNode } from "react";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useFinancialHealth } from "@/hooks/use-financial-health";

import { useAccounts, useBalanceTrend, useDeleteAccount, useUpdateAccount } from "./accounts";
import { useAssistantAct } from "./assistant";
import { useBudgetEnvelopes } from "./budgets";
import { useCategories } from "./categories";
import {
  useCashflow,
  useCategoryBreakdownFull,
  useCurrencyExposure,
  useDailySpend,
  useDashboardAlerts,
  useDashboardInsights,
  useDashboardSummary,
  useDashboardSummaryYoy,
  useForecast,
  useIncomeSources,
  useMultiCategoryTrend,
  useNetWorthHistory,
  useRecurringExpenses,
  useSafeToSpend,
  useSavingsGoals,
} from "./dashboard";
import { useAnswerQuestion, useQuestions, useQuestionsStrip } from "./questions";
import { useDuplicateSuspects, useTransactions, useTransactionsDateRange } from "./transactions";

/**
 * WHAT ONE CHANGE READS AGAIN (#1525), counted in requests on the desktop dashboard.
 *
 * Measured on a copy of production on 25 September 2026: after a rename the frontend refetched the
 * 23 queries under the accounts and the dashboard plus one trend per open account card, and after
 * an answer 28, with the next question waiting behind them. The page below holds open what the
 * desktop dashboard holds open under those keys, through the hooks it uses, with the questions
 * pill open — so a key that changes in a hook changes here too.
 */

const m = vi.hoisted(() => ({ calls: [] as string[], answers: {} as Record<string, unknown> }));

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  // Every endpoint answers at once and writes down which it was: the counts below are of these.
  const endpoints = (group: string) =>
    new Proxy(
      {},
      {
        get: (_target, name) => () => {
          const call = `${group}.${String(name)}`;
          m.calls.push(call);
          return Promise.resolve(m.answers[call] ?? null);
        },
      },
    );
  return { ...actual, api: new Proxy({}, { get: (_target, group) => endpoints(String(group)) }) };
});

const MONTH = { from_date: "2026-09-01", to_date: "2026-09-25" };

/** One open account card: its trend is the "+ N" the issue counts. */
function Card({ id }: { id: string }) {
  useBalanceTrend(id);
  return null;
}

function Dashboard({ cards }: { cards: string[] }) {
  useAccounts();
  useQuestionsStrip();
  useQuestions();
  useDashboardAlerts();
  useDashboardInsights();
  useSafeToSpend();
  useDashboardSummary(MONTH);
  useDashboardSummary({ from_date: "2026-08-01", to_date: "2026-08-25" });
  useDashboardSummary();
  useDashboardSummaryYoy(MONTH);
  useNetWorthHistory({ from_date: "2025-09-01", to_date: "2026-09-25" });
  useCashflow();
  useCashflow({ from_date: "2025-10-01", to_date: "2026-09-25" });
  useFinancialHealth(MONTH);
  useCategoryBreakdownFull(MONTH);
  useDailySpend(MONTH);
  useIncomeSources(MONTH);
  useForecast();
  useSavingsGoals();
  useCurrencyExposure();
  useRecurringExpenses();
  useMultiCategoryTrend(2026);
  useMultiCategoryTrend(2025);
  useTransactions({ page: 1, page_size: 1 });
  useTransactions({ page: 1, page_size: 10 });
  useTransactionsDateRange();
  useDuplicateSuspects();
  useCategories();
  useBudgetEnvelopes();
  return (
    <>
      {cards.map((id) => (
        <Card key={id} id={id} />
      ))}
    </>
  );
}

function openDashboard(cards: string[] = []) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>
      <Dashboard cards={cards} />
      {children}
    </QueryClientProvider>
  );
  return { qc, wrapper };
}

/** Every request the page made has come back. */
async function settled(qc: QueryClient) {
  await waitFor(() => {
    expect(m.calls.length).toBeGreaterThan(0);
    expect(qc.isFetching()).toBe(0);
  });
}

/** What was read from `from` on, less the change itself. */
const readsSince = (from: number, change: string) =>
  m.calls.slice(from).filter((call) => call !== change);

/** A figure the change did not read again is stale, so the board reads it when it next mounts. */
const alertsStale = (qc: QueryClient) =>
  qc.getQueryCache().find({ queryKey: ["dashboard", "alerts"] })?.state.isInvalidated;

beforeEach(() => {
  m.calls.length = 0;
  m.answers = { "dashboard.categories": { items: [] } };
});

describe("an account change (#1525)", () => {
  it("reads the list and the savings goals again after a rename, and nothing else", async () => {
    const { qc, wrapper } = openDashboard(["a1", "a2", "a3"]);
    const { result } = renderHook(() => useUpdateAccount(), { wrapper });
    await settled(qc);
    // The measured page: 20 of its queries sit under the dashboard key.
    expect(qc.getQueryCache().findAll({ queryKey: ["dashboard"] })).toHaveLength(20);
    const from = m.calls.length;

    await act(async () => {
      await result.current.mutateAsync({ id: "a1", body: { name: "Joint account" } });
    });
    await settled(qc);

    expect(readsSince(from, "accounts.update").sort()).toEqual([
      "accounts.list",
      "dashboard.savingsGoals",
    ]);
    expect(alertsStale(qc)).toBe(true);
  });

  it("reads at most eight queries plus each open card's trend after a kind change", async () => {
    const cards = ["a1", "a2", "a3"];
    const { qc, wrapper } = openDashboard(cards);
    const { result } = renderHook(() => useUpdateAccount(), { wrapper });
    await settled(qc);
    const from = m.calls.length;

    await act(async () => {
      await result.current.mutateAsync({ id: "a1", body: { manual_account_kind: "savings" } });
    });
    await settled(qc);

    const reads = readsSince(from, "accounts.update");
    expect(reads.filter((call) => call === "accounts.balanceTrend")).toHaveLength(cards.length);
    expect(reads).toEqual(
      expect.arrayContaining([
        "accounts.list",
        "dashboard.summary",
        "dashboard.netWorthHistory",
        "dashboard.safeToSpend",
        "dashboard.savingsGoals",
        "dashboard.currencyExposure",
      ]),
    );
    expect(reads.length).toBeLessThanOrEqual(8 + cards.length);
  });

  it("reads the whole board again after a hide or a restore (#1621)", async () => {
    const { qc, wrapper } = openDashboard();
    const { result } = renderHook(() => useUpdateAccount(), { wrapper });
    await settled(qc);
    const from = m.calls.length;

    await act(async () => {
      await result.current.mutateAsync({ id: "a1", body: { hidden_by_user: false } });
    });
    await settled(qc);

    // A restored bank account is back in every cashflow figure and every alert, not only in the
    // figures a balance moves, so the cards that count its bookings are read again too.
    const reads = readsSince(from, "accounts.update");
    expect(reads).toEqual(
      expect.arrayContaining([
        "accounts.list",
        "dashboard.summary",
        "dashboard.cashflow",
        "dashboard.categories",
        "dashboard.dailySpend",
        "dashboard.incomeSources",
        "dashboard.forecast",
        "dashboard.alerts",
        // And the envelopes, whose Spent counts the restored account's bookings again (#1621).
        "budgets.envelopes",
      ]),
    );
  });

  it("reads the envelopes again after a delete's hide (#1621)", async () => {
    const { qc, wrapper } = openDashboard();
    const { result } = renderHook(() => useDeleteAccount(), { wrapper });
    await settled(qc);
    const from = m.calls.length;

    await act(async () => {
      await result.current.mutateAsync({ id: "a1" });
    });
    await settled(qc);

    expect(readsSince(from, "accounts.delete")).toEqual(
      expect.arrayContaining(["accounts.list", "dashboard.summary", "budgets.envelopes"]),
    );
  });
});

describe("an answer to a question (#1525)", () => {
  it("reads at most eight queries, none of them a dashboard figure", async () => {
    const { qc, wrapper } = openDashboard();
    const { result } = renderHook(() => useAnswerQuestion(), { wrapper });
    await settled(qc);
    const from = m.calls.length;

    await act(async () => {
      await result.current.mutateAsync({ id: "q1", rowIds: ["t1"], categoryId: "cat_groceries" });
    });
    await settled(qc);

    const reads = readsSince(from, "transactions.bulkCategorize");
    expect(reads).toEqual(
      expect.arrayContaining([
        "questions.overview",
        "questions.strip",
        "transactions.list",
        "categories.list",
        "budgets.envelopes",
      ]),
    );
    expect(reads.filter((call) => call.startsWith("dashboard."))).toEqual([]);
    expect(reads.length).toBeLessThanOrEqual(8);
    expect(alertsStale(qc)).toBe(true);
  });
});

describe("a confirmed copilot action (#2068)", () => {
  const BUDGET = {
    kind: "set_category_budget",
    params: { category: "Boodschappen", monthly_amount: 375 },
  };

  it("reads the envelopes again once the action has run", async () => {
    m.answers["assistant.act"] = { ok: true, message: "Budget for Boodschappen set to € 375." };
    const { qc, wrapper } = openDashboard();
    const { result } = renderHook(() => useAssistantAct(), { wrapper });
    await settled(qc);
    const from = m.calls.length;

    await act(async () => {
      await result.current.mutateAsync(BUDGET);
    });
    await settled(qc);

    expect(readsSince(from, "assistant.act")).toContain("budgets.envelopes");
  });

  it("reads nothing again when the server did not run it", async () => {
    m.answers["assistant.act"] = { ok: false, message: "No category matching 'x'." };
    const { qc, wrapper } = openDashboard();
    const { result } = renderHook(() => useAssistantAct(), { wrapper });
    await settled(qc);
    const from = m.calls.length;

    await act(async () => {
      await result.current.mutateAsync(BUDGET);
    });
    await settled(qc);

    expect(readsSince(from, "assistant.act")).toEqual([]);
  });
});
