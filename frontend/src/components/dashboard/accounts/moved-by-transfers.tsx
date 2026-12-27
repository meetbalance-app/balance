"use client";

import { useAccountMovements } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import type { AccountRead } from "@/lib/types";
import { cn, formatDate, formatEur } from "@/lib/utils";

/**
 * WHICH transfers moved a hand-kept account since the stand the reader stated (#1196).
 *
 * The card says "moved by a transfer" (#1185) and the line under it says what the pass follows
 * and what it cannot see — but not which transfers: on 15 September 2026 fourteen arrived after
 * two weeks without bank data and the owner could only see them with a database query, and only
 * then lay the app beside the bank. This block is that list, in the drawer beside `WhyItMoved`
 * (which answers the same question for an account that has transactions of its own; a pot has
 * none — its movement is booked on the linked account it came from).
 *
 * MOUNTS ONLY FOR A HAND-KEPT ACCOUNT THE PASS HAS MOVED (`balance_source: "transfers"`), and
 * inside the drawer, so the query fires when a reader opens one card. The amount carries the
 * sign: a transfer can go either way, and the server sends it in the pot's own terms.
 */
export function MovedByTransfers({ account }: { account: AccountRead }) {
  const t = useT();
  const relevant = Boolean(account.is_manual) && account.balance_source === "transfers";
  const { data, isLoading } = useAccountMovements(account.id, relevant);

  if (!relevant || isLoading || !data) return null;

  const since = formatDate((account.balance_as_of ?? account.created_at).slice(0, 10));

  return (
    <div className="flex flex-col gap-[6px]">
      <p className="label-group">{t("accountsPanel.movedByTransfersTitle", { since })}</p>
      {data.length === 0 ? (
        <p className="text-[11.5px] text-text-muted">
          {t("accountsPanel.movedByTransfersNone", { since })}
        </p>
      ) : (
        <ul className="flex flex-col gap-[4px]">
          {data.map((row) => (
            <li key={row.transaction_id} className="flex items-baseline justify-between gap-3">
              <span className="min-w-0 truncate text-[11.5px] text-text-secondary">
                <span className="text-text-muted">{formatDate(row.date)}</span>
                {" · "}
                {row.source_account_name
                  ? t("accountsPanel.movedByTransfersFrom", { account: row.source_account_name })
                  : (row.description ?? "—")}
              </span>
              <span
                className={cn(
                  "num tabular flex-none text-[11.5px]",
                  row.amount > 0
                    ? "text-income"
                    : row.amount < 0
                      ? "text-expense"
                      : "text-text-primary",
                )}
              >
                {formatEur(row.amount, "row", row.currency)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
