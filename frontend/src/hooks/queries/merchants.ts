import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function useMerchantStats() {
  // No polling: the seed job this used to watch (the OSM seed) is gone since 21 September
  // 2026 — the places fixture loads at start, without a button.
  return useQuery({
    queryKey: ["system", "merchant-stats"],
    queryFn: () => api.system.merchantStats(),
    staleTime: 10_000,
  });
}

export function useMerchantSearch(q: string) {
  return useQuery({
    queryKey: ["system", "merchant-search", q],
    queryFn: () => api.system.merchantSearch(q),
    enabled: q.trim().length >= 2,
    staleTime: 30_000,
  });
}

export function usePatchMerchantAlias() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ aliasId, categoryId }: { aliasId: number; categoryId: string }) =>
      api.system.patchMerchantAlias(aliasId, categoryId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["system", "merchant-search"] });
      qc.invalidateQueries({ queryKey: ["system", "merchant-stats"] });
    },
  });
}

export function useDeleteMerchantAlias() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (aliasId: number) => api.system.deleteMerchantAlias(aliasId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["system", "merchant-search"] });
      qc.invalidateQueries({ queryKey: ["system", "merchant-stats"] });
    },
  });
}
