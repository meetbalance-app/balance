"use client";

import { useState } from "react";
import { ArrowLeftRight, Link2 } from "lucide-react";

import { useLinkTransferPartner, useTransferCandidates } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import type { AccountRead, TransactionRead } from "@/lib/types";
import { cn, formatDate, formatEur } from "@/lib/utils";

/**
 * THE OTHER LEG, NAMED BY THE READER (#1075). The matcher pairs the obvious transfers on its own
 * and misses one a month — a date past its window, a counterparty text it does not know — and
 * the row's detail could then say "Internal transfer · Yes" and nothing about which row on the
 * other account was the other half. This strip says where the other leg lives when it is known,
 * and under it one action opens the rows that could be it: same amount the other way, another
 * account, within a fortnight, nearest date first. One press on a row pairs the two; the same
 * strip then names the partner's account. Undoing is the flag button in the table, which frees
 * both legs (#1019).
 */
export function TransferPartner({
  transaction,
  accounts,
}: {
  transaction: TransactionRead;
  accounts: AccountRead[];
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const { data: candidates, isLoading } = useTransferCandidates(transaction.id, open);
  const { mutate, isPending } = useLinkTransferPartner();
  const isTransfer = transaction.is_internal_transfer || transaction.category_id === "cat_internal";
  const accountName = (id: string | null | undefined) =>
    accounts.find((a) => a.id === id)?.name ?? t("common.unknown");
  const partnerAccount = transaction.matched_transfer_account_id
    ? accountName(transaction.matched_transfer_account_id)
    : null;
  if (transaction.duplicate_of_id) return null;

  return (
    <div className="mb-3 flex flex-col gap-2" data-testid="transfer-partner">
      {isTransfer && (
        <div className="flex items-center justify-between gap-2 rounded-input border border-transfer/25 bg-transfer-soft/50 px-3 py-2.5">
          <span className="text-xs font-medium text-transfer">
            {t("transactions.detailIsInternalTransfer")}
          </span>
          <span
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-transfer"
            data-testid="transfer-partner-account"
          >
            <ArrowLeftRight size={13} />
            {partnerAccount ?? t("common.yes")}
          </span>
        </div>
      )}
      {open ? (
        <div
          className="rounded-input border border-border bg-bg-elevated p-2"
          data-testid="transfer-candidates"
        >
          <p className="px-1 pb-1.5 text-[11.5px] text-text-muted">
            {t("transactions.transferPickWhat")}
          </p>
          {isLoading ? (
            <p className="px-1 text-[13px] text-text-muted">{t("common.loading")}</p>
          ) : candidates && candidates.length > 0 ? (
            <ul className="flex flex-col gap-0.5">
              {candidates.map((candidate) => (
                <li key={candidate.id}>
                  <button
                    type="button"
                    disabled={isPending}
                    onClick={() =>
                      mutate(
                        { id: transaction.id, partnerId: candidate.id },
                        { onSuccess: () => setOpen(false) },
                      )
                    }
                    className={cn(
                      "flex w-full items-center justify-between gap-2 rounded-input px-2 py-1.5 text-left transition-colors hover:bg-bg-tint",
                      isPending && "opacity-60",
                    )}
                    data-testid="transfer-candidate"
                  >
                    <span className="flex min-w-0 flex-col">
                      <span className="truncate text-[13px] text-text-primary">
                        {accountName(candidate.account_id)}
                      </span>
                      <span className="truncate text-[11.5px] text-text-muted">
                        {formatDate(candidate.booking_date)}
                        {candidate.counterparty_name || candidate.description
                          ? ` · ${candidate.counterparty_name ?? candidate.description}`
                          : ""}
                      </span>
                    </span>
                    {/* A candidate is the other leg's own figure, so it keeps its own sign — the
                        thing the reader matches on. */}
                    <span className="num shrink-0 text-[13px] text-text-primary">
                      {formatEur(candidate.amount, "row", candidate.currency)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="px-1 text-[13px] text-text-muted">{t("transactions.transferPickNone")}</p>
          )}
          <button
            type="button"
            className="btn-ghost mt-1"
            onClick={() => setOpen(false)}
            data-testid="transfer-pick-close"
          >
            {t("common.cancel")}
          </button>
        </div>
      ) : (
        <button
          type="button"
          className="btn-ghost self-start"
          onClick={() => setOpen(true)}
          data-testid="transfer-pick-open"
        >
          <Link2 size={13} />
          {transaction.matched_transfer_id
            ? t("transactions.transferPickChange")
            : t("transactions.transferPickOpen")}
        </button>
      )}
    </div>
  );
}
