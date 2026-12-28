import { countsToday } from "./account-counts";
import { instantIsoDate } from "./dates";
import type { AccountRead } from "./types";
import { daysUntil, utcStamp } from "./utils";

/**
 * HOW OLD A SYNC IS — ONE DEFINITION, because two screens answered this differently about the
 * same account.
 *
 * The accounts panel showed "● bijgewerkt 12 jun" with a green dot while the bank-connections
 * table showed "⚠ 64 dgn terug" for that very row. Both read the same field; what differed was
 * the RULE laid over it — one screen treated "has ever synced" as fresh and the other counted
 * days. A colour that does not follow the number is decoration, and a threshold that lives in two
 * places drifts the moment one of them is edited.
 *
 * So the threshold is here, once, and both surfaces read the same answer from it. Three days,
 * because two is noise: a bank that posts on working days is a day behind every weekend.
 */
const SYNC_BEHIND_DAYS = 3;

export type SyncAge = {
  /** Whole days since the stamp; null when there is no stamp at all. */
  days: number | null;
  /** True when the sync is old enough to be worth saying so. */
  behind: boolean;
};

export function syncAge(iso: string | null | undefined): SyncAge {
  if (!iso) return { days: null, behind: false };
  const days = Math.max(0, -daysUntil(iso));
  return { days, behind: days >= SYNC_BEHIND_DAYS };
}

/**
 * THE SECOND READING OF THE SAME STAMP (#416, the designer's ruling on the broker tile). For
 * savings, checking and the card, a manual account's `updated_at` is only a record of the last
 * edit — nothing moves the value but its owner, so age is not staleness. A value that MOVES
 * WITHOUT A TRANSACTION is different: there the stamp is the age of a claim, and an old claim
 * deserves the same triangle a stale sync gets.
 *
 * Thirty days beside the sync's three, deliberately far apart: "three days measures a machine
 * that promised to be daily; thirty measures a human who promised nothing." One constant, one
 * place — the same reason SYNC_BEHIND_DAYS lives here.
 */
const VALUE_STALE_DAYS = 30;

export type ValueAge = {
  /** Whole days since the stamp; null when there is no stamp at all. */
  days: number | null;
  /** True when the claim is old enough to be worth saying so. */
  stale: boolean;
};

export function valueAge(iso: string | null | undefined): ValueAge {
  if (!iso) return { days: null, stale: false };
  const days = Math.max(0, -daysUntil(iso.slice(0, 10)));
  return { days, stale: days >= VALUE_STALE_DAYS };
}

/**
 * HOW OLD SAFE TO SPEND IS: as old as the oldest of the linked accounts it is made of. Those are
 * the payment accounts of the buffer and the cards whose open balance is set aside; savings, broker
 * and debt accounts are in neither (`buffer._buffer_conditions`). An account kept by hand has no
 * sync to run behind. A linked account with no stamp never finished its first sync
 * (`sync_service` stamps an account once its rows are in): its balance can be here while its rows are
 * not, and the age of the others says nothing about it. A balance the bank did not renew at the last sync is as old as its own day.
 */
export function amountAge(accounts: AccountRead[]): {
  /** The oldest stamp among them; null when no linked account is in the figure. */
  oldest: string | null;
  /** The accounts old enough to say so, by the same three days as their own cards. */
  behind: AccountRead[];
  /** The accounts no sync has finished yet, so without an age. */
  unread: AccountRead[];
} {
  const linked = accounts.filter(
    (account) =>
      countsToday(account) &&
      !account.is_manual &&
      !["savings", "broker", "debt"].includes(account.manual_account_kind ?? ""),
  );
  const stamped = linked.flatMap((account) => {
    if (!account.last_synced) return [];
    const day = instantIsoDate(new Date(utcStamp(account.last_synced)));
    const asOf = account.balance_as_of;
    return [{ account, stamp: asOf && asOf < day ? asOf : account.last_synced }];
  });
  const sorted = [...stamped].sort((a, b) => (a.stamp < b.stamp ? -1 : 1));
  return {
    oldest: sorted[0]?.stamp ?? null,
    behind: sorted.filter((s) => syncAge(s.stamp).behind).map((s) => s.account),
    unread: linked.filter((account) => !account.last_synced),
  };
}
