"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api";
import type { ActivityRecent } from "@/lib/types";

/** What an imported file changes: the screens that read the ledger. */
const LEDGER_KEYS = ["transactions", "dashboard", "accounts", "categories", "budgets"];

/**
 * What runs now, and what finished or failed in the last day (#1454) — the activity row's list.
 *
 * Asked again every two seconds while something runs and every thirty while nothing does, so a
 * scheduled re-sort or retrain still shows up on its own. A start from this app — a sync, a
 * re-sort, an import — invalidates the key, so the first frame of a job is not half a minute late.
 *
 * An answer without the two lists reads as nothing running and nothing finished (#1786): the
 * interval below and the row both read them, and the row is on every page.
 *
 * AN IMPORT IS A TASK ON THE SERVER (#1541), and its dialog may be closed long before its files
 * land. So the ledger's screens are asked again here, in the one query every screen shares, when
 * an answer carries a file imported since the answer before it: once per file, as the dialog's
 * own request per file used to do, and whether or not the dialog is still open.
 */
export function useRecentActivity() {
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["activity-recent"],
    queryFn: async (): Promise<ActivityRecent> => {
      const before = qc.getQueryData<ActivityRecent>(["activity-recent"]);
      const answer: Partial<ActivityRecent> | null = await api.activity.recent();
      const now: ActivityRecent = {
        running: Array.isArray(answer?.running) ? answer.running : [],
        finished: Array.isArray(answer?.finished) ? answer.finished : [],
      };
      const landed =
        before !== undefined &&
        now.finished.some(
          (o) => o.kind === "import" && !o.failed && !before.finished.some((p) => p.id === o.id),
        );
      if (landed) {
        for (const key of LEDGER_KEYS) void qc.invalidateQueries({ queryKey: [key] });
      }
      return now;
    },
    refetchInterval: (query) => ((query.state.data?.running.length ?? 0) > 0 ? 2_000 : 30_000),
    /* ASKED AGAIN ON EVERY MOUNT. The cache is kept in localStorage and a reload paints from it; with
       the app's minute of freshness, a list saved a moment before a reload stood for up to thirty
       seconds after it — without the import that failed in between (#1541). */
    staleTime: 0,
  });
}
