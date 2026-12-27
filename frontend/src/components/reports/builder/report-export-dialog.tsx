"use client";

import { useState } from "react";
import { DialogShell, DialogHead, DialogBody, DialogFoot } from "@/components/ui/dialog-shell";
import { useT } from "@/lib/i18n/context";
import type { PaperSize } from "./report-paper";

/**
 * "Als PDF bewaren" — her section 13 dialog, which a comparison round recorded as
 * *"de PDF-dialoog van §13 bestaat niet"* while she had drawn it in full.
 *
 * SHE DRAWS IT COMPLETE, behind her own PDF button, in the `exportOpen` branch of
 * `tekeningen/Balance - bouwerscherm vorm.dc.html:667-701` — 420 by 439, four choices and a note.
 * The report said her drawing was silent on it; her drawing was simply never opened past its
 * resting state. That is the finding that turned into a three-tier count of what a delivery holds.
 *
 * MEASURED FROM HER MARKUP, not approximated: the panel is her 420 (`DialogSize.confirm`, which is
 * the same number and the reason that size exists); the title is 17px in the display face; the
 * subtitle 11.5px muted; every field label 10.5px muted with 16px above it and 6 below (18 above
 * the first); the chips are 11.5px on a full pill with the selected pair for ground and ink; the
 * closing note sits under a hairline at 10.5px.
 *
 * WHAT EACH CONTROL ACTUALLY REACHES, because a control that changes nothing is worse than one
 * that is not there:
 *   - the name is the file name, the `Content-Disposition` and the archive title, which is one
 *     string in this app already;
 *   - the paper travels as an attribute the finisher turns into its own page rule (a rule sent
 *     from here would be overridden by the one it writes after ours);
 *   - the cover travels as an attribute the finisher reads before it injects one;
 *   - the range drops the blocks that are not on the sheet the reader is looking at.
 */
export interface ReportExportOptions {
  fileName: string;
  paper: PaperSize;
  cover: boolean;
  scope: "all" | "page";
}

/** Her chip row — shared with the Excel dialog, which is drawn on the same shell (§19). */
export function Chips<T extends string>({
  label,
  value,
  options,
  onChange,
  name,
}: {
  label: string;
  value: T;
  options: Array<{ value: T; label: string }>;
  onChange: (next: T) => void;
  name: string;
}) {
  return (
    <>
      <p className="mb-1.5 mt-4 text-[10.5px] text-text-muted">{label}</p>
      <div className="flex gap-1.5">
        {options.map((option) => {
          const on = option.value === value;
          return (
            <button
              key={option.value}
              type="button"
              data-export-chip={`${name}:${option.value}`}
              aria-pressed={on}
              onClick={() => onChange(option.value)}
              className={[
                /* HER CHIP IS 24px TALL, and the three pixels came from the LEADING rather than from any
                     padding: same 4px/10px, same 11.5px, same 1px rule — her document sets a 1.2
                     line-height and this app's body sets 1.5, so ours measured 27.3 against her 24.
                     The same three pixels the search field above it gave back. */
                "whitespace-nowrap rounded-full px-2.5 py-1 text-[11.5px] leading-[1.2] transition-colors",
                on
                  ? "border border-transparent bg-selected font-medium text-selected-text"
                  : "border border-border text-text-secondary hover:bg-bg-tint",
              ].join(" ")}
            >
              {option.label}
            </button>
          );
        })}
      </div>
    </>
  );
}

