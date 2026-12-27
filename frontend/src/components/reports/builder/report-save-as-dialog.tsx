"use client";

import { useEffect, useState } from "react";

import { DialogShell, DialogHead, DialogBody, DialogFoot } from "@/components/ui/dialog-shell";
import { useT } from "@/lib/i18n/context";

/**
 * NAMING THE THING YOU ARE SAVING — the half of "save" that was missing.
 *
 * Both saves used to take the ACTIVE report's name silently, so saving "Huishoudelijke cashflow"
 * produced a second row called "Huishoudelijke cashflow": the owner's words were "geen naam kunnen
 * geven, en daarna weet ik niet waar het gebleven is", and the two halves are one defect — a copy
 * you cannot name is a copy you cannot find.
 *
 * Two kinds, because her §10 offers two: a TEMPLATE (added to what is on the canvas, every time)
 * and a REPORT (opened in place of it). The dialog is the same shape for both; only the sentence
 * above the field and the destination change, so the reader learns one control.
 */
export type SaveAsKind = "template" | "report";

export function ReportSaveAsDialog({
  open,
  kind,
  defaultName,
  defaultDescription,
  taken,
  isSubmitting,
  onClose,
  onSubmit,
}: {
  open: boolean;
  kind: SaveAsKind;
  defaultName: string;
  defaultDescription: string;
  /** The names already on the shelf, so the dialog can refuse a duplicate before it makes one. */
  taken: string[];
  isSubmitting: boolean;
  onClose: () => void;
  onSubmit: (name: string, description: string) => void;
}) {
  const t = useT();
  const [name, setName] = useState(defaultName);
  const [description, setDescription] = useState(defaultDescription);

  /* THE FIELD IS REFILLED EACH TIME IT OPENS, not once at mount: the suggested name is built from
     the report that is open now, and a dialog that remembers the previous one would suggest the
     wrong report's name every time after the first. */
  useEffect(() => {
    if (!open) return;
    setName(defaultName);
    setDescription(defaultDescription);
  }, [open, defaultName, defaultDescription]);

  if (!open) return null;

  const trimmed = name.trim();
  const clash = taken.some((item) => item.trim().toLowerCase() === trimmed.toLowerCase());
  /* A NAME THAT IS ALREADY ON THE SHELF IS A WARNING, NOT A REFUSAL. Two reports may legitimately
     share a name — the same template over two periods — and saying so beforehand is what the
     silent save never did. */
  const canSave = trimmed.length > 0 && !isSubmitting;

  return (
    <DialogShell
      ariaLabel={t(`reports.builderUi.saveAs.${kind}Title` as never)}
      /* HER 420 (§19): "De vier dialogen uit het ···-menu staan alle vier getekend op de schil van
         4b (420px)". 480 is reserved for a dialog carrying a list that grows with use — versions,
         recipients — and two fields are not a list. Measured at 480 on 3 September 2026. */
      size="confirm"
      closeOnBackdrop={false}
      onClose={() => {
        if (!isSubmitting) onClose();
      }}
    >
      <DialogHead>
        <h3 className="text-base font-semibold text-text-primary">
          {t(`reports.builderUi.saveAs.${kind}Title` as never)}
        </h3>
        <p className="mt-1 text-xs text-text-muted">
          {t(`reports.builderUi.saveAs.${kind}Explain` as never)}
        </p>
      </DialogHead>
      <DialogBody>
        <label className="block">
          <span className="text-caption text-text-muted">
            {t("reports.builderUi.saveAs.nameLabel")}
          </span>
          <input
            type="text"
            data-save-as-name
            className="input-base mt-1 w-full"
            value={name}
            maxLength={120}
            onChange={(event) => setName(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && canSave) onSubmit(trimmed, description.trim());
            }}
            autoFocus
          />
        </label>

        <label className="mt-3 block">
          <span className="text-caption text-text-muted">
            {t("reports.builderUi.saveAs.descriptionLabel")}
          </span>
          <input
            type="text"
            data-save-as-description
            className="input-base mt-1 w-full"
            value={description}
            maxLength={400}
            onChange={(event) => setDescription(event.target.value)}
          />
        </label>

        {clash ? (
          <p data-save-as-clash className="mt-2 text-xs text-warn">
            {t("reports.builderUi.saveAs.nameTaken")}
          </p>
        ) : null}
      </DialogBody>
      <DialogFoot>
        <button type="button" className="btn-ghost" onClick={onClose} disabled={isSubmitting}>
          {t("common.cancel")}
        </button>
        <button
          type="button"
          data-save-as-submit
          className="btn-primary"
          disabled={!canSave}
          onClick={() => onSubmit(trimmed, description.trim())}
        >
          {isSubmitting
            ? t("reports.builderUi.saveAs.saving")
            : t(`reports.builderUi.saveAs.${kind}Submit` as never)}
        </button>
      </DialogFoot>
    </DialogShell>
  );
}
