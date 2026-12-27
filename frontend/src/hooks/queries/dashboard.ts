"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { todayIso } from "@/lib/dates";
import type {
  DashboardAlert,
  DashboardPeriodFilter,
  LoanPaymentMark,
  RecurringDuplicate,
  RecurringDuplicateChoice,
  SubscriptionProfileUpsert,
} from "@/lib/types";

/**
 * NO DATES IS THE MONTH TO DATE, ASKED BY ITS DATES (#2696). The server answers a summary without
 * dates for the 1st to today, in the installation's day, and the band asks that same window by its
 * dates while the period is this month. Two cache entries for one answer were two requests on
 * every load; asking the undated one by the dates the server would fill in makes them one, and
 * `todayIso` is the installation's day the server counts in.
 */
export function useDashboardSummary(filter: DashboardPeriodFilter = {}) {
  const today = filter.from_date || filter.to_date ? null : todayIso();
  const asked: DashboardPeriodFilter =
    today === null ? filter : { from_date: `${today.slice(0, 7)}-01`, to_date: today };
  return useQuery({
    queryKey: ["dashboard", "summary", asked],
    queryFn: () => api.dashboard.summary(asked),
    staleTime: 60_000,
  });
}

/**
 * WHICH MONTH IS THE FIRST WHOLE ONE, per scope (#1744), and the cashflow's first DAY, where the
 * per-day cards begin (#1975). A month counts only when the ledger reaches its 1st (#1538), and the
 * server says so for the bookings each figure counts; `isWholeMonth` reads it. The screens read
 * `/transactions/date-range`, which counts every account, so a hand-kept account's older bookings
 * made a month whole, and a day counted, that the cashflow figures had not seen.
 */
export function useFirstWholeMonth() {
  return useQuery({
    queryKey: ["dashboard", "first-whole-month"],
    queryFn: api.dashboard.firstWholeMonth,
    staleTime: 5 * 60_000,
  });
}

export function useCashflow(filter: DashboardPeriodFilter = {}, enabled = true) {
  return useQuery({
    queryKey: ["dashboard", "cashflow", filter],
    queryFn: () => api.dashboard.cashflow(filter),
    enabled,
    staleTime: 60_000,
  });
}

// The categories endpoint returns { items, grand_total, uncategorized_total, total_spend,
// total_spend_trace }: the donut and the cashflow waterfall need the reconciling total and the
// uncategorized remainder beside the slices.
export function useCategoryBreakdownFull(filter: DashboardPeriodFilter = {}) {
  return useQuery({
    queryKey: ["dashboard", "categories", filter],
    queryFn: () => api.dashboard.categories(filter),
    staleTime: 30_000,
  });
}

export function useSalaryPeriods(enabled: boolean) {
  return useQuery({
    queryKey: ["dashboard", "salary-periods"],
    queryFn: () => api.dashboard.salaryPeriods(),
    enabled,
    staleTime: 5 * 60_000,
  });
}

export function useSalaryDetection() {
  return useQuery({
    queryKey: ["dashboard", "salary-detection"],
    queryFn: () => api.dashboard.salaryDetection(),
    staleTime: 5 * 60_000,
  });
}

export function useRecurringExpenses() {
  return useQuery({
    queryKey: ["dashboard", "recurring"],
    queryFn: () => api.dashboard.recurring(),
    staleTime: 5 * 60_000,
  });
}

export function useSetRecurringOverride() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ keyKind, keyValue, tab }: { keyKind: string; keyValue: string; tab: string }) =>
      api.dashboard.setRecurringOverride(keyKind, keyValue, tab),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["dashboard", "recurring"] }),
  });
}

export function useDeleteRecurringOverride() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ keyKind, keyValue }: { keyKind: string; keyValue: string }) =>
      api.dashboard.deleteRecurringOverride(keyKind, keyValue),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["dashboard", "recurring"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
    },
  });
}

/** What the reader says a loan payment was (#2953): every figure that sets the installment aside moves. */
export function useMarkLoanPayment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      transactionId,
      mark,
    }: {
      transactionId: string;
      mark: LoanPaymentMark | null;
    }) => api.dashboard.markLoanPayment(transactionId, mark),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["dashboard"] }),
  });
}

export function useChooseRecurringDuplicate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      duplicate,
      choice,
    }: {
      duplicate: RecurringDuplicate;
      choice: RecurringDuplicateChoice | null;
    }) => api.dashboard.chooseRecurringDuplicate(duplicate, choice),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["dashboard"] }),
  });
}

export function usePinRecurring() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      tab: string;
      label?: string;
      counterparty_iban?: string;
      counterparty_name?: string;
    }) => api.dashboard.pinRecurring(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["dashboard", "recurring"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["dashboard", "subscription-profile"] });
    },
  });
}

export function useUpsertSubscriptionProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      keyKind,
      keyValue,
      body,
    }: {
      keyKind: string;
      keyValue: string;
      body: SubscriptionProfileUpsert;
    }) => api.dashboard.upsertSubscriptionProfile(keyKind, keyValue, body),
    onSuccess: (_data, variables) => {
      qc.invalidateQueries({ queryKey: ["dashboard", "recurring"] });
      qc.invalidateQueries({
        queryKey: ["dashboard", "subscription-profile", variables.keyKind, variables.keyValue],
      });
    },
  });
}

