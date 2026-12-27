import { keepPreviousData, useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { ActivityFilter } from "@/lib/types";

const UPDATE_POLL_MS = 3_000;

export function useSystemConfig() {
  return useQuery({
    queryKey: ["system", "config"],
    queryFn: api.system.config,
    staleTime: 5 * 60_000,
  });
}

export function useUpdateSystemConfig() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.system.updateConfig,
    onSuccess: () => {
      // `/assistant/status` reads the same settings: without this, Insights went on offering or
      // hiding "Why?" for up to a minute after a save, and an explanation asked under the old
      // sharing choice stayed. Not awaited: a save waits for its own config, not the copilot's.
      void qc.invalidateQueries({ queryKey: ["assistant"] });
      return qc.invalidateQueries({ queryKey: ["system"] });
    },
  });
}

export function useUploadCert() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.system.uploadCert,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["system"] }),
  });
}

/** `enabled` false asks nothing (#2673): the header's menu shows the version only while it is open,
 *  and read on every load and every minute after it cost a request each time for a line nobody saw. */
export function useSystemVersion(enabled = true) {
  return useQuery({
    queryKey: ["system", "version"],
    queryFn: api.system.version,
    enabled,
    refetchInterval: enabled ? 60_000 : false,
  });
}

export function useSystemHealth(enabled = true) {
  return useQuery({
    queryKey: ["system", "health"],
    queryFn: api.system.health,
    enabled,
    staleTime: 30_000,
    refetchInterval: enabled ? 60_000 : false,
  });
}

/** What the installer chose — proxy or direct, who does HTTPS, the passkey name (#1814). */
export function useSystemConnection(enabled = true) {
  return useQuery({
    queryKey: ["system", "connection"],
    queryFn: api.system.connection,
    enabled,
    staleTime: 60_000,
  });
}

export function useSystemIntegrations(enabled = true) {
  return useQuery({
    queryKey: ["system", "integrations"],
    queryFn: api.system.integrations,
    enabled,
    staleTime: 60_000,
  });
}

/**
 * The activity log, one page at a time — her panel 39, second version, at the owner's page size of
 * twenty-five: a pager that stays where it is and a page you can come back to. The previous page's
 * rows stay on screen while the next one loads, so paging does not blank the list. NOT POLLED —
 * the owner's ruling of 17 September 2026 for the journal it replaced: load on open, no poll,
 * Refresh is the reader's own act. The journal itself is now the kind `journal` of this same
 * query (19 September): one log, not two.
 */
export function useActivityLog(filter: ActivityFilter, page = 1, pageSize = 100, enabled = true) {
  return useQuery({
    queryKey: ["activity", filter, page, pageSize],
    queryFn: () => api.activity.list(filter, (page - 1) * pageSize, pageSize),
    placeholderData: keepPreviousData,
    staleTime: 10_000,
    enabled,
  });
}

export function useDownloadLogpack() {
  return useMutation({
    mutationFn: (opts?: { lines?: number; includeFrontend?: boolean }) =>
      api.system.downloadLogpack(opts?.lines ?? 300, opts?.includeFrontend ?? true),
  });
}

export function useOcrRuntimeHealth(enabled = true) {
  return useQuery({
    queryKey: ["system", "ocr-health"],
    queryFn: api.system.ocrHealth,
    enabled,
    staleTime: 60_000,
    refetchInterval: enabled ? 60_000 : false,
  });
}

export function useRestartBackend() {
  return useMutation({ mutationFn: api.system.restart });
}

/** Behind the password and the current code, as the restore is (#1959). */
export function useDownloadOnlineBackup() {
  return useMutation({
    mutationFn: (v: { currentPassword: string; totpCode: string }) =>
      api.system.downloadOnlineBackup(v.currentPassword, v.totpCode),
  });
}

/** Behind the password and the current code (#1759); a copy of another server takes its recovery
 *  key (#2081). */
export function useRestoreBackup() {
  return useMutation({
    mutationFn: (v: {
      file: File;
      currentPassword: string;
      totpCode: string;
      recoveryKey?: string;
    }) => api.system.restore(v.file, v.currentPassword, v.totpCode, v.recoveryKey),
  });
}

/** Whether the backups have a recovery key, and since when (#2081). */
export function useRecoveryKeyStatus() {
  return useQuery({
    queryKey: ["system", "recovery-key"],
    queryFn: api.system.recoveryKeyStatus,
    staleTime: 60_000,
  });
}

/** A new recovery key behind the password and the code; the dashboard stops asking for one. */
export function useMakeRecoveryKey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { currentPassword: string; totpCode: string }) =>
      api.system.makeRecoveryKey(v.currentPassword, v.totpCode),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["dashboard", "alerts"] });
      return qc.invalidateQueries({ queryKey: ["system", "recovery-key"] });
    },
  });
}

export function useFxRates() {
  return useQuery({
    queryKey: ["system", "fx-rates"],
    queryFn: () => api.system.fxRates(),
    staleTime: 30 * 60_000,
  });
}

export function useFxRefresh() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.system.fxRefresh(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["system", "fx-rates"] });
      qc.invalidateQueries({ queryKey: ["dashboard", "currency-exposure"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["budgets"] });
      const totalsConvertedOnTheServer = [
        ["accounts", "summary"],
        ["transactions", "account-flows"],
        ["investments", "summary"],
        ["assets", "summary"],
      ];
      for (const key of totalsConvertedOnTheServer) qc.invalidateQueries({ queryKey: key });
    },
  });
}

/** Not on a cloud tenant (#2208): the hosting side updates it, and the route answers 403. */
function useOperatorRoutes(): boolean {
  const config = useSystemConfig().data;
  return config !== undefined && config.deployment !== "cloud";
}

export function useUpdateCheck() {
  const enabled = useOperatorRoutes();
  return useQuery({
    queryKey: ["system", "update-check"],
    queryFn: api.system.updateCheck,
    enabled,
    staleTime: 60 * 60_000,
    refetchInterval: 60 * 60_000,
    retry: false,
  });
}

/** Every few seconds while a run names a running step (#2084), and while `follow` asks: the minute
 *  after the button starts a run, before that run has written its first step. */
export function useUpdateStatus(follow = false) {
  const enabled = useOperatorRoutes();
  return useQuery({
    queryKey: ["system", "update-status"],
    queryFn: api.system.updateStatus,
    enabled,
    retry: false,
    refetchInterval: (query) =>
      follow || query.state.data?.status === "in-progress" ? UPDATE_POLL_MS : false,
  });
}

export function useApplyUpdate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.system.applyUpdate,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["system"] }),
  });
}

/** A cloud tenant's erase request (#2208); only asked where the config says cloud. */
export function useEraseRequest(enabled: boolean) {
  return useQuery({
    queryKey: ["cloud", "erase-request"],
    queryFn: api.system.eraseRequest,
    enabled,
    retry: false,
  });
}

export function useRequestErase() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ currentPassword, totpCode }: { currentPassword: string; totpCode: string }) =>
      api.system.requestErase(currentPassword, totpCode),
    onSuccess: (data) => qc.setQueryData(["cloud", "erase-request"], data),
  });
}
