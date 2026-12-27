import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { QuestionsOverview } from "@/lib/types";

/** While a retry runs on the server, the preview is read again this often (#1383).
 *  @internal Test seam (#1560): the test pins the interval. */
export const RETRY_POLL_MS = 5_000;

/** The poll for a retry: on while a failure still stands, off once it is gone.
 *  @internal Test seam (#1560): tested without a query client. */
export function retryPollInterval(pollWhileFailing: boolean, failure: string | null | undefined) {
  return pollWhileFailing && failure ? RETRY_POLL_MS : false;
}

/** The lines the opt-in category proposals would send (#1310), exactly — asks the server only.
 * `pollWhileFailing` is for a retry still running on the server: the preview is read again while it
 * carries a failure, and no longer once the failure is gone (#1383). */
export function useProposalsPreview(enabled = true, pollWhileFailing = false) {
  return useQuery({
    queryKey: ["questions", "proposals", "preview"],
    queryFn: api.questions.proposalsPreview,
    enabled,
    staleTime: 60_000,
    refetchInterval: (query) => retryPollInterval(pollWhileFailing, query.state.data?.failure),
  });
}

/** Ask about the pending counterparties now instead of tonight. The preview is read again after:
 * it carries the last run's failure, the line under the Filing switch (#1383). */
export function useRunProposals() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.questions.runProposals,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["questions", "proposals", "preview"] }),
  });
}

/** The question screen: the share now, the round, and every open question, ranked. */
export function useQuestions(enabled = true) {
  return useQuery({
    queryKey: ["questions", "overview"],
    queryFn: api.questions.overview,
    enabled,
  });
}

/** What the questions pill in the month row draws from: begin, resume, done — or none. */
export function useQuestionsStrip(enabled = true) {
  return useQuery({
    queryKey: ["questions", "strip"],
    queryFn: api.questions.strip,
    enabled,
    staleTime: 60_000,
  });
}

function useQuestionsMutation<TArgs, TResult>(fn: (args: TArgs) => Promise<TResult>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["questions"] }),
  });
}

export function useStartRound() {
  return useQuestionsMutation(() => api.questions.startRound());
}

/** A finished round was noticed. The pill has no closing line, so the caller refetches the strip
 *  itself once the server has let the round go. */
export function useStripSeen() {
  return useMutation({ mutationFn: () => api.questions.stripSeen() });
}

export function useCloseQuestion() {
  return useQuestionsMutation(
    ({
      id,
      kind,
    }: {
      id: string;
      kind: "dont_know" | "no_trip" | "labelled" | "no_card_payment";
    }) => api.questions.close(id, kind),
  );
}

export function useReopenQuestion() {
  return useQuestionsMutation((id: string) => api.questions.reopen(id));
}

// The bulk route takes at most this many ids per call (`_RESET_MAX_IDS`); one question can cover
// more than that on a long ledger, so an answer goes in slices.
const BULK_SLICE = 5000;

/** One answer: the question's id takes it off the list, its rows are what the category files. */
interface Answer {
  id: string;
  rowIds: string[];
  categoryId: string;
}

const OVERVIEW = ["questions", "overview"];
const ANSWERING = ["questions", "answer"];

/** One answer files every row of the counterparty through the existing bulk path, with the memory
 *  learning it — so the next row of that party is filed without asking.
 *
 *  THE NEXT QUESTION DOES NOT WAIT FOR IT (#1525). The bulk route took 0.2 to 42 s on production,
 *  and the next question came only after it and 28 refetches, with the answered one's buttons on
 *  again meanwhile. Now the answered question leaves the list at once, counted in the round the
 *  way the server counts it: answered once it is gone, finished with the last. Afterwards only the
 *  questions, the rows and the category figures are read again; the dashboard's figures go stale
 *  without a request and are read again when it next mounts. */
export function useAnswerQuestion() {
  const qc = useQueryClient();
  return useMutation({
    mutationKey: ANSWERING,
    mutationFn: async ({ rowIds, categoryId }: Answer) => {
      for (let i = 0; i < rowIds.length; i += BULK_SLICE) {
        await api.transactions.bulkCategorize(rowIds.slice(i, i + BULK_SLICE), categoryId, true);
      }
    },
    onMutate: async ({ id }) => {
      await qc.cancelQueries({ queryKey: OVERVIEW });
      const before = qc.getQueryData<QuestionsOverview>(OVERVIEW);
      if (!before?.questions.some((q) => q.id === id)) return before;
      const questions = before.questions.filter((q) => q.id !== id);
      // A single payment answered is one fewer on the counter at once, not after the next read.
      const single = before.questions.some((q) => q.id === id && q.rows < 2);
      let round = before.round;
      if (round?.ids.includes(id)) {
        const answered = round.answered + 1;
        round = { ...round, answered, finished: answered >= round.size };
      }
      qc.setQueryData<QuestionsOverview>(OVERVIEW, {
        ...before,
        questions,
        round,
        remaining_single: single
          ? Math.max(0, before.remaining_single - 1)
          : before.remaining_single,
      });
      return before;
    },
    // Put back only while no other answer is on its way; otherwise the last one's read does it.
    onError: (_error, _answer, before) => {
      if (before && qc.isMutating({ mutationKey: ANSWERING }) === 1) {
        qc.setQueryData(OVERVIEW, before);
      }
    },
    onSettled: () => {
      // The last answer back reads for all of them: a read while another is on its way would put
      // that question back on screen, to be answered twice.
      if (qc.isMutating({ mutationKey: ANSWERING }) > 1) return;
      void qc.invalidateQueries({ queryKey: ["dashboard"], refetchType: "none" });
      void qc.invalidateQueries({ queryKey: ["questions"] });
      void qc.invalidateQueries({ queryKey: ["transactions"] });
      // A filed row moves an envelope's Spent and a category's figures (#1358): the budget board
      // and the category lists read it too, and kept the old figures until their own refresh.
      void qc.invalidateQueries({ queryKey: ["budgets"] });
      void qc.invalidateQueries({ queryKey: ["categories"] });
    },
  });
}

/** "Yes" to a card repayment (#1843): the two rows linked through the manual link, the same write
 *  as a pick in the transaction's own dialog. Read again as after an answer (#1525): the
 *  questions, the rows, the categories and the budgets; the dashboard goes stale without a request. */
export function useLinkCardPayment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ debitId, creditId }: { debitId: string; creditId: string }) =>
      api.transactions.linkTransferPartner(debitId, creditId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["dashboard"], refetchType: "none" });
      for (const key of ["questions", "transactions", "categories", "budgets"]) {
        void qc.invalidateQueries({ queryKey: [key] });
      }
    },
  });
}

/** A trip is a label, never a category: the rows get the tag and keep their categories. */
export function useLabelTrip() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, rowIds, label }: { id: string; rowIds: string[]; label: string }) => {
      await api.transactions.bulkTags(rowIds, [label], []);
      await api.questions.close(id, "labelled");
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["questions"] });
      void qc.invalidateQueries({ queryKey: ["transactions"] });
    },
  });
}
