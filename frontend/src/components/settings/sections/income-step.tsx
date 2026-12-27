"use client";

import { useState } from "react";
import { useT } from "@/lib/i18n/context";
import { useIncomingCandidates, useManualAssets, usePatchTransaction } from "@/hooks/use-api";
import type { IncomingCandidate } from "@/lib/types";
import { formatDate, formatMoney } from "@/lib/utils";

/**
 * THE STEP AFTER SAVING A DEBT (#604; her answer of 20 September 2026, §2 of the fifteen places,
 * and her drawing of 24 September).
 *
 * A loan paid out onto the current account counted as income, and the only fix was a category made
 * to mark one booking. Her form: a step AFTER saving the debt, in the card that says the debt was
 * saved and under a hairline — never inside the form (that form is about a debt, this is about a
 * bank line) and never on the transaction panel weeks later. It sets F13 on that one booking — no
 * category involved.
 *
 * IT APPEARS ONLY WITH A CANDIDATE. None: no step, no empty question. One: one row with *Yes, this
 * one* and *No*. Two or more: every row with *Yes, this one*, and *Neither* under them — the app
 * proposes, it never chooses, so nothing is preselected and *Yes, this one* is outlined, not
 * filled. The rows are one grid of date · counterparty · amount · account, so two candidates line
 * up; the counterparty is the bank's own spelling.
 *
 * Her card head also names a rate and a term; Balance keeps neither for a debt, so the head names
 * the amount alone.
 *
 * After *Yes, this one*: one line in place of the rows, naming the booking, and an undo pill (R14).
 * After *No* or *Neither*: the card closes and does not come back.
 */
/* Fixed where the content is short (date, amount), the counterparty takes what is left, and the
   buttons take their own width — measured on the review stack, five fixed columns left the
   counterparty 72px in a 640px card. */
const ROW =
  "grid grid-cols-[52px_minmax(0,1fr)_96px_minmax(0,110px)_max-content] items-center gap-x-3";

export function IncomeStep({
  assetId,
  amount,
  currency,
  onClose,
}: {
  assetId: string;
  amount: number;
  currency: string;
  onClose: () => void;
}) {
  const t = useT();
  const { data: candidates } = useIncomingCandidates(assetId);
  const { data: assets } = useManualAssets();
  const patch = usePatchTransaction();
  const [chosen, setChosen] = useState<IncomingCandidate | null>(null);

  if (!candidates || candidates.length === 0) return null;

  const name = assets?.find((asset) => asset.id === assetId)?.name;
  const single = candidates.length === 1;

  const choose = (candidate: IncomingCandidate) =>
    patch.mutate(
      { id: candidate.transaction_id, body: { excluded_from_reports: true } },
      { onSuccess: () => setChosen(candidate) },
    );
  const undo = () => {
    if (!chosen) return;
    patch.mutate(
      { id: chosen.transaction_id, body: { excluded_from_reports: false } },
      { onSuccess: () => setChosen(null) },
    );
  };

  return (
    <section
      data-income-step
      className="max-w-[640px] rounded-card border border-border-soft bg-bg-surface px-6 py-5"
    >
      <h3 className="font-serif text-[23px] leading-[1.2] text-text-primary">
        {name ? t("settings.assets.incomeStep.saved", { name }) : formatMoney(amount, currency)}
      </h3>
      <p className="mt-1 text-[11.5px] tabular-nums text-text-muted">
        {formatMoney(amount, currency)}
      </p>
      <div className="mt-4 border-t border-border-soft pt-4">
        {chosen ? (
          <p className="flex items-center justify-between gap-3 text-[13px]">
            <span className="min-w-0 truncate">
              <span className="text-text-primary">{t("settings.assets.incomeStep.done")}</span>
              <span className="text-text-secondary">
                {" · "}
                {[formatDate(chosen.booking_date), chosen.counterparty_name]
                  .filter(Boolean)
                  .join(", ")}
              </span>
            </span>
            <button
              type="button"
              onClick={undo}
              className="flex-none rounded-full border border-border px-3 py-[3px] text-[11.5px] font-medium text-text-primary hover:bg-bg-tint"
            >
              {t("common.undo")}
            </button>
          </p>
        ) : (
          <>
            <p className="text-[13px] font-medium text-text-primary">
              {t("settings.assets.incomeStep.question", { amount: formatMoney(amount, currency) })}
            </p>
            <ul className="mt-3 flex flex-col gap-2">
              {candidates.map((c) => (
                <li key={c.transaction_id} className={`${ROW} text-[13px]`}>
                  <span className="tabular-nums text-text-secondary">
                    {formatDate(c.booking_date)}
                  </span>
                  <span className="truncate text-text-primary">{c.counterparty_name ?? ""}</span>
                  <span className="text-right tabular-nums text-text-primary">
                    {formatMoney(c.amount, c.currency)}
                  </span>
                  <span className="truncate text-text-secondary">{c.account_name}</span>
                  <span className="flex items-center justify-end gap-3">
                    <button
                      type="button"
                      onClick={() => choose(c)}
                      className="rounded-full border border-border px-3 py-[4px] text-[13px] font-medium text-text-primary hover:bg-bg-tint"
                    >
                      {t("settings.assets.incomeStep.yes")}
                    </button>
                    {single && (
                      <button
                        type="button"
                        onClick={onClose}
                        className="text-[13px] text-text-secondary underline underline-offset-4 hover:text-text-primary"
                      >
                        {t("settings.assets.incomeStep.no")}
                      </button>
                    )}
                  </span>
                </li>
              ))}
            </ul>
            <div className="mt-3 flex items-center justify-between gap-3">
              <p className="text-[11.5px] text-text-muted">
                {t("settings.assets.incomeStep.explain")}
              </p>
              {!single && (
                <button
                  type="button"
                  onClick={onClose}
                  className="flex-none text-[13px] text-text-secondary underline underline-offset-4 hover:text-text-primary"
                >
                  {t("settings.assets.incomeStep.neither")}
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  );
}
