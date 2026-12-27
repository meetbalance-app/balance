"use client";

import { useMarkLoanPayment } from "@/hooks/queries/dashboard";
import { useUndoToast } from "@/components/ui/undo-toast";
import { useT } from "@/lib/i18n/context";
import type { LoanPaymentInDoubt, LoanPaymentMark } from "@/lib/types";
import { formatDate, formatEur } from "@/lib/utils";

/* ASKED, NOT GUESSED (#2953, #2962). The bank's data cannot tell a loan installment paid early from an
   extra repayment, so Safe to spend keeps the installment set aside, and the row it sits on asks what the
   payment was. The answer moves every figure that sets the installment aside, with an Undo. */
export function LoanPaymentQuestion({ doubt }: { doubt: LoanPaymentInDoubt }) {
  const t = useT();
  const showUndo = useUndoToast();
  const { mutate, isPending } = useMarkLoanPayment();
  const answer = (mark: LoanPaymentMark, done: string) =>
    mutate(
      { transactionId: doubt.transaction_id, mark },
      {
        onSuccess: () =>
          showUndo({
            message: done,
            onUndo: () => mutate({ transactionId: doubt.transaction_id, mark: null }),
          }),
      },
    );
  const choice =
    "rounded-full border border-border px-[10px] py-[3px] text-[11.5px] text-text-primary transition-opacity disabled:opacity-[var(--disabled-opacity)]";
  return (
    <div className="flex flex-col gap-[6px] pl-[49px]">
      <p className="text-[11.5px] leading-[1.4] text-text-muted">
        {t("safeToSpend.loanDoubt.question", {
          amount: formatEur(doubt.amount),
          date: formatDate(doubt.booking_date),
        })}
      </p>
      <div className="flex flex-wrap gap-[6px]">
        <button
          type="button"
          className={choice}
          disabled={isPending}
          onClick={() => answer("instalment", t("safeToSpend.loanDoubt.instalmentDone"))}
        >
          {t("safeToSpend.loanDoubt.instalment")}
        </button>
        <button
          type="button"
          className={choice}
          disabled={isPending}
          onClick={() => answer("extra", t("safeToSpend.loanDoubt.extraDone"))}
        >
          {t("safeToSpend.loanDoubt.extra")}
        </button>
      </div>
    </div>
  );
}
