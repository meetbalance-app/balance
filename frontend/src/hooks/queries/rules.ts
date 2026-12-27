import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

function invalidateRuleDependents(qc: QueryClient): void {
  qc.invalidateQueries({ queryKey: ["rules"] });
  qc.invalidateQueries({ queryKey: ["transactions"] });
  qc.invalidateQueries({ queryKey: ["dashboard"] });
  qc.invalidateQueries({ queryKey: ["categories"] });
  // A rule moves bookings between categories, and an envelope is its category's branch (#1255).
  qc.invalidateQueries({ queryKey: ["budgets"] });
}

export function useRules() {
  return useQuery({ queryKey: ["rules"], queryFn: api.rules.list, staleTime: 5 * 60_000 });
}

export function useCreateRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.rules.create,
    onSuccess: () => {
      invalidateRuleDependents(qc);
    },
  });
}

export function useUpdateRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: Parameters<typeof api.rules.update>[1] }) =>
      api.rules.update(id, body),
    onSuccess: () => invalidateRuleDependents(qc),
  });
}

export function useDeleteRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.rules.delete,
    onSuccess: () => invalidateRuleDependents(qc),
  });
}

export function useTestRule() {
  return useMutation({ mutationFn: api.rules.test });
}
