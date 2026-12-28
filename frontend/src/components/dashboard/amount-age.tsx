"use client";

import { AlertTriangle } from "lucide-react";

import { amountAge } from "@/lib/freshness";
import { useT } from "@/lib/i18n/context";
import type { AccountRead } from "@/lib/types";
import { formatRelativeTime } from "@/lib/utils";

/** "updated 2 hours ago" beside Safe to spend: the age of the oldest linked account in the figure.
 *  Nothing when an account is behind or was never read, because then `AmountBehind` says so. */
export function AmountUpdated({ accounts }: { accounts: AccountRead[] | undefined }) {
  const t = useT();
  const { oldest, behind, unread } = amountAge(accounts ?? []);
  const when = formatRelativeTime(oldest);
  return when && behind.length === 0 && unread.length === 0 ? (
    <>{t("header.updatedWhen", { when })}</>
  ) : null;
}

/** The warning under the figure while a bank behind it has not been read for days, or not at all: the
 *  money spent since is not in it, so it may promise more than there is. On a resting card too. */
export function AmountBehind({ accounts }: { accounts: AccountRead[] | undefined }) {
  const t = useT();
  const { oldest, behind, unread } = amountAge(accounts ?? []);
  const when = formatRelativeTime(oldest);
  const lines = [];
  if (behind[0] && when)
    lines.push(
      behind.length === 1
        ? t("safeToSpend.behindOne", { name: behind[0].name, when })
        : t("safeToSpend.behindMany", { count: behind.length, when }),
    );
  if (unread[0])
    lines.push(
      unread.length === 1
        ? t("safeToSpend.unreadOne", { name: unread[0].name })
        : t("safeToSpend.unreadMany", { count: unread.length }),
    );
  return lines.map((line) => (
    <p
      key={line}
      className="flex items-start gap-[6px] text-[11.5px] leading-[1.45] text-text-secondary"
    >
      <AlertTriangle size={12} className="mt-[2px] flex-none text-warn" aria-hidden="true" />
      {/* "19. Dez." closes a sentence with its own full stop. */}
      <span className="min-w-0">{line.replaceAll("..", ".")}</span>
    </p>
  ));
}
