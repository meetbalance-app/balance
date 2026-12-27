import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { ManualAccountCreate, AccountUpdate } from "@/lib/types";

/**
 * When someone last STATED what an account holds — the designer's second place, 10 September 2026.
 *
 * *"De saldoherstelling is de tweede plek, en dezelfde vorm. Hij hoort bij een rekening en niet bij
 * een envelop, dus hij hoort in de tijdlijn van die rekening."*
 *
 * MOUNTED LAZILY, like everything else in that drawer: one request when a reader opens one card,
 * not twelve when the panel draws.
 */
export function useBalanceAdjustments(accountId: string, enabled = true) {
  return useQuery({
    queryKey: ["accounts", accountId, "balance-adjustments"],
    queryFn: () => api.accounts.balanceHistory(accountId),
    enabled: enabled && accountId.length > 0,
    staleTime: 30_000,
  });
}

export function useAccounts() {
  return useQuery({
    queryKey: ["accounts"],
    queryFn: api.accounts.list,
    staleTime: 2 * 60_000,
  });
}

/** `enabled`: the panel mounted closed on the dashboard reads it once it opens, or once the first
 *  screen has its figures (#2696), not in front of them. */
export function useAccountsSummary(enabled = true) {
  return useQuery({
    queryKey: ["accounts", "summary"],
    queryFn: api.accounts.summary,
    staleTime: 2 * 60_000,
    enabled,
  });
}

/** Under `["transactions"]`, so an edited or imported row refreshes the three terms it is in. */
export function useAccountFlows(accountId: string, period: { from_date: string; to_date: string }) {
  return useQuery({
    queryKey: ["transactions", "account-flows", accountId, period.from_date, period.to_date],
    queryFn: () => api.accounts.flows(accountId, period),
  });
}

/**
 * Every active account, the hidden ones included (#579). Its own key under `["accounts"]`, so the
 * invalidations the mutations already do reach it; fetched only by the section that lists what
 * the reader hid and offers it back.
 */
export function useAccountsIncludingHidden(enabled = true) {
  return useQuery({
    queryKey: ["accounts", "including-hidden"],
    queryFn: api.accounts.listIncludingHidden,
    staleTime: 2 * 60_000,
    enabled,
  });
}

/**
 * The accounts panel's order, sent WHOLE so what lands is what the reader was looking at (#1078,
 * F40). Order only: no figure reads it, so the two lists of accounts are all that is read again.
 */
export function useReorderAccounts() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (accountIds: string[]) => api.accounts.reorder(accountIds),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["accounts"], exact: true });
      qc.invalidateQueries({ queryKey: ["accounts", "including-hidden"] });
    },
  });
}

/** Candidates for a card's settlement account. Only fetched when a dialog is actually open: an
 *  empty answer is a real one (a card that has never been paid), and asking for it on every render
 *  of the settings page would be a query whose answer nobody is reading. */
export function useSettlementCandidates(accountId: string | null) {
  return useQuery({
    queryKey: ["settlement-candidates", accountId],
    queryFn: () => api.accounts.settlementCandidates(accountId as string),
    enabled: Boolean(accountId),
    staleTime: 60_000,
  });
}

export function useCreateAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ManualAccountCreate) => api.accounts.create(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useCreateAccountForce() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ManualAccountCreate) => api.accounts.createForce(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

/**
 * Fields whose change moves no figure the dashboard adds up (#1525): the list shows them, and the
 * savings goals draw the goal and name its account. The alerts and the health score read the
 * threshold and the goal too; they go stale with the rest and are read again at their next poll or
 * mount.
 */
const LIST_FIELDS = new Set([
  "name",
  "low_balance_threshold",
  "savings_goal",
  "savings_target_date",
]);

/** What a balance, a kind, ownership — any other field — can move besides the list (#1525). */
const ACCOUNT_FIGURES = [
  "summary",
  "net-worth-history",
  "safe-to-spend",
  "savings-goals",
  "currency-exposure",
];

export function useUpdateAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: AccountUpdate }) =>
      api.accounts.update(id, body),
    // Read again what the change can move, not the whole dashboard (#1525): a rename refetched 23
    // queries plus every open card's trend. The rest goes stale without a request, and is read
    // again when it next mounts.
    onSuccess: (_data, { body }) => {
      // A hide or a restore moves every figure — cashflow cards, alerts and each envelope's Spent
      // included (#1621): the whole board is read again, as `useDeleteAccount`'s hide does. So do
      // a close, a reopen and a leave-out (#1078).
      if (
        body.hidden_by_user !== undefined ||
        body.counts_in !== undefined ||
        body.closed_on !== undefined
      ) {
        qc.invalidateQueries({ queryKey: ["accounts"] });
        qc.invalidateQueries({ queryKey: ["dashboard"] });
        qc.invalidateQueries({ queryKey: ["budgets"] });
        return;
      }
      const figures = Object.keys(body).some((field) => !LIST_FIELDS.has(field));
      qc.invalidateQueries({ queryKey: ["dashboard"], refetchType: "none" });
      qc.invalidateQueries({ queryKey: ["accounts"], exact: !figures });
      for (const key of figures ? ACCOUNT_FIGURES : ["savings-goals"]) {
        qc.invalidateQueries({ queryKey: ["dashboard", key] });
      }
    },
  });
}

export function useDeleteAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, force }: { id: string; force?: boolean }) => api.accounts.delete(id, force),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      // A synced account is hidden, and a hidden account spends no envelope (#1621).
      qc.invalidateQueries({ queryKey: ["budgets"] });
    },
  });
}

export function useReconcile(id: string, enabled: boolean) {
  return useQuery({
    queryKey: ["accounts", "reconcile", id],
    queryFn: () => api.accounts.reconcile(id),
    enabled,
  });
}

export function useBalanceHistory(id: string, enabled: boolean) {
  return useQuery({
    queryKey: ["accounts", "balance-history", id],
    queryFn: () => api.accounts.balanceHistory(id),
    enabled,
  });
}

export function useAccountMovements(id: string, enabled: boolean) {
  return useQuery({
    queryKey: ["accounts", "movements", id],
    queryFn: () => api.accounts.movements(id),
    enabled,
  });
}

export function useBalanceTrend(id: string, enabled = true, days = 90) {
  return useQuery({
    queryKey: ["accounts", "balance-trend", id, days],
    queryFn: () => api.accounts.balanceTrend(id, days),
    enabled,
    staleTime: 10 * 60_000,
  });
}
