import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

/**
 * SimpleFIN Bridge (#1795): the connection's status, and the things the reader does with it. A
 * SimpleFIN sync runs in the one sync slot, so its progress is the sync status the header already
 * polls; the connection's own status is asked again when that sync ends. `enabled` keeps a screen
 * every installation draws from asking it where SimpleFIN is not the bank link (#2158).
 */
export function useSimpleFinStatus(enabled = true) {
  return useQuery({
    queryKey: ["simplefin-status"],
    queryFn: api.simplefin.status,
    staleTime: 15_000,
    enabled,
  });
}

/** What a SimpleFIN write can change, beyond the connection's own status. */
const AFTER_A_SIMPLEFIN_WRITE = [
  "simplefin-status",
  "sync-status",
  "sync-sessions",
  "accounts",
  "transactions",
  "dashboard",
  "activity-recent",
];

function useInvalidateAfterSimpleFin() {
  const qc = useQueryClient();
  return () => {
    for (const key of AFTER_A_SIMPLEFIN_WRITE) qc.invalidateQueries({ queryKey: [key] });
  };
}

export function useConnectSimpleFin() {
  const invalidate = useInvalidateAfterSimpleFin();
  return useMutation({
    mutationFn: (setupToken: string) => api.simplefin.connect(setupToken),
    onSuccess: invalidate,
  });
}

export function useSyncSimpleFin() {
  const invalidate = useInvalidateAfterSimpleFin();
  return useMutation({ mutationFn: api.simplefin.sync, onSuccess: invalidate });
}

/** A SimpleFIN account takes over a manual account (#1838): one account afterwards, so every
 *  list of accounts and transactions is asked again. */
export function useLinkSimpleFinAccount() {
  const invalidate = useInvalidateAfterSimpleFin();
  return useMutation({
    mutationFn: ({ accountId, manualAccountId }: { accountId: string; manualAccountId: string }) =>
      api.simplefin.link(accountId, manualAccountId),
    onSuccess: invalidate,
  });
}

export function useDisconnectSimpleFin() {
  const invalidate = useInvalidateAfterSimpleFin();
  return useMutation({ mutationFn: api.simplefin.disconnect, onSuccess: invalidate });
}
