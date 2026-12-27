import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "@/lib/api";
import type {
  BalanceCorrectionFilter,
  DateOrder,
  TransactionFilter,
  TransactionRead,
  TransactionSubscriptionProfileUpsert,
} from "@/lib/types";

/** `enabled` is off only while the list shows balance corrections, which are not bookings (#1077). */
export function useTransactions(filter: TransactionFilter, enabled = true) {
  return useQuery({
    queryKey: ["transactions", filter],
    queryFn: () => api.transactions.list(filter),
    enabled,
  });
}

/**
 * Count, counterparties and the absolute EUR total over a WHOLE selection.
 *
 * The phone's transaction list opens with totals at a scale the list cannot show, and they come
 * from here rather than from its rows — and none of the three is a length: the paged query behind the
 * screen stops after twelve pages of a thousand, and a tally taken from its rows would report a
 * believable number that is too low, without an error to say so.
 */
export function useTransactionSummary(filter: TransactionFilter, enabled = true, sides = false) {
  return useQuery({
    queryKey: sides
      ? ["transactions", "summary", filter, "sides"]
      : ["transactions", "summary", filter],
    enabled,
    staleTime: 30_000,
    queryFn: () => api.transactions.summary(filter, sides),
  });
}

/** The tags the rows carry, with how many carry each (#1077, F43) — asked when the filter opens. */
export function useTransactionTags(enabled: boolean) {
  return useQuery({
    queryKey: ["transactions", "tags"],
    enabled,
    queryFn: () => api.transactions.tags(),
  });
}

/** The balance corrections under a filter — the list's fourth kind, not bookings (#1077, F44). */
export function useBalanceCorrections(filter: BalanceCorrectionFilter, enabled: boolean) {
  return useQuery({
    queryKey: ["transactions", "balance-corrections", filter],
    enabled,
    queryFn: () => api.transactions.balanceCorrections(filter),
  });
}

/**
 * WHAT THE COMMAND PALETTE FINDS AMONG THE TRANSACTIONS (#1077, F20), in her words of 20 September
 * 2026: "het palet vindt transacties op tegenpartij en bedrag".
 *
 * Everything typed goes to the search the list itself uses (#1161), over all time and with
 * transfers included, so the rows offered are the ones the list finds for the same query. Twenty
 * are asked for because the palette also offers the counterparties those rows carry; it shows
 * five rows.
 *
 * One rule for every search box (#1557): the server reads a figure as an amount, in or out within
 * half a cent, and as the start of one, so "45" offers the row of 45,67 before its cents are
 * typed. The palette used to ask for the exact amount itself, and "45" found 45,00 alone.
 *
 * AND AN ORDER OF ITS OWN (#1557, her answer of 26 September 2026): when what was typed is a
 * figure, the rows of that amount, and of the amounts it starts, come before the rest, each newest
 * first. By date alone 45,67 fell out of the five behind newer rows with "45" in their text. The
 * server decides what a figure is and answers any other search newest first; the list keeps its
 * own order, the date, with best match as a choice.
 */
export function usePaletteTransactions(query: string) {
  const q = query.trim();
  return useQuery({
    queryKey: ["transactions", "palette", q],
    enabled: q.length >= 2,
    staleTime: 30_000,
    queryFn: async (): Promise<TransactionRead[]> => {
      const base: TransactionFilter = {
        exclude_internal: false,
        sort_by: "amount_first",
        page: 1,
      };
      return (await api.transactions.list({ ...base, search: q, page_size: 20 })).items;
    },
  });
}

/**
 * The phone list's pages: page N of a FIXED size, appended, the loaded pages kept (#795).
 *
 * The screen used to ask for page 1 with a page size equal to everything on screen plus fifty,
 * so every tap re-downloaded the rows already shown and the server's 1,000-row ceiling was a
 * wall. Pages of the phone's size, and no cap on how many: reaching row 8,000 costs 160 requests
 * of 50 rows and no request larger than one page. The pages are handed back whole because the
 * screen needs two things from them — `total` from the first page, for the pill, and the items
 * flattened, for the list.
 */
