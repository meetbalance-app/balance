import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { api } from "@/lib/api";
import { useT } from "@/lib/i18n/context";

export function useCategories() {
  return useQuery({
    queryKey: ["categories"],
    queryFn: api.categories.list,
    staleTime: 5 * 60_000,
  });
}

/**
 * THE ARCHIVED ONES (#1078, F53): out of every picker, and listed in Settings → Categories under a
 * line of their own so one can be brought back. Under the `categories` key, so archiving or
 * bringing one back refreshes this list with the other.
 */
export function useArchivedCategories(enabled = true) {
  return useQuery({
    queryKey: ["categories", "archived"],
    queryFn: async () =>
      (await api.categories.withArchived()).filter((category) => category.is_archived),
    staleTime: 5 * 60_000,
    enabled,
  });
}

/**
 * Transactions per category — what puts the twelve someone actually uses at the top of the picker.
 *
 * `enabled` is the point: this runs when a picker OPENS and not before, and never again while
 * somebody types. The counts do not change during a search, and a lookup per keystroke would put a
 * request behind a control whose whole job is to answer instantly.
 */
export function useCategoryUsage(enabled = true) {
  return useQuery({
    queryKey: ["categories", "usage"],
    // Read when it runs, not when the hook is called: a closed picker asks nothing of the API.
    queryFn: () => api.categories.usage(),
    enabled,
    staleTime: 5 * 60_000,
  });
}

/** Categories that received real income (positive, non-internal) in the last N months. */
export function useIncomeActiveCategories(months = 12) {
  return useQuery({
    queryKey: ["categories", "income-active", months],
    queryFn: () => api.categories.incomeActive(months),
    staleTime: 5 * 60_000,
  });
}

export function useUpdateCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: Parameters<typeof api.categories.update>[1] }) =>
      api.categories.update(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["categories"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      // The envelope board is built FROM categories — `monthly_budget` seeds the row,
      // `target_amount` drives the suggestion (#408).
      qc.invalidateQueries({ queryKey: ["budgets"] });
    },
  });
}

/** Set the board's order. Sends the whole list, so what lands is what the reader was looking at. */
export function useReorderCategories() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (categoryIds: string[]) => api.categories.reorder(categoryIds),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["categories"] });
      // THE BOARD IS THE POINT, not the category list: the order it renders in IS the order
      // auto-assign funds in, so a stale board would show one priority and apply another.
      qc.invalidateQueries({ queryKey: ["budgets"] });
    },
  });
}

export function useCreateCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.categories.create,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["categories"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      // The board too, for the same reason the update above gives: a category created WITH a
      // budget is an envelope the moment it exists, and `+ Envelope` makes exactly those. Without
      // this the new envelope was on the server and not on the screen until something else
      // happened to refetch.
      qc.invalidateQueries({ queryKey: ["budgets"] });
    },
  });
}

export function useDeleteCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.categories.delete,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["categories"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
    },
  });
}

export function useCategoryName(): (id: string, fallback: string) => string {
  const t = useT();
  return useCallback(
    (id: string, fallback: string): string => {
      const key = `categoryNames.${id}`;
      const result = t(key);
      return result === key ? fallback : result;
    },
    [t],
  );
}
