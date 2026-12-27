import { useEffect, useRef } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function useSyncStatus() {
  return useQuery({
    queryKey: ["sync-status"],
    queryFn: api.sync.status,
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.is_syncing ? 2_000 : 30_000;
    },
  });
}

/**
 * Pull fresh data into the dashboard the moment a sync finishes — manual OR the scheduled
 * 6-hourly one. The sync runs in the background, so the trigger mutation's invalidation fires too
 * early; instead we watch `last_sync_at` (the completion timestamp, which `useSyncStatus` polls)
 * and invalidate the data queries when it advances. Call once, app-wide (mounted in the header).
 */
export function useRefreshOnSyncComplete() {
  const qc = useQueryClient();
  const { data } = useSyncStatus();
  const lastSeen = useRef<string | null | undefined>(undefined);

  useEffect(() => {
    const lastSync = data?.last_sync_at ?? null;
    if (lastSeen.current === undefined) {
      // First read after mount: record the baseline, don't refresh.
      lastSeen.current = lastSync;
      return;
    }
    if (lastSync && lastSync !== lastSeen.current) {
      lastSeen.current = lastSync;
      // "budgets" since #1255: the dashboard's Budgets card reads the envelope board.
      // "simplefin-status" since #1795: its page shows the round's institutions and errors.
      for (const key of [
        "accounts",
        "transactions",
        "dashboard",
        "categories",
        "budgets",
        "simplefin-status",
      ]) {
        qc.invalidateQueries({ queryKey: [key] });
      }
    }
  }, [data?.last_sync_at, qc]);
}

export function useTriggerSync() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.sync.trigger,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sync-status"] });
      qc.invalidateQueries({ queryKey: ["sync-sessions"] });
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["categories"] });
      qc.invalidateQueries({ queryKey: ["budgets"] });
      // The activity row asks every two seconds from here on (#1454).
      qc.invalidateQueries({ queryKey: ["activity-recent"] });
    },
  });
}

/**
 * Re-run the transfer matcher and the categorisation engine over everything.
 *
 * THE REPAIR THE HELP POINTS AT. Adding an account by hand does not trigger a rematch, so the
 * stored "this was an internal transfer" flag can lag behind what the dashboard already shows.
 * The endpoint has always existed; until now it had no caller, which meant the only way to run
 * it was a terminal — not something to ask of a reader.
 *
 * Invalidates the same set as a sync, because it can change the same things.
 */
export function useSyncSessions(enabled = true) {
  return useQuery({
    queryKey: ["sync-sessions"],
    queryFn: api.sync.listSessions,
    staleTime: 30_000,
    enabled,
  });
}

export function useDisconnectSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (sessionId: string) => api.sync.disconnectSession(sessionId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sync-sessions"] });
      qc.invalidateQueries({ queryKey: ["sync-status"] });
      // The accounts that went with the consent are gone; leaving them listed reads as the
      // unlink having failed, right after a dialog named them one by one.
      qc.invalidateQueries({ queryKey: ["accounts"] });
    },
  });
}

export function useForceResync() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      sessionId,
      accountUid,
      clear = false,
      fromDate,
    }: {
      sessionId: string;
      accountUid: string;
      clear?: boolean;
      fromDate?: string;
    }) =>
      api.sync.forceSync(sessionId, {
        account_uid: accountUid,
        clear,
        from_date: fromDate,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["categories"] });
      qc.invalidateQueries({ queryKey: ["sync-sessions"] });
    },
  });
}