export function useTransactionPages(filter: TransactionFilter, pageSize = 50) {
  return useInfiniteQuery({
    queryKey: ["transactions", "pages", filter, pageSize],
    initialPageParam: 1,
    queryFn: ({ pageParam }) =>
      api.transactions.list({ ...filter, page: Number(pageParam), page_size: pageSize }),
    getNextPageParam: (lastPage, allPages) => {
      const nextPage = allPages.length + 1;
      return nextPage <= lastPage.pages ? nextPage : undefined;
    },
  });
}

export function useTransactionSuggestions(query: string) {
  return useQuery({
    queryKey: ["transactions", "suggest", query],
    queryFn: () => api.transactions.suggest(query),
    enabled: query.trim().length >= 2,
    staleTime: 30_000,
  });
}

export function useCategorySuggest(
  counterparty_iban: string | null | undefined,
  counterparty_name: string | null | undefined,
  enabled = false,
  /* THE AMOUNT, so a proposal cannot contradict the money it is about. Both callers had it in
     hand and both threw it away; the endpoint drops an income category for a payment out. Part of
     the key, because two rows of the same counterparty in opposite directions are two questions. */
  amount?: number | null,
) {
  return useQuery({
    queryKey: ["categories", "suggest", counterparty_iban, counterparty_name, amount ?? null],
    queryFn: () => api.categories.suggest({ counterparty_iban, counterparty_name, amount }),
    enabled: enabled && !!(counterparty_iban || counterparty_name),
    staleTime: 120_000,
  });
}

/**
 * Deleting a row the reader typed (#1065). The balance the entry moved comes back, so everything
 * that reads balances refetches with the list — the same set the patch invalidates, plus accounts.
 */
export function useDeleteManualTransaction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.transactions.deleteManual(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["budgets"] });
    },
  });
}

export function usePatchTransaction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      body,
    }: {
      id: string;
      body: Parameters<typeof api.transactions.patch>[1];
    }) => api.transactions.patch(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["transactions"] });
      // A re-typed amount or a moved row moves an account balance too (#1066).
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["categories"] });
      // PUTTING A TRANSACTION IN AN ENVELOPE IS A CHANGE TO THE BOARD, and this did not say so.
      // Spend is folded per category-month, so the envelope's Spent, its Available, the four
      // gauges and Ready to assign all move the moment a category is set -- and none of them
      // refetched. The Budgets screen's inbox is the first surface where the two are side by side,
      // so the stale figure would have been on screen next to the row that changed it.
      qc.invalidateQueries({ queryKey: ["budgets"] });
    },
  });
}

/** Tags added to and taken off every ticked row at once (#1071). */
export function useBulkTags() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ ids, add, remove }: { ids: string[]; add: string[]; remove: string[] }) =>
      api.transactions.bulkTags(ids, add, remove),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["transactions"] });
    },
  });
}

export function useBulkCategorize() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      ids,
      categoryId,
      remember,
      fileWhole,
    }: {
      ids: string[];
      categoryId: string;
      /** Whether the counterparty remembers it. Never defaulted: the question screen sends true,
       *  the selection bar false (#1313), and an exception may not become a rule by omission. */
      remember: boolean;
      /** A split row is filed whole, its parts dropped (#2825, TXN-14): the selection bar only. */
      fileWhole?: boolean;
    }) => api.transactions.bulkCategorize(ids, categoryId, remember, fileWhole),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["categories"] });
      // The envelope board folds a category's branch; the Budgets card reads it (#1255).
      qc.invalidateQueries({ queryKey: ["budgets"] });
    },
  });
}

/** The rows that could be this row's other leg (#1075); asked for only when the picker is open. */
export function useTransferCandidates(transactionId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["transactions", "transfer-candidates", transactionId],
    queryFn: () => api.transactions.transferCandidates(transactionId),
    enabled: enabled && !!transactionId,
    staleTime: 30_000,
  });
}

/** The pick (#1075): the same board moves as a flag raised by PATCH, so the same keys refetch. */
export function useLinkTransferPartner() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, partnerId }: { id: string; partnerId: string }) =>
      api.transactions.linkTransferPartner(id, partnerId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["categories"] });
      qc.invalidateQueries({ queryKey: ["budgets"] });
    },
  });
}

