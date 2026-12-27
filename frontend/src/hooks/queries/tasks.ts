"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api";
import type { TaskRead } from "@/lib/types";

/**
 * The long jobs: start one, and watch it.
 *
 * WHY POLLING AND NOT A SOCKET. One reader, one process, one job at a time, and a job that runs for
 * minutes — a second-by-second poll of a dict is cheaper to build, cheaper to reason about and
 * cheaper to lose than a socket that has to survive a reconnect. The interval is only paid while
 * something is actually running; the rest of the time the query sleeps.
 */
/* NOT EXPORTED: `useTask` below is the shape every screen wants — one kind — and two
   exports of one query is what knip counts as dead weight. */
function useTasks(enabled: boolean): { tasks: TaskRead[]; running: boolean } {
  const query = useQuery({
    queryKey: ["tasks"],
    queryFn: api.sync.listTasks,
    enabled,
    /* A FUNCTION, NOT A NUMBER: the interval reads the answer it just got. While something runs it
       asks again in a second; when nothing does it stops asking altogether, which is what keeps an
       idle settings screen from talking to the server once a second for as long as it is open. */
    refetchInterval: (q) =>
      (q.state.data?.tasks ?? []).some((t) => t.status === "running") ? 1000 : false,
    staleTime: 0,
  });
  const tasks = query.data?.tasks ?? [];
  return { tasks, running: tasks.some((t) => t.status === "running") };
}

/** The one task of a kind, running or last finished — undefined when it has never run here.
 *  `enabled` false asks nothing and answers from what another reader of the list holds (#2673): the
 *  dashboard mounts two shut import dialogs, and each asked for the list on every first load. */
export function useTask(kind: TaskRead["kind"], enabled = true): TaskRead | undefined {
  return useTasks(enabled).tasks.find((t) => t.kind === kind);
}

export function useStartTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (kind: Exclude<TaskRead["kind"], "import">) => api.sync.startTask(kind),
    onSuccess: () => {
      // Start polling at once rather than a second from now: the first frame of a three-minute
      // job is the one the reader is looking at when they press the button.
      void qc.invalidateQueries({ queryKey: ["tasks"] });
      void qc.invalidateQueries({ queryKey: ["activity-recent"] });
    },
  });
}

/**
 * What a finished job changed, invalidated once — never on every poll.
 *
 * A recategorise rewrites categories across the whole ledger, so the dashboard, the transaction
 * list and the category tree are all stale afterwards. Refetching them on each poll would put a
 * full dashboard load beside a job that is already the heaviest thing on the box.
 */
export function useInvalidateAfterTask() {
  const qc = useQueryClient();
  return () => {
    /* The questions too (#1891): the screen and the pill cache one share apart, and a read taken
       while Start over had every row Uncategorised said 0.0% until a reload. The rules too: Start
       over removes the reader's and keeps or puts back the shipped ones (#1889). */
    for (const key of [
      "transactions",
      "dashboard",
      "categories",
      "accounts",
      "system",
      "questions",
      "rules",
    ]) {
      void qc.invalidateQueries({ queryKey: [key] });
    }
  };
}
