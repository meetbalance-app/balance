import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function useInvestments(includeInactive = false) {
  return useQuery({
    queryKey: ["investments", includeInactive],
    queryFn: () => api.investments.list(includeInactive),
  });
}

export function useInvestmentSummary() {
  return useQuery({
    queryKey: ["investments", "summary"],
    queryFn: api.investments.summary,
  });
}

export function useCreateInvestment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.investments.create,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["investments"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useUpdateInvestment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      body,
    }: {
      id: string;
      body: Parameters<typeof api.investments.update>[1];
    }) => api.investments.update(id, body),
    onSuccess: (_data, { id }) => {
      qc.invalidateQueries({ queryKey: ["investments"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      // A new value is written into the history as today's snapshot (#1565), so the history the
      // row can open reads again rather than lacking the figure the headline already shows.
      qc.invalidateQueries({ queryKey: ["investment-snapshots", id] });
    },
  });
}

export function useDeleteInvestment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.investments.delete,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["investments"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useInvestmentSnapshots(id: string) {
  return useQuery({
    queryKey: ["investment-snapshots", id],
    queryFn: () => api.investments.listSnapshots(id),
    enabled: !!id,
  });
}

/**
 * Write down what a holding is worth on a date.
 *
 * IT INVALIDATES THE HOLDINGS TOO, not only the history. The backend promotes the newest
 * observation to `current_value`, so a panel that refreshed its own list alone would show the new
 * row above a headline still carrying the old figure — the two disagreeing on the same screen.
 * `dashboard` for the same reason one step out: net worth counts this holding.
 */
export function useAddInvestmentSnapshot() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: { snapshot_date: string; value: number } }) =>
      api.investments.addSnapshot(id, body),
    onSuccess: (_data, { id }) => {
      qc.invalidateQueries({ queryKey: ["investment-snapshots", id] });
      qc.invalidateQueries({ queryKey: ["investments"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

/* CORRECT OR REMOVE ONE SNAPSHOT (#1089): the same invalidations as adding one — the newest
   snapshot that remains becomes the holding's value, so the headline and the board follow. */
export function useUpdateInvestmentSnapshot() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      snapshotId,
      body,
    }: {
      id: string;
      snapshotId: string;
      body: { snapshot_date?: string; value?: number };
    }) => api.investments.updateSnapshot(id, snapshotId, body),
    onSuccess: (_data, { id }) => {
      qc.invalidateQueries({ queryKey: ["investment-snapshots", id] });
      qc.invalidateQueries({ queryKey: ["investments"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useDeleteInvestmentSnapshot() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, snapshotId }: { id: string; snapshotId: string }) =>
      api.investments.deleteSnapshot(id, snapshotId),
    onSuccess: (_data, { id }) => {
      qc.invalidateQueries({ queryKey: ["investment-snapshots", id] });
      qc.invalidateQueries({ queryKey: ["investments"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useUpoImport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, file }: { id: string; file: File }) => api.investments.upoImport(id, file),
    onSuccess: (_data, { id }: { id: string; file: File }) => {
      qc.invalidateQueries({ queryKey: ["investment-snapshots", id] });
      qc.invalidateQueries({ queryKey: ["investments"] });
    },
  });
}
