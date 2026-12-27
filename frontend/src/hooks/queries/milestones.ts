import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function useMilestones() {
  return useQuery({ queryKey: ["milestones"], queryFn: () => api.milestones.list() });
}

export function useCreateMilestone() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.milestones.create,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["milestones"] }),
  });
}

export function useDeleteMilestone() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.milestones.delete(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["milestones"] }),
  });
}
