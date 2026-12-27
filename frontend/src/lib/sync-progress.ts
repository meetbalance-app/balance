import type { SyncStatus } from "@/lib/types";

/** The phases `sync_all_accounts` reports while it runs, in the order it runs them. */
export const PHASES = new Set([
  "session",
  "accounts",
  "transactions",
  "snapshot",
  "matching",
  "categorization",
]);

type T = (key: string, vars?: Record<string, string | number>) => string;

/**
 * What a running sync is doing, in the reader's language (#1187).
 *
 * The backend measures its own progress — phase, the account it is on, how many transactions so
 * far — and until now the header put that only in a `title` tooltip, which a phone never shows.
 * The phase word comes from `header.syncPhase.*`; `progress_message` is the backend's English
 * and is deliberately not shown. Two shapes: the FULL line for a row that has a second line
 * (the phone's sheet), and the COMPACT one for the desktop menu row's meta slot, which is a
 * 252px menu and gives the account name over the phase word once there is one.
 *
 * Empty while nothing runs, so a caller can `||` it with whatever it showed before.
 */
export function syncProgressLine(
  status: Partial<SyncStatus> | null | undefined,
  t: T,
  shape: "full" | "compact" = "full",
): string {
  if (!status?.is_syncing) return "";
  const phase =
    status.phase && PHASES.has(status.phase) ? t(`header.syncPhase.${status.phase}`) : "";
  const account = status.current_account_name?.trim() || "";
  const count =
    typeof status.transactions_synced === "number" && status.transactions_synced > 0
      ? t("header.transactionsCount", { count: status.transactions_synced })
      : "";
  const parts = shape === "compact" ? [account || phase, count] : [phase, account, count];
  return parts.filter(Boolean).join(" · ");
}
