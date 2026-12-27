"use client";

import { useChooseRecurringDuplicate } from "@/hooks/queries/dashboard";
import { useUndoToast } from "@/components/ui/undo-toast";
import { useT } from "@/lib/i18n/context";
import type { RecurringDuplicate, RecurringDuplicateChoice } from "@/lib/types";

/* ASKED, NOT MERGED (#2991). The bank's data cannot tell one plan whose day moves from two bills to one
   payee, so Safe to spend keeps each bill set aside, and the payee's first row asks. "Same bill" sets the
   one bill aside once; "different bills" keeps both. The answer stays changeable: an Undo right after,
   and a Change on the row for as long as the answer stands. */
export function DuplicateBillQuestion({ duplicate }: { duplicate: RecurringDuplicate }) {
  const t = useT();
  const showUndo = useUndoToast();
  const { mutate, isPending } = useChooseRecurringDuplicate();
  const answer = (choice: RecurringDuplicateChoice | null, done?: string) =>
    mutate(
      { duplicate, choice },
      {
        onSuccess: () => {
          if (done)
            showUndo({
              message: done,
              onUndo: () => mutate({ duplicate, choice: null }),
            });
        },
      },
    );
  const choice =
    "rounded-full border border-border px-[10px] py-[3px] text-[11.5px] text-text-primary transition-opacity disabled:opacity-[var(--disabled-opacity)]";
  if (duplicate.state !== "suspected") {
    return (
      <div className="flex flex-wrap items-baseline gap-[6px] pl-[49px]">
        <p className="text-[11.5px] leading-[1.4] text-text-muted">
          {t(
            duplicate.state === "same"
              ? "safeToSpend.duplicateBills.merged"
              : "safeToSpend.duplicateBills.keptApart",
          )}
        </p>
        <button
          type="button"
          className="text-[11.5px] text-text-primary underline disabled:opacity-[var(--disabled-opacity)]"
          disabled={isPending}
          onClick={() => answer(null)}
        >
          {t("safeToSpend.duplicateBills.change")}
        </button>
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-[6px] pl-[49px]">
      <p className="text-[11.5px] leading-[1.4] text-text-muted">
        {t("safeToSpend.duplicateBills.question")}
      </p>
      <div className="flex flex-wrap gap-[6px]">
        <button
          type="button"
          className={choice}
          disabled={isPending}
          onClick={() => answer("same", t("safeToSpend.duplicateBills.sameDone"))}
        >
          {t("safeToSpend.duplicateBills.same")}
        </button>
        <button
          type="button"
          className={choice}
          disabled={isPending}
          onClick={() => answer("separate", t("safeToSpend.duplicateBills.separateDone"))}
        >
          {t("safeToSpend.duplicateBills.separate")}
        </button>
      </div>
    </div>
  );
}
