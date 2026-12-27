/**
 * What the last sync said about ONE account, split into the kind that picks the sentence and the
 * diagnostic that is quoted under it (#716).
 *
 * `SyncStatus.account_errors[id]` is written by the sync loop as `<kind>: <diagnostic>` —
 * `session_expired`, `incomplete_sync` (the account was rolled back, and the next run asks again),
 * `transactions_missing` (#1776: a gap, a page cap or rows the bank sent unreadably; the next run
 * starts at the latest booking and does not ask again), `provider_error`, `database_error`,
 * `unexpected_error`, `balance_unavailable` (#1399: the bank refused the balance, and the card
 * keeps the last one) — where the diagnostic is a developer's sentence (an error code, the
 * provider's text). The kind is the reader's; the diagnostic is shown as a quotation, never as the
 * headline (#646).
 */

/** @internal Test seam (#1560): the test holds every kind against its sentence. */
export const SYNC_FAILURE_KINDS = [
  "session_expired",
  "incomplete_sync",
  "transactions_missing",
  "provider_error",
  "database_error",
  "unexpected_error",
  "balance_unavailable",
] as const;

export type SyncFailureKind = (typeof SYNC_FAILURE_KINDS)[number];

export interface SyncFailure {
  kind: SyncFailureKind;
  /** The rest of the entry, or null when the entry was only its kind (`database_error`). */
  detail: string | null;
}

/** One literal per kind, so the key-usage gate can see each sentence is rendered. */
export const SYNC_FAILURE_SENTENCE: Record<SyncFailureKind, string> = {
  session_expired: "accountsPanel.syncFailure.session_expired",
  incomplete_sync: "accountsPanel.syncFailure.incomplete_sync",
  transactions_missing: "accountsPanel.syncFailure.transactions_missing",
  provider_error: "accountsPanel.syncFailure.provider_error",
  database_error: "accountsPanel.syncFailure.database_error",
  unexpected_error: "accountsPanel.syncFailure.unexpected_error",
  balance_unavailable: "accountsPanel.syncFailure.balance_unavailable",
};

export function syncFailure(entry: string | null | undefined): SyncFailure | null {
  if (!entry) return null;
  const colon = entry.indexOf(":");
  const head = (colon === -1 ? entry : entry.slice(0, colon)).trim();
  const rest = colon === -1 ? "" : entry.slice(colon + 1).trim();
  const kind = (SYNC_FAILURE_KINDS as readonly string[]).includes(head)
    ? (head as SyncFailureKind)
    : "unexpected_error";
  const detail = kind === head ? rest : entry.trim();
  return { kind, detail: detail || null };
}
