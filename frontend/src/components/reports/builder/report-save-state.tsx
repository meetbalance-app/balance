"use client";

import { useT } from "@/lib/i18n/context";
import { formatTimeOfDay } from "@/lib/utils";

import type { ReportSaveStatus } from "./use-report-autosave";

/**
 * The save line — her §19, and TOETS A1: **11,5px, muted, and it never disappears.**
 *
 * NO SPINNER, by her rule that the system has one language for waiting. `Bewaren…` is that
 * language here.
 *
 * FOUR STATES, NOT FIVE. A fifth used to stand here for one of Balance's own reports — the line
 * said "Standaardrapport van Balance" INSTEAD of a save state, so one slot answered two questions
 * and a reader could only have one of the two answers. Her section 2 settles it: that marker
 * stands beside the TITLE, and this line keeps saying whether the report is saved.
 */
export function ReportSaveStateLine({
  status,
  onRetry,
  onSave,
}: {
  status: ReportSaveStatus;
  onRetry: () => void;
  /**
   * WHAT TO DO ABOUT IT, on the one state that used to offer nothing.
   *
   * The owner, 2 September: *"'Nog niet bewaard' staat moederziel alleen linksboven. Ik weet niet
   * wat het betekent, waarom het daar staat, of wat ik eraan kan doen. Een toestand die iets zegt
   * zonder een handeling aan te bieden is een halve zin."*
   *
   * `idle` is now the resting state of every report that has not been saved — since saving stopped
   * happening by itself, it is a state a reader can be in for as long as they like, and it is the
   * only place the verb belongs. `failed` already had its verb (`Opnieuw`) and keeps it.
   */
  onSave?: () => void;
}) {
  const t = useT();

  if (status.kind === "failed") {
    return (
      <span data-save-state="failed" className="whitespace-nowrap text-[11.5px] text-expense">
        {t("reports.builderUi.bar.saveStateFailed")}{" "}
        <button
          type="button"
          onClick={onRetry}
          className="underline decoration-expense/50 underline-offset-2 hover:decoration-expense"
        >
          {t("reports.builderUi.bar.saveStateRetry")}
        </button>
      </span>
    );
  }

  /* THE HALF SENTENCE, COMPLETED. Same 11,5px muted line, same place; the difference is that the
     state now names the act that changes it, in the same shape `failed` already used. */
  if (status.kind === "idle" && onSave) {
    return (
      <span data-save-state="idle" className="whitespace-nowrap text-[11.5px] text-text-muted">
        {t("reports.builderUi.bar.saveStateIdle")}{" "}
        <button
          type="button"
          data-save-now
          onClick={onSave}
          className="underline decoration-text-muted/50 underline-offset-2 hover:text-text-primary hover:decoration-text-primary"
        >
          {t("reports.builderUi.bar.saveStateSaveNow")}
        </button>
      </span>
    );
  }

  const label =
    status.kind === "offline"
      ? t("reports.builderUi.bar.saveStateOffline")
      : status.kind === "saving"
        ? t("reports.builderUi.bar.saveStateSaving")
        : status.kind === "saved"
          ? t("reports.builderUi.bar.saveStateSaved", { time: formatTimeOfDay(status.at) })
          : t("reports.builderUi.bar.saveStateIdle");

  return (
    <span data-save-state={status.kind} className="whitespace-nowrap text-[11.5px] text-text-muted">
      {label}
    </span>
  );
}
