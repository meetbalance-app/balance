import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api";
import type { InsightsYearsLens } from "@/lib/types";

/**
 * One month of the Insights page; the running month while `month` is undefined.
 *
 * UNDER THE `dashboard` KEY on purpose: a category, a rule, an account or a sync already
 * invalidates `["dashboard"]`, and these are the same figures seen per month.
 */
export function useInsightsMonth(month?: string) {
  return useQuery({
    queryKey: ["dashboard", "insights-month", month ?? null],
    queryFn: () => api.insights.month(month),
    staleTime: 60_000,
    // Stepping a month keeps the page standing on the last month until the next one is in, so the
    // stepper keeps its focus and nothing below it collapses (as the activity log pages).
    placeholderData: keepPreviousData,
  });
}

/**
 * One view of the table "Where your money goes" (#1663): a lens and the window's last year (the
 * year shown in the month lens); the latest while `end` is undefined. Under `dashboard` for the
 * same reason as the month, and kept on screen while the next view loads, so the arrows keep
 * their focus.
 */
export function useInsightsYears(lens: InsightsYearsLens, end?: number) {
  return useQuery({
    queryKey: ["dashboard", "insights-years", lens, end ?? null],
    queryFn: () => api.insights.years(lens, end),
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });
}

/**
 * "How it shifts" (#1664): the two years the reader picked in the table, or the server's default
 * pair while there are none. Kept on screen while a new pair loads.
 */
export function useInsightsSlope(fromYear?: number, toYear?: number) {
  return useQuery({
    queryKey: ["dashboard", "insights-slope", fromYear ?? null, toYear ?? null],
    queryFn: () => api.insights.slope(fromYear, toYear),
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });
}

/**
 * The copilot's "Why?" for one finding (brief §12). Asked once per month, finding and language and
 * then kept: the server counts every answer against the daily cap, so a reopened panel does not
 * ask again and a failure is not retried.
 */
export function useInsightWhy(month: string, number: 1 | 2 | 3, locale: string) {
  return useQuery({
    queryKey: ["assistant", "insight-why", month, number, locale],
    queryFn: () => api.assistant.insightWhy({ month, number, locale }),
    staleTime: Infinity,
    retry: false,
  });
}
