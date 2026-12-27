"use client";

import { useEffect, useState } from "react";
import { DialogShell, DialogHead, DialogBody, DialogFoot } from "@/components/ui/dialog-shell";
import { useT } from "@/lib/i18n/context";
import { printFailureKey } from "@/lib/report-print-failure";

interface ReportShareDialogProps {
  open: boolean;
  onClose: () => void;
  onSubmit: (recipientEmail: string, message: string, subject: string) => Promise<void>;
  isSubmitting: boolean;
  title?: string;
  description?: string;
  submitLabel?: string;
  /** Prefills the subject line — her §14: "één regel onderwerp voorgevuld als `titel · periode`". */
  defaultSubject?: string;
}

function tr(
  t: (key: string, vars?: Record<string, string | number>) => string,
  key: string,
  fallback: string,
): string {
  const value = t(key);
  return value === key ? fallback : value;
}

export function ReportShareDialog({
  open,
  onClose,
  onSubmit,
  isSubmitting,
  title,
  description,
  submitLabel,
  defaultSubject,
}: ReportShareDialogProps) {
  const t = useT();
  const resolvedTitle = title ?? tr(t, "reports.builderUi.shareDialogTitle", "Share report");
  const resolvedDescription =
    description ??
    tr(
      t,
      "reports.builderUi.shareDialogDescription",
      "Send the selected report as PDF attachment.",
    );
  const resolvedSubmitLabel = submitLabel ?? tr(t, "reports.builderUi.shareDialogSend", "Send");
  const [email, setEmail] = useState("");
  const [subject, setSubject] = useState(defaultSubject ?? "");
  const [message, setMessage] = useState("");
  const [submitError, setSubmitError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      setSubmitError(null);
      return;
    }
    setSubmitError(null);
    /* THE PREFILL IS PER OPENING, not per mount: the title and the period are what they are when
       the dialog opens, and a subject typed for last month's report must not follow this one. */
    setSubject(defaultSubject ?? "");
  }, [open, defaultSubject]);

  if (!open) {
    return null;
  }

  async function handleSubmit() {
    if (!email.trim() || isSubmitting) return;
    setSubmitError(null);

    try {
      await onSubmit(email.trim(), message, subject.trim());
      setMessage("");
      onClose();
    } catch (err) {
      // The reader gets the translated sentence; the diagnostic stays for whoever
      // has to fix it. `err.message` is the backend's own English string (#646/#654).
      console.error("report sharingFailed", err);
      setSubmitError(t(printFailureKey(err, "reports.builderUi.sharingFailed")));
    }
  }

  return (
    // Category B: two inputs. `onClose` already refuses while submitting; this covers the rest.
    <DialogShell
      ariaLabel={t("reports.builderUi.shareDialogAria")}
      /* HER 420 (§14), not the 480 a growing list gets. Two fields and a line: the same shell
         `Rapport verwijderen` stands on. */
      size="confirm"
      closeOnBackdrop={false}
      onClose={() => {
        if (!isSubmitting) {
          onClose();
        }
      }}
    >
      <DialogHead>
        <h3 className="text-base font-semibold text-text-primary">{resolvedTitle}</h3>
        <p className="mt-1 text-xs text-text-muted">{resolvedDescription}</p>
      </DialogHead>
      <DialogBody>
        <label className="block">
          <span className="text-caption text-text-muted">
            {t("reports.builderUi.recipientEmail")}
          </span>
          <input
            type="email"
            className="input-base mt-1 w-full"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder={t("reports.builderUi.recipientPlaceholder")}
            autoFocus
          />
        </label>

        {/* HER §14: recipient, then ONE subject line, then the message. Prefilled with what the
            server would have written anyway (`title · period`), so leaving it alone changes
            nothing — and a reader who sends the same report twice can say which is which. */}
        <label className="mt-3 block">
          <span className="text-caption text-text-muted">
            {t("reports.builderUi.shareSubject")}
          </span>
          <input
            type="text"
            className="input-base mt-1 w-full"
            value={subject}
            onChange={(event) => setSubject(event.target.value)}
            placeholder={t("reports.builderUi.shareSubjectPlaceholder")}
            maxLength={200}
          />
        </label>

        <label className="mt-3 block">
          <span className="text-caption text-text-muted">
            {t("reports.builderUi.messageOptional")}
          </span>
          <textarea
            className="input-base mt-1 min-h-[96px] w-full resize-y"
            value={message}
            onChange={(event) => setMessage(event.target.value)}
            placeholder={t("reports.builderUi.messagePlaceholder")}
            maxLength={1000}
          />
        </label>
      </DialogBody>

      {/* Her §25 failure line, UNDER the buttons as drawn (see the PDF dialog). */}
      <DialogFoot className={submitError ? "pb-[12px]" : undefined}>
        <button type="button" className="btn-ghost" onClick={onClose} disabled={isSubmitting}>
          {t("common.cancel")}
        </button>
        <button
          type="button"
          className="btn-primary"
          onClick={() => {
            void handleSubmit();
          }}
          disabled={!email.trim() || isSubmitting}
        >
          {isSubmitting ? t("reports.builderUi.sharing") : resolvedSubmitLabel}
        </button>
      </DialogFoot>
      {submitError ? (
        <div className="px-[22px] pb-[20px] text-right">
          <p role="alert" data-share-error className="text-[11.5px] leading-[1.55] text-danger">
            {submitError}
          </p>
        </div>
      ) : null}
    </DialogShell>
  );
}
