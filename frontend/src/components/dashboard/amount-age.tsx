"use client";

import { AlertTriangle } from "lucide-react";

import { amountAge } from "@/lib/freshness";
import { useT } from "@/lib/i18n/context";
import type { AccountRead } from "@/lib/types";
import { formatRelativeTime } from "@/lib/utils";

/** "updated 2 hours ago" beside Safe to spend: the age of the oldest linked account in the figure.
 *  Nothing when an account is behind, because then `AmountBehind` says it in full. */
export function AmountUpdated({ accounts }: { accounts: AccountRead[] | undefined }) {
  const t = useT();
  const { oldest, behind } = amountAge(accounts ?? []);
  const when = formatRelativeTime(oldest);
  return when && behind.length === 0 ? <>{t("header.updatedWhen", { when })}</> : null;
}

/** The warning under the figure while a bank behind it has not been read for days: the money spent
 *  since is not in it, so it may promise more than there is. On a resting card too. */
export function AmountBehind({ accounts }: { accounts: AccountRead[] | undefined }) {
  const t = useT();
  const { oldest, behind } = amountAge(accounts ?? []);
  const [first] = behind;
  const when = formatRelativeTime(oldest);
  if (!first || !when) return null;
  return (
    <p className="flex items-start gap-[6px] text-[11.5px] leading-[1.45] text-text-secondary">
      <AlertTriangle size={12} className="mt-[2px] flex-none text-warn" aria-hidden="true" />
      <span className="min-w-0">
        {behind.length === 1
          ? t("safeToSpend.behindOne", { name: first.name, when })
          : t("safeToSpend.behindMany", { count: behind.length, when })}
      </span>
    </p>
  );
}
