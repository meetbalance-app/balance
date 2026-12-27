import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { TesterSample } from "@/lib/types";

const SAMPLE = ["tester", "sample"] as const;

/** The tester's fifty (#1563): the same until a new sample is drawn, and never Balance's choice. */
export function useTesterSample() {
  return useQuery({ queryKey: SAMPLE, queryFn: api.tester.sample });
}

/** Fifty new ones; the choices on the old ones go with them. */
export function useNewTesterSample() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.tester.newSample(),
    onSuccess: (sample) => qc.setQueryData(SAMPLE, sample),
  });
}

/** One choice, saved at once. The row shows it before the server answers. Only that ROW moves,
 *  never the whole fifty: a save that fails puts back its own old value, and a save that answers
 *  after another row's, or after a new sample was drawn, cannot bring an older state back (a review
 *  found both, 25 September 2026). */
export function useSetTesterChoice() {
  const qc = useQueryClient();
  const setRow = (id: string, choice: string | null) =>
    qc.setQueryData<TesterSample>(SAMPLE, (current) => {
      if (!current || !current.rows.some((row) => row.id === id)) return current;
      const rows = current.rows.map((row) => (row.id === id ? { ...row, choice } : row));
      return { rows, answered: rows.filter((row) => row.choice != null).length };
    });
  return useMutation({
    mutationFn: ({ id, choice }: { id: string; choice: string | null }) =>
      api.tester.choose(id, choice),
    onMutate: async ({ id, choice }) => {
      await qc.cancelQueries({ queryKey: SAMPLE });
      const previous = qc.getQueryData<TesterSample>(SAMPLE)?.rows.find((row) => row.id === id);
      setRow(id, choice);
      return { previous: previous?.choice ?? null };
    },
    onError: (_error, { id }, context) => setRow(id, context?.previous ?? null),
    onSuccess: (sample, { id }) => {
      const saved = sample.rows.find((row) => row.id === id);
      if (saved) setRow(id, saved.choice);
    },
  });
}