/** A whole import undone (#1041): the same board moves as hiding rows one by one. */
export function useUndoImportRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (runId: string) => api.transactions.undoImportRun(runId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["budgets"] });
    },
  });
}

/**
 * ONE ROW HIDDEN, AND BROUGHT BACK (#1234). The same keys a merge touches: the row leaves every
 * list and figure, a cash row moves its jar's balance, the duplicates dialog's restore list gains it.
 */
export function useHideTransaction() {
  const qc = useQueryClient();
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["transactions"] });
    qc.invalidateQueries({ queryKey: ["accounts"] });
    qc.invalidateQueries({ queryKey: ["dashboard"] });
    qc.invalidateQueries({ queryKey: ["budgets"] });
  };
  const hide = useMutation({
    mutationFn: (id: string) => api.transactions.hide(id),
    onSuccess: invalidate,
  });
  const restore = useMutation({
    mutationFn: (id: string) => api.transactions.unmergeDuplicates([id]),
    onSuccess: invalidate,
  });
  return { hide, restore };
}

export function useTransactionSubscriptionProfile(transactionId: string, enabled = true) {
  return useQuery({
    queryKey: ["transactions", "subscription-profile", transactionId],
    queryFn: () => api.transactions.getSubscriptionProfile(transactionId),
    enabled: enabled && !!transactionId,
    staleTime: 30_000,
  });
}

export function useUpsertTransactionSubscriptionProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: TransactionSubscriptionProfileUpsert }) =>
      api.transactions.upsertSubscriptionProfile(id, body),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ["transactions", "subscription-profile", vars.id] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["dashboard", "recurring"] });
    },
  });
}

export function useDeleteTransactionSubscriptionProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id }: { id: string }) => api.transactions.deleteSubscriptionProfile(id),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ["transactions", "subscription-profile", vars.id] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["dashboard", "recurring"] });
    },
  });
}

export function useTransactionsDateRange() {
  return useQuery({
    queryKey: ["transactions", "date-range"],
    queryFn: api.transactions.dateRange,
    staleTime: 5 * 60_000,
  });
}

/**
 * Where a city is, from Balance's own table (#1312). Nothing is looked up outside: a city the
 * table does not know answers 404, and that IS AN ANSWER, NOT AN ERROR — the map draws it as
 * "not known yet", so it arrives as `null` rather than as a failed query that would retry.
 */
export function useCityCoordinates(city: string | null | undefined, enabled = true) {
  const query = city?.trim() ?? "";
  return useQuery({
    queryKey: ["transactions", "city-coordinates", query],
    queryFn: async () => {
      try {
        return await api.transactions.cityCoordinates(query);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    enabled: enabled && query.length >= 2,
    staleTime: 24 * 60 * 60 * 1000,
  });
}

export function useDuplicateSuspects(enabled = true) {
  return useQuery({
    queryKey: ["transactions", "duplicate-suspects"],
    queryFn: api.transactions.duplicateSuspects,
    enabled,
    staleTime: 15 * 60_000, // 15 min — heavy self-join query, only changes after sync
    gcTime: 30 * 60_000,
  });
}

/** How many rows are hidden, all of them: the tally the duplicates dialog's Hidden tab shows, read
 *  off one row of that list (#2054). Under the dialog's key, so its put-back refreshes it too. */
export function useHiddenCount(enabled = true) {
  return useQuery({
    queryKey: ["transactions", "merged-only", "count"],
    // A hidden transfer counts: the list leaves transfers out unless told not to.
    queryFn: async () =>
      (await api.transactions.list({ merged_only: true, exclude_internal: false, page_size: 1 }))
        .total,
    enabled,
  });
}

/** The stored count of rows a statement imported twice left behind (#847). While the background
 *  scan has not finished (`measured` false) the query asks again every few seconds; once it has,
 *  the figure only moves after an import, a merge, an unmerge or a repair, and those invalidate. */
export function useDoubleImportStatus(enabled = true) {
  return useQuery({
    queryKey: ["duplicate-import", "status"],
    queryFn: api.duplicateImport.status,
    enabled,
    refetchInterval: (query) => (query.state.data && !query.state.data.measured ? 3_000 : false),
    staleTime: 60_000,
  });
}

export function useBankImportPreflight() {
  return useMutation({
    mutationFn: ({
      file,
      targetAccountId,
      dateOrder,
    }: {
      file: File;
      targetAccountId?: string;
      dateOrder?: DateOrder;
    }) => api.transactions.bankPreflight(file, targetAccountId, dateOrder),
  });
}

/** The import as a task on the server (#1541): every reviewed file at once, answered at once. The
 *  ledger's screens are asked again when the task's files land, from the activity row's poll
 *  (`queries/activity.ts`), so that happens whether or not the dialog is still open. */
export function useStartImport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.transactions.startImport,
    onSuccess: () => {
      // The dialog follows the task and the activity row shows it from the first frame, not a
      // poll interval later.
      void qc.invalidateQueries({ queryKey: ["tasks"] });
      void qc.invalidateQueries({ queryKey: ["activity-recent"] });
    },
  });
}