export function useDeleteSubscriptionProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ keyKind, keyValue }: { keyKind: string; keyValue: string }) =>
      api.dashboard.deleteSubscriptionProfile(keyKind, keyValue),
    onSuccess: (_data, variables) => {
      qc.invalidateQueries({ queryKey: ["dashboard", "recurring"] });
      qc.invalidateQueries({
        queryKey: ["dashboard", "subscription-profile", variables.keyKind, variables.keyValue],
      });
    },
  });
}

export function useDashboardAlerts() {
  return useQuery({
    queryKey: ["dashboard", "alerts"],
    queryFn: () => api.dashboard.alerts(),
    staleTime: 60_000,
    refetchInterval: 5 * 60_000,
  });
}

export function useAcknowledgeDashboardAlert() {
  const qc = useQueryClient();

  return useMutation({
    mutationFn: ({ alertId, fingerprint }: { alertId: string; fingerprint: string }) =>
      api.dashboard.acknowledgeAlert(alertId, fingerprint),
    onMutate: ({ alertId, fingerprint }) => {
      qc.setQueryData<DashboardAlert[] | undefined>(["dashboard", "alerts"], (prev) => {
        if (!prev) return prev;
        return prev.filter((item) => !(item.id === alertId && item.fingerprint === fingerprint));
      });
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ["dashboard", "alerts"] });
    },
  });
}

export function useForecast() {
  return useQuery({
    queryKey: ["dashboard", "forecast"],
    queryFn: () => api.dashboard.forecast(),
    staleTime: 5 * 60_000,
  });
}

export function useSafeToSpend() {
  return useQuery({
    queryKey: ["dashboard", "safe-to-spend"],
    queryFn: () => api.dashboard.safeToSpend(),
    staleTime: 5 * 60_000,
  });
}

export function useCurrencyExposure() {
  return useQuery({
    queryKey: ["dashboard", "currency-exposure"],
    queryFn: () => api.dashboard.currencyExposure(),
    staleTime: 5 * 60_000,
  });
}

export function useAnnualReport(year: number) {
  return useQuery({
    queryKey: ["dashboard", "annual", year],
    queryFn: () => api.dashboard.annual(year),
    staleTime: 5 * 60_000,
  });
}

export function useNetWorthHistory(params: { from_date?: string; to_date?: string } = {}) {
  return useQuery({
    queryKey: ["dashboard", "net-worth-history", params],
    queryFn: () => api.dashboard.netWorthHistory(params),
    staleTime: 10 * 60_000,
  });
}

/** Which days inside the window net worth gained a leg. */
export function useNetWorthEntries(
  params: { from_date: string; to_date?: string },
  enabled = true,
) {
  return useQuery({
    queryKey: ["dashboard", "net-worth-entries", params],
    queryFn: () => api.dashboard.netWorthEntries(params),
    staleTime: 10 * 60_000,
    enabled,
  });
}

export function useCategoryTrend(categoryId: string | null, year: number) {
  return useQuery({
    queryKey: ["dashboard", "category-trend", categoryId, year],
    queryFn: () => api.dashboard.categoryTrend(categoryId!, year),
    enabled: !!categoryId,
    staleTime: 5 * 60_000,
  });
}

export function useMultiCategoryTrend(year: number) {
  return useQuery({
    queryKey: ["dashboard", "multi-category-trend", year],
    queryFn: () => api.dashboard.multiCategoryTrend(year),
    staleTime: 10 * 60_000,
  });
}

export function useDashboardInsights() {
  return useQuery({
    queryKey: ["dashboard", "insights"],
    queryFn: () => api.dashboard.insights(),
    staleTime: 5 * 60_000,
    refetchInterval: 10 * 60_000,
  });
}

/** `enabled`: the year-earlier figures are read only in the comparison that shows them (#2696). */
export function useDashboardSummaryYoy(filter: DashboardPeriodFilter = {}, enabled = true) {
  return useQuery({
    queryKey: ["dashboard", "summary-yoy", filter],
    enabled,
    queryFn: () => api.dashboard.summary(filter, "yoy"),
    staleTime: 5 * 60_000,
  });
}

export function useSavingsGoals() {
  return useQuery({
    queryKey: ["dashboard", "savings-goals"],
    queryFn: () => api.dashboard.savingsGoals(),
    staleTime: 5 * 60_000,
  });
}

export function useIncomeSources(filter: DashboardPeriodFilter = {}) {
  return useQuery({
    queryKey: ["dashboard", "income-sources", filter],
    queryFn: () => api.dashboard.incomeSources(filter),
    staleTime: 30_000,
  });
}

export function useDailySpend(filter: DashboardPeriodFilter = {}) {
  return useQuery({
    queryKey: ["dashboard", "daily-spend", filter],
    queryFn: () => api.dashboard.dailySpend(filter),
    staleTime: 30_000,
  });
}
