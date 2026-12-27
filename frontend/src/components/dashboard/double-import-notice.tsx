"use client";

import { useState } from "react";
import { Files } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { Emphasised } from "@/components/ui/emphasised";
import { useUndoToast } from "@/components/ui/undo-toast";
import { useDoubleImportStatus } from "@/hooks/use-api";
import { api, isLoanInCredit } from "@/lib/api";
import { useT } from "@/lib/i18n/context";

interface Props {
  /** Every figure, listing and the suspects list change under a repair; the caller refreshes. */
  onChanged: () => Promise<void>;
}

/**
 * A statement imported twice, said at the top of the duplicates screen with the one button that
 * fixes it (#847). The count comes from the backend's stored scan — never measured on this
 * request — and is the number of rows a repair would HIDE, not the number of pairs: a ledger
 * whose only pairs sit in one insert moment (one statement listing a payment twice) is not a
 * re-import and gets no band.
 *
 * The button runs the same repair the command-line tool runs: backup first, the copy carrying the
 * reader's work survives, nothing is deleted. Its undo lives in the shared bar (R14), the same
 * eight seconds a merge gets — and after the bar has gone, the record the repair wrote keeps the
 * "put it back" here, and the Hidden tab keeps every row.
 */
export function DoubleImportNotice({ onChanged }: Props) {
  const t = useT();
  const qc = useQueryClient();
  const showUndo = useUndoToast();
  const { data: status } = useDoubleImportStatus();
  const [busy, setBusy] = useState(false);

  async function refresh() {
    await qc.invalidateQueries({ queryKey: ["duplicate-import"] });
    await onChanged();
  }

  async function undo() {
    try {
      const undone = await api.duplicateImport.undo();
      showUndo({
        message: t("transactions.doubleImportUndone", { count: undone.restored }),
      });
      await refresh();
    } catch (error) {
      // The rows stay hidden, still reachable from the Hidden tab, and the bar says why (#2120).
      showUndo({
        message: isLoanInCredit(error)
          ? t("transactions.duplicatesRestoreLoanRefused")
          : t("common.actionFailed"),
      });
    }
  }

  async function repair() {
    setBusy(true);
    try {
      const done = await api.duplicateImport.repair();
      showUndo({
        message: t("transactions.doubleImportRepaired", { count: done.hidden }),
        onUndo: () => void undo(),
      });
      await refresh();
    } catch (error) {
      // Nothing changed server-side (the repair backs up first and refuses otherwise); say why.
      showUndo({
        message: isLoanInCredit(error)
          ? t("transactions.hideRowLoanRefused")
          : t("common.actionFailed"),
      });
    } finally {
      setBusy(false);
    }
  }

  if (!status?.measured) return null;
  if (status.hidden_rows === 0 && !status.undo_available) return null;

  return (
    <div className="flex items-start gap-[9px] rounded-[11px] bg-bg-elevated px-[13px] py-[11px]">
      <Files size={13} aria-hidden className="mt-[2px] flex-none text-text-muted" />
      <div className="min-w-0 flex-1">
        {status.hidden_rows > 0 ? (
          <>
            <Emphasised
              className="text-[11.5px] leading-[1.5] text-text-secondary"
              text={t("transactions.doubleImportNotice", { count: status.hidden_rows })}
            />
            <button
              type="button"
              onClick={() => void repair()}
              disabled={busy}
              className="mt-[6px] rounded-full bg-text-primary px-[12px] py-[5px] text-[11.5px] text-on-accent transition-opacity disabled:opacity-[var(--disabled-opacity)]"
            >
              {t("transactions.doubleImportRepair")}
            </button>
          </>
        ) : (
          <p className="text-[11.5px] leading-[1.5] text-text-secondary">
            {t("transactions.doubleImportRepairedEarlier")}
          </p>
        )}
        {status.undo_available && (
          <button
            type="button"
            onClick={() => void undo()}
            className="mt-[4px] block text-[11.5px] leading-[1.4] text-text-muted underline-offset-2 hover:underline"
          >
            {t("transactions.doubleImportUndo")}
          </button>
        )}
      </div>
    </div>
  );
}