export function ReportExportDialog({
  defaults,
  pageCount,
  onCancel,
  onSave,
  isSaving,
  error,
}: {
  defaults: ReportExportOptions;
  /** How many sheets the canvas laid out — her cover rule turns on three (`besluiten/ANTWOORD-voorblad.md`). */
  pageCount: number;
  onCancel: () => void;
  onSave: (options: ReportExportOptions) => void;
  isSaving: boolean;
  /** What did NOT happen, when it did not (§25). Cleared by the next attempt, never by a timer. */
  error?: string | null;
}) {
  const t = useT();
  /* THE DIALOG OPENS ON THE REPORT AS IT STANDS, every time — and it gets that by being MOUNTED
     when it opens rather than by re-seeding itself in an effect. A name kept from a previous export
     would put yesterday's period on today's file, which is the defect the export name was given a
     period to fix; an effect that follows `defaults` would overwrite what the reader is typing.
     Mounting on open has neither problem and needs no rule turned off to say so. */
  const [options, setOptions] = useState<ReportExportOptions>(defaults);

  return (
    <DialogShell
      ariaLabel={t("reports.builderUi.exportDialog.title")}
      size="confirm"
      closeOnBackdrop={!isSaving}
      onClose={() => {
        if (!isSaving) onCancel();
      }}
    >
      <DialogHead>
        <h3 className="font-serif text-[17px] text-text-primary">
          {t("reports.builderUi.exportDialog.title")}
        </h3>
        <p className="mt-1 text-[11.5px] leading-[1.5] text-text-muted">
          {t("reports.builderUi.exportDialog.subtitle")}
        </p>
      </DialogHead>

      <DialogBody>
        <label className="block">
          <span className="mb-1.5 block text-[10.5px] text-text-muted">
            {t("reports.builderUi.exportDialog.fileName")}
          </span>
          <input
            className="input-base w-full text-[12.5px]"
            value={options.fileName}
            onChange={(event) =>
              setOptions((current) => ({ ...current, fileName: event.target.value }))
            }
            aria-label={t("reports.builderUi.exportDialog.fileName")}
            autoFocus
          />
        </label>

        <Chips
          name="paper"
          label={t("reports.builderUi.exportDialog.paper")}
          value={options.paper}
          onChange={(paper) => setOptions((current) => ({ ...current, paper }))}
          options={[
            { value: "a4" as PaperSize, label: "A4" },
            { value: "letter" as PaperSize, label: "Letter" },
          ]}
        />

        <Chips
          name="cover"
          label={t("reports.builderUi.exportDialog.cover")}
          value={options.cover ? "on" : "off"}
          onChange={(next) => setOptions((current) => ({ ...current, cover: next === "on" }))}
          options={[
            { value: "on", label: t("reports.builderUi.exportDialog.coverInclude") },
            { value: "off", label: t("reports.builderUi.exportDialog.coverOmit") },
          ]}
        />

        <Chips
          name="scope"
          label={t("reports.builderUi.exportDialog.range")}
          value={options.scope}
          onChange={(scope) => setOptions((current) => ({ ...current, scope }))}
          options={[
            { value: "all" as const, label: t("reports.builderUi.exportDialog.rangeAll") },
            { value: "page" as const, label: t("reports.builderUi.exportDialog.rangeThis") },
          ]}
        />

        {/* HER CLOSING NOTE, under a hairline: what the file keeps that a colour cannot carry. It
            is a statement about the artefact rather than an instruction, which is the shape every
            sentence on this screen takes. */}
        <p className="mt-4 border-t border-border-soft pt-3 text-[10.5px] leading-[1.5] text-text-muted">
          {t("reports.builderUi.exportDialog.textureNote")}
        </p>

        {/* HER RULE, AND WHY THE READER IS TOLD RATHER THAN BLOCKED: "het voorblad komt er
            automatisch bij vanaf drie pagina's, en is daaronder aan of uit te zetten. Het is nooit
            verplicht en nooit verboden." A two-page report can still have one; the chip simply
            does not open on it. */}
        {pageCount < 3 && options.cover ? (
          <p className="mt-2 text-[10.5px] leading-[1.5] text-text-muted">
            {t("reports.builderUi.exportDialog.coverShortReport")}
          </p>
        ) : null}
      </DialogBody>

      {/* HER FAILURE SHAPE (§25): "de dialoog blijft open, de knop komt terug zoals hij was, en
          eronder staat één regel in de gevaarkleur die zegt wat er NIET gebeurd is. Geen foutcode,
          geen toast (je kijkt naar de dialoog), en de regel verdwijnt bij de volgende poging, niet
          vanzelf." A toast behind a dialog is a message the reader is not looking at. UNDER the
          buttons, as she draws it (`bouwer toetsenbord en fouten`): 12px below the row, right-
          aligned. It stood above the row until 13 September. */}
      <DialogFoot className={error ? "pb-[12px]" : undefined}>
        <button type="button" className="btn-ghost" onClick={onCancel} disabled={isSaving}>
          {t("common.cancel")}
        </button>
        <button
          type="button"
          className="btn-primary"
          data-export-save
          onClick={() => onSave({ ...options, fileName: options.fileName.trim() })}
          disabled={isSaving || options.fileName.trim().length === 0}
        >
          {t("reports.builderUi.exportDialog.save")}
        </button>
      </DialogFoot>
      {error ? (
        <div className="px-[22px] pb-[20px] text-right">
          <p role="alert" data-export-error className="text-[11.5px] leading-[1.55] text-danger">
            {error}
          </p>
        </div>
      ) : null}
    </DialogShell>
  );
}