export function useCreateManualTransaction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.transactions.createManual,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["budgets"] });
    },
  });
}

export function useTransactionAttachments(id: string, enabled = true) {
  return useQuery({
    queryKey: ["transactions", "attachments", id],
    queryFn: () => api.transactions.listAttachments(id),
    enabled,
  });
}

export function useAttachmentInbox(
  status: "all" | "processing" | "matched" | "unmatched" | "ocr_failed" = "all",
  limit = 100,
  enabled = true,
) {
  return useQuery({
    queryKey: ["attachments", "inbox", status, limit],
    queryFn: () =>
      api.transactions.listAttachmentInbox({
        status: status === "all" ? undefined : status,
        limit,
      }),
    enabled,
    staleTime: 30_000,
  });
}

export function useUploadReceipt() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ file, transactionId }: { file: File; transactionId?: string }) =>
      api.transactions.uploadReceipt(file, transactionId),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: ["attachments", "inbox"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
      if (vars.transactionId) {
        qc.invalidateQueries({ queryKey: ["transactions", "attachments", vars.transactionId] });
      }
    },
  });
}

export function useUploadAttachment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, file }: { id: string; file: File }) =>
      api.transactions.uploadAttachment(id, file),
    onSuccess: (_data, { id }: { id: string; file: File }) => {
      qc.invalidateQueries({ queryKey: ["transactions", "attachments", id] });
      qc.invalidateQueries({ queryKey: ["attachments", "inbox"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
    },
  });
}

export function useLinkAttachment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      attachmentId,
      transactionId,
    }: {
      attachmentId: number;
      transactionId: string;
    }) => api.transactions.linkAttachment(attachmentId, { transaction_id: transactionId }),
    onSuccess: (data, vars) => {
      qc.invalidateQueries({ queryKey: ["attachments", "inbox"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["transactions", "attachments", vars.transactionId] });
      if (data.transaction_id && data.transaction_id !== vars.transactionId) {
        qc.invalidateQueries({ queryKey: ["transactions", "attachments", data.transaction_id] });
      }
    },
  });
}

export function useUnlinkAttachment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ attachmentId }: { attachmentId: number }) =>
      api.transactions.unlinkAttachment(attachmentId),
    onSuccess: (data) => {
      qc.invalidateQueries({ queryKey: ["attachments", "inbox"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
      if (data.transaction_id) {
        qc.invalidateQueries({ queryKey: ["transactions", "attachments", data.transaction_id] });
      }
    },
  });
}

export function useRerunAttachmentOcr() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ attachmentId }: { attachmentId: number }) =>
      api.transactions.rerunAttachmentOcr(attachmentId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["attachments", "inbox"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
    },
  });
}

export function useDeleteAttachment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, attachmentId }: { id: string; attachmentId: number }) =>
      api.transactions.deleteAttachment(id, attachmentId),
    onSuccess: (_data, { id }: { id: string; attachmentId: number }) => {
      qc.invalidateQueries({ queryKey: ["transactions", "attachments", id] });
      qc.invalidateQueries({ queryKey: ["attachments", "inbox"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
    },
  });
}

export function useDeleteAttachmentById() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ attachmentId }: { attachmentId: number }) =>
      api.transactions.deleteAttachmentById(attachmentId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["attachments", "inbox"] });
      qc.invalidateQueries({ queryKey: ["transactions"] });
    },
  });
}
