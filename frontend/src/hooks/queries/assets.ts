import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function useManualAssets(includeInactive = false) {
  return useQuery({
    queryKey: ["assets", includeInactive],
    queryFn: () => api.assets.list(includeInactive),
  });
}

export function useManualAssetSummary() {
  return useQuery({
    queryKey: ["assets", "summary"],
    queryFn: api.assets.summary,
  });
}

export function useCreateManualAsset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.assets.create,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["assets"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useUpdateManualAsset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: Parameters<typeof api.assets.update>[1] }) =>
      api.assets.update(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["assets"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useDeleteManualAsset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.assets.delete,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["assets"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useAssetValuations(assetId: string, enabled = true) {
  return useQuery({
    queryKey: ["assets", assetId, "valuations"],
    queryFn: () => api.assets.listValuations(assetId),
    enabled: enabled && Boolean(assetId),
  });
}

export function useAddAssetValuation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: { as_of: string; value: number } }) =>
      api.assets.addValuation(id, body),
    onSuccess: (_data, { id }) => {
      qc.invalidateQueries({ queryKey: ["assets"] });
      qc.invalidateQueries({ queryKey: ["assets", id, "valuations"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

/* CORRECT OR REMOVE ONE OBSERVATION (#1089): the same three invalidations as adding one, for the
   same reason — the backend promotes the newest observation that remains to `current_value`, so
   the headline, the history and the board must all be read again. */
export function useUpdateAssetValuation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      valuationId,
      body,
    }: {
      id: string;
      valuationId: string;
      body: { as_of?: string; value?: number };
    }) => api.assets.updateValuation(id, valuationId, body),
    onSuccess: (_data, { id }) => {
      qc.invalidateQueries({ queryKey: ["assets"] });
      qc.invalidateQueries({ queryKey: ["assets", id, "valuations"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useDeleteAssetValuation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, valuationId }: { id: string; valuationId: string }) =>
      api.assets.deleteValuation(id, valuationId),
    onSuccess: (_data, { id }) => {
      qc.invalidateQueries({ queryKey: ["assets"] });
      qc.invalidateQueries({ queryKey: ["assets", id, "valuations"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

/** The step after saving a debt (#604): the bookings that could be the money it brought in. Asked
 *  once per saved debt and never refetched — the step is a moment, not a view that follows the
 *  ledger. */
export function useIncomingCandidates(assetId: string | null) {
  return useQuery({
    queryKey: ["assets", "incoming-candidates", assetId],
    queryFn: () => api.assets.incomingCandidates(assetId!),
    enabled: assetId !== null,
    staleTime: Infinity,
  });
}
