import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api";

export function useBudgetEnvelopes(monthKey?: string) {
  return useQuery({
    queryKey: ["budgets", "envelopes", monthKey ?? null],
    queryFn: () => api.budgets.envelopes(monthKey),
    staleTime: 30_000,
  });
}

/**
 * The past months whose envelope rows are still open, oldest first (#409). One line at the top of
 * Budgets reads it; the alert on the dashboard points at that line.
 */
export function useUnclosedMonths() {
  return useQuery({
    queryKey: ["budgets", "unclosed-months"],
    queryFn: () => api.budgets.unclosedMonths(),
    staleTime: 30_000,
  });
}

/**
 * What Suggest in the Set budgets dialog fills in: the board's suggestion for every top-level
 * category (#1977). Asked for only while the dialog is open (#1526).
 */
export function usePlanSuggestions(enabled: boolean) {
  return useQuery({
    queryKey: ["budgets", "plan-suggestions"],
    queryFn: () => api.budgets.planSuggestions(),
    enabled,
    staleTime: 30_000,
  });
}

/**
 * What the reader moved in or out of one envelope this month — her §7 left column, second kind.
 *
 * ENABLED ONLY WHILE THE PANEL IS OPEN, which is what `enabled` is for here: the detail mounts per
 * row and there can be sixteen rows on a board. A query per row on mount would be sixteen requests
 * for a column nobody has looked at yet.
 */
export function useEnvelopeMovements(monthKey: string, categoryId: string, enabled = true) {
  return useQuery({
    queryKey: ["budgets", "movements", monthKey, categoryId],
    queryFn: () => api.budgets.envelopeMovements(monthKey, categoryId),
    enabled: enabled && monthKey.length > 0 && categoryId.length > 0,
    staleTime: 30_000,
  });
}

/**
 * What one envelope spent in each month up to the one on screen — the detail's trend (#1079,
 * F60). Oldest first, at most twelve; the server walks the months and the detail only draws them.
 */
export function useEnvelopeTrend(monthKey: string, categoryId: string, enabled = true) {
  return useQuery({
    queryKey: ["budgets", "trend", monthKey, categoryId],
    queryFn: () => api.budgets.envelopeTrend(monthKey, categoryId),
    enabled: enabled && monthKey.length > 0 && categoryId.length > 0,
    staleTime: 30_000,
  });
}

export function useAllocateEnvelopeBudget() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      month_key: string;
      category_id: string;
      amount: number;
      notes?: string | null;
    }) => api.budgets.allocate(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["budgets"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useAdjustEnvelopeBudget() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      month_key: string;
      category_id: string;
      amount: number;
      notes?: string | null;
    }) => api.budgets.adjust(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["budgets"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

/**
 * Move money between two envelopes in one handling.
 *
 * Not two adjust calls from the caller: the backend writes both postings under one source id, so
 * a move can never be read back as two unrelated adjustments — and a failure leaves neither side
 * changed rather than the giving side emptied.
 */
export function useMoveEnvelopeBudget() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      month_key: string;
      from_category_id: string;
      to_category_id: string;
      amount: number;
      notes?: string | null;
    }) => api.budgets.move(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["budgets"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

/**
 * Her `Automatisch toewijzen` menu, with the figure on every line.
 *
 * ONE REQUEST FOR THE WHOLE MENU rather than one per line: each figure is capped by the same pool,
 * so five separate answers could disagree about how much of it is left.
 */
export function useAutoAssignPreview(monthKey: string, enabled = true) {
  return useQuery({
    queryKey: ["budgets", "auto-assign", monthKey],
    queryFn: () => api.budgets.autoAssignPreview(monthKey),
    enabled: enabled && monthKey.length > 0,
    staleTime: 5_000,
  });
}

export function useAutoAssign() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: {
      month_key: string;
      strategy:
        | "toTarget"
        | "likeLastMonth"
        | "averageAssigned"
        | "averageSpent"
        | "spentLastMonth"
        | "reduceOverfunding"
        | "allBack"
        | "resetAvailable";
      category_ids?: string[] | null;
    }) => api.budgets.autoAssign(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["budgets"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}
