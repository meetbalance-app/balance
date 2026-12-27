"use client";

import { useState } from "react";
import { DialogShell, DialogHead, DialogBody, DialogFoot } from "@/components/ui/dialog-shell";
import { useT } from "@/lib/i18n/context";
import { Chips } from "./report-export-dialog";

/**
 * "Excel downloaden" — the third of her four `···` dialogs (§19), drawn in
 * `tekeningen/Balance - bouwer bewaren.dc.html:152-161` on the 420 shell: a file name, one choice
 * about what goes into the file, her note on what a workbook is for, and a Downloaden button.
 *
 * MEASURED ON 3 SEPTEMBER 2026: the menu item started the download at once — no dialog, no name,
 * no choice — and a failure surfaced as a red line under the bar, on a screen where the reader
 * had just used a menu. Her §25 gives all three exports one failure shape: the dialog stays
 * open, the button comes back, and one line under it says what did NOT happen. Without a dialog
 * there was nowhere for that line to stand.
 *
 * `scope: "tables"` keeps only the table blocks; everything else in the workbook — the Report
 * sheet, the labels, the period — travels as before.
 */
export interface ReportExcelOptions {
  fileName: string;
  scope: "all" | "tables";
}

export function ReportExcelDialog({
  defaults,
  onCancel,
  onSave,
  isSaving,
  error,
}: {
  defaults: ReportExcelOptions;
  onCancel: () => void;
  onSave: (options: ReportExcelOptions) => void;
  isSaving: boolean;
  /** What did NOT happen, when it did not (§25). Cleared by the next attempt, never by a timer. */
  error?: string | null;
}) {
  const t = useT();
  const [options, setOptions] = useState<ReportExcelOptions>(defaults);

  return (
    <DialogShell
      ariaLabel={t("reports.builderUi.excelDialog.title")}
      size="confirm"
      closeOnBackdrop={!isSaving}
      onClose={() => {
        if (!isSaving) onCancel();
      }}
    >
      <DialogHead>
        <h3 className="font-serif text-[17px] text-text-primary">
          {t("reports.builderUi.excelDialog.title")}
        </h3>
      </DialogHead>

      <DialogBody>
        <label className="block">
          <span className="mb-1.5 block text-[10.5px] text-text-muted">
            {t("reports.builderUi.excelDialog.fileName")}
          </span>
          <input
            className="input-base w-full text-[12.5px]"
            value={options.fileName}
            onChange={(event) =>
              setOptions((current) => ({ ...current, fileName: event.target.value }))
            }
            aria-label={t("reports.builderUi.excelDialog.fileName")}
            autoFocus
          />
        </label>

        <Chips
          name="excel-scope"
          label={t("reports.builderUi.excelDialog.contents")}
          value={options.scope}
          onChange={(scope) => setOptions((current) => ({ ...current, scope }))}
          options={[
            { value: "all" as const, label: t("reports.builderUi.excelDialog.allBlocks") },
            { value: "tables" as const, label: t("reports.builderUi.excelDialog.tablesOnly") },
          ]}
        />

        <p className="mt-4 border-t border-border-soft pt-3 text-[10.5px] leading-[1.5] text-text-muted">
          {t("reports.builderUi.excelDialog.note")}
        </p>
      </DialogBody>

      {/* Her §25 failure line, UNDER the buttons as drawn (see the PDF dialog). */}
      <DialogFoot className={error ? "pb-[12px]" : undefined}>
        <button type="button" className="btn-ghost" onClick={onCancel} disabled={isSaving}>
          {t("common.cancel")}
        </button>
        <button
          type="button"
          className="btn-primary"
          data-excel-save
          onClick={() => onSave({ ...options, fileName: options.fileName.trim() })}
          disabled={isSaving || options.fileName.trim().length === 0}
        >
          {t("reports.builderUi.excelDialog.download")}
        </button>
      </DialogFoot>
      {error ? (
        <div className="px-[22px] pb-[20px] text-right">
          <p role="alert" data-excel-error className="text-[11.5px] leading-[1.55] text-danger">
            {error}
          </p>
        </div>
      ) : null}
    </DialogShell>
  );
}
