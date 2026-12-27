import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function useApiKeys() {
  return useQuery({ queryKey: ["apikeys"], queryFn: () => api.apiKeys.list(), staleTime: 60_000 });
}

export function useCreateApiKey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.apiKeys.create,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["apikeys"] });
    },
  });
}

export function useDeleteApiKey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.apiKeys.delete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["apikeys"] });
    },
  });
}
