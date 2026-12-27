"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Image from "next/image";
import { Camera, ChevronDown, Loader2, Paperclip, Receipt, Upload } from "lucide-react";
import {
  useAttachmentInbox,
  useDeleteAttachmentById,
  useLinkAttachment,
  useOcrRuntimeHealth,
  useRerunAttachmentOcr,
  useTransactions,
  useUploadReceipt,
} from "@/hooks/use-api";
import { api, ApiError } from "@/lib/api";
import type {
  AttachmentOcrAmountCandidate,
  TransactionAttachment,
  TransactionRead,
} from "@/lib/types";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  ACCEPTED_RECEIPT_FILES,
  MAX_RECEIPT_UPLOAD_BYTES,
  compressReceiptImageIfNeeded,
} from "@/lib/receipt-upload";
import { decimalOf, minorOf } from "@/lib/money";
import { cn, formatDate, formatEur, utcStamp } from "@/lib/utils";
import { DialogShell } from "@/components/ui/dialog-shell";
import { SectionCard, SettingsIntroBand, Toast } from "../section-card";
import { useT } from "@/lib/i18n/context";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { SettingsHelp } from "../settings-help";
import { instantIsoDate, todayIso } from "@/lib/dates";

const RECEIPT_MATCH_AMOUNT_TOLERANCE = 0.02;
const PREVIEW_MIN_SCALE = 1;
const PREVIEW_MAX_SCALE = 4;
const PREVIEW_SCALE_STEP = 0.25;
/**
 * WHEN THE LIST IS LONGER THAN A SCREEN a stand appears at the top with ONE number — her 1a of
 * 18 September: "wordt de lijst langer dan een schermhoogte, dan komt er een stand bovenin — en
 * dan één getal, niet drie". A row is 58px; ten of them are what fits under the strip on a
 * 1000px viewport once the head and the band have taken theirs.
 */
const ROWS_ON_ONE_SCREEN = 10;

function amountMatchesReceipt(txAmount: number, extractedAmount: number): boolean {
  return Math.abs(Math.abs(txAmount) - Math.abs(extractedAmount)) <= RECEIPT_MATCH_AMOUNT_TOLERANCE;
}

const SELECT_NONE = "__none__";

/**
 * The text a candidate transaction is searched by.
 *
 * THE AMOUNT ON ITS CURRENCY'S GRID (#1906), as the receipt prints it: `toFixed(2)` gave a yen
 * amount cents it does not have and cut a dinar amount's last fil, so a reader typing the "12.345"
 * on a Kuwaiti receipt found nothing. A code the money core cannot read keeps the two decimals.
 * @internal Test seam (#1560): receipt-inbox-search-grid.test.ts reads the search text alone.
 */
export function candidateSearchText(tx: TransactionRead): string {
  const code = (tx.currency ?? "").toUpperCase();
  const amount = minorOf(tx.amount, /^[A-Z]{3}$/.test(code) ? code : "XXX");
  return [
    tx.counterparty_name,
    tx.description,
    tx.id,
    tx.booking_date,
    amount && decimalOf(amount),
    amount && decimalOf({ ...amount, minor: Math.abs(amount.minor) }),
    tx.currency,
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function tr(
  t: (key: string, vars?: Record<string, string | number>) => string,
  key: string,
  _fallback: string,
  vars?: Record<string, string | number>,
): string {
  return t(key, vars);
}

/**
 * THE ROW'S 40px TILE: the picture for an image, the clip for a PDF, and the clip in the subtle
 * ink for a file that is no longer on disk — no request for a file that would 404 (#865, and
 * her third card of 17 September).
 */
function ReceiptTile({
  attachment,
  name,
  fileUrl,
  open,
}: {
  attachment: TransactionAttachment;
  name: string;
  fileUrl: string;
  open: boolean;
}) {
  const frame = cn(
    "grid h-10 w-10 flex-none place-items-center overflow-hidden rounded-[7px] border border-border",
    open ? "bg-bg-surface" : "bg-bg-elevated",
  );
  if (attachment.file_missing)
    return (
      <span className={cn(frame, "text-text-subtle")}>
        <Paperclip size={15} aria-hidden="true" />
      </span>
    );
  if (attachment.content_type.startsWith("image/"))
    return (
      <span className={frame}>
        <Image
          src={fileUrl}
          alt={name}
          width={40}
          height={40}
          unoptimized
          loading="lazy"
          className="h-10 w-10 object-cover"
        />
      </span>
    );
  return (
    <span className={cn(frame, "text-text-muted")}>
      <Paperclip size={15} aria-hidden="true" />
    </span>
  );
}

export function ReceiptInboxSection() {
  const t = useT();
  const uploadInputRef = useRef<HTMLInputElement>(null);
  const cameraInputRef = useRef<HTMLInputElement>(null);

  const [dragOver, setDragOver] = useState(false);
  const [compressing, setCompressing] = useState(false);
  const [batchUploading, setBatchUploading] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [uploadFeedback, setUploadFeedback] = useState<
    Array<{ fileName: string; kind: "ok" | "error"; detail: string }>
  >([]);
  const [selectedTxnByAttachment, setSelectedTxnByAttachment] = useState<Record<number, string>>(
    {},
  );
  const [searchByAttachment, setSearchByAttachment] = useState<Record<number, string>>({});
  const [previewAttachmentId, setPreviewAttachmentId] = useState<number | null>(null);
  const [previewScale, setPreviewScale] = useState(PREVIEW_MIN_SCALE);
  /* ONE RECEIPT OPEN AT A TIME, and Escape closes it — panel 35, for the third time: Investments
     had it, Assets had it, and this screen had it in its heaviest form, every receipt standing
     open as a form with four buttons. The id lives here so that opening a second one closes the
     first by construction. */
  const [openId, setOpenId] = useState<number | null>(null);
  useEffect(() => {
    if (openId == null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      /* An open dropdown takes the Escape for itself — read where the key lands, in the capture
         phase, because the list is gone from the tree before a bubbling listener looks. */
      const target = e.target as HTMLElement | null;
      if (target?.closest?.('[role="listbox"]')) return;
      setOpenId(null);
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [openId]);

  const inboxQuery = useAttachmentInbox("all", 150);
  const txQuery = useTransactions({
    page: 1,
    page_size: 500,
    sort_by: "booking_date",
    sort_dir: "desc",
    exclude_internal: true,
  });

  const uploadReceipt = useUploadReceipt();
  const linkAttachment = useLinkAttachment();
  const deleteAttachment = useDeleteAttachmentById();
  const confirm = useConfirm();
  const rerunAttachmentOcr = useRerunAttachmentOcr();
  const ocrHealthQuery = useOcrRuntimeHealth();

  const recentTransactions = useMemo(() => txQuery.data?.items ?? [], [txQuery.data?.items]);
  const inboxItems = useMemo(
    () =>
      (inboxQuery.data ?? []).filter((attachment) => {
        if (attachment.ocr_status === "processing") {
          return true;
        }
        return attachment.transaction_id == null;
      }),
    [inboxQuery.data],
  );
  /* THE ONE NUMBER FOR THE STAND: the receipts that wait on the reader. A file in processing
     waits on the machine, not on them. */
  const waitingCount = useMemo(
    () => inboxItems.filter((item) => item.ocr_status !== "processing").length,
    [inboxItems],
  );
  const previewAttachment = useMemo(
    () =>
      previewAttachmentId == null
        ? null
        : (inboxItems.find((item) => item.id === previewAttachmentId) ?? null),
    [inboxItems, previewAttachmentId],
  );

  function openPreview(attachmentId: number) {
    setPreviewAttachmentId(attachmentId);
    setPreviewScale(PREVIEW_MIN_SCALE);
  }

  function closePreview() {
    setPreviewAttachmentId(null);
    setPreviewScale(PREVIEW_MIN_SCALE);
  }

  function zoomInPreview() {
    setPreviewScale((prev) =>
      Math.min(PREVIEW_MAX_SCALE, Number((prev + PREVIEW_SCALE_STEP).toFixed(2))),
    );
  }

  function zoomOutPreview() {
    setPreviewScale((prev) =>
      Math.max(PREVIEW_MIN_SCALE, Number((prev - PREVIEW_SCALE_STEP).toFixed(2))),
    );
  }

  function extensionFromContentType(contentType: string): string {
    if (contentType === "application/pdf") {
      return "pdf";
    }
    if (contentType === "image/jpeg") {
      return "jpg";
    }
    if (contentType === "image/png") {
      return "png";
    }
    if (contentType === "image/webp") {
      return "webp";
    }
    if (contentType === "image/heic") {
      return "heic";
    }
    if (contentType === "image/heif") {
      return "heif";
    }
    return "file";
  }

  function sanitizedAttachmentName(attachment: TransactionAttachment): string {
    const rawName = attachment.filename?.trim() ?? "";
    if (rawName && rawName.toLowerCase() !== "blob") {
      return rawName;
    }

    // The installation's day of the upload (#1973): the stamp is naive UTC, and its first ten
    // characters named the day before for a receipt uploaded after midnight.
    const datePart = (
      attachment.created_at ? instantIsoDate(new Date(utcStamp(attachment.created_at))) : todayIso()
    ).replace(/-/g, "");
    const ext = extensionFromContentType(attachment.content_type);
    return tr(t, "settingsReceipt.generatedReceiptName", "Bon_{date}.{ext}", {
      date: datePart,
      ext,
    });
  }

  function sanitizedUploadFileName(fileName: string, contentType?: string): string {
    const raw = fileName.trim();
    if (raw && raw.toLowerCase() !== "blob") {
      return raw;
    }

    // The local day: a receipt filed at half past midnight carried yesterday's date in its
    // own filename, because `toISOString` prints in UTC.
    const datePart = todayIso().replace(/-/g, "");
    const ext = extensionFromContentType(contentType ?? "application/octet-stream");
    return tr(t, "settingsReceipt.generatedReceiptName", "Bon_{date}.{ext}", {
      date: datePart,
      ext,
    });
  }

  function formatFileSizeLabel(bytes: number): string | null {
    /* THE FLOOR OF 1 IS FOR A SMALL REAL FILE, not for one that is not there: a missing
       receipt reported "1 KB" of a file the server cannot open. Her third card read 0 KB and she
       withdrew it on 17 September — a row whose file is gone keeps the size it was stored with,
       and where no size was ever recorded nothing is printed at all, because zero is a
       measurement and there is none. */
    if (bytes <= 0) {
      return null;
    }
    const kilobytes = Math.max(1, Math.round(bytes / 1024));
    return tr(t, "settingsReceipt.kilobytes", "{size} KB", { size: kilobytes });
  }

  function amountCandidateConfidence(score: number, topScore: number): number {
    if (topScore <= 0) {
      return 0;
    }
    return Math.max(0, Math.min(100, Math.round((score / topScore) * 100)));
  }

  // Her house rule C of 17 September: a text button takes the app's 9px radius, not the input's
  // 10px. Every action button on this topic is built from this one string.
  const actionButtonBase =
    "inline-flex h-8 items-center gap-1.5 rounded-pill border px-2.5 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]";
  const actionButtonNeutral = `${actionButtonBase} border-border bg-bg-surface text-text-secondary hover:bg-bg-elevated hover:text-text-primary`;
  /* IN THE EXPENSE COLOUR, hers: "die laatste in de uitgavekleur, met zijn dialoog, want een
     verwijderd bestand komt niet terug". */
  const actionButtonDelete = `${actionButtonBase} border-border bg-bg-surface text-expense hover:bg-expense-soft`;

  function uploadErrorDetail(error: unknown): string {
    if (!(error instanceof Error)) {
      return tr(t, "settingsReceipt.uploadFailedGeneric", "Upload failed.");
    }
    // An ApiError's message is the server's own sentence when it wrote one, so its status decides.
    const said = error instanceof ApiError ? String(error.status) : error.message.toLowerCase();
    if (said.includes("413")) {
      return tr(
        t,
        "settingsReceipt.uploadFailedTooLargeServer",
        "Rejected by server: file too large.",
      );
    }
    if (said.includes("415")) {
      return tr(
        t,
        "settingsReceipt.uploadFailedUnsupportedType",
        "Rejected by server: unsupported file type.",
      );
    }
    if (said.includes("401") || said.includes("403")) {
      return tr(
        t,
        "settingsReceipt.uploadFailedUnauthorized",
        "Upload failed: session expired or unauthorized.",
      );
    }
    return tr(t, "settingsReceipt.uploadFailedGeneric", "Upload failed.");
  }

  async function handleFiles(fileInput: FileList | File[] | null | undefined) {
    const files = Array.from(fileInput ?? []);
    if (files.length === 0) {
      return;
    }

    setMessage(null);
    setUploadFeedback([]);

    const tooLarge = files.filter((file) => file.size > MAX_RECEIPT_UPLOAD_BYTES);
    const uploadable = files.filter((file) => file.size <= MAX_RECEIPT_UPLOAD_BYTES);
    const feedbackRows: Array<{ fileName: string; kind: "ok" | "error"; detail: string }> =
      tooLarge.map((file) => ({
        fileName: sanitizedUploadFileName(file.name, file.type),
        kind: "error",
        detail: tr(t, "settingsReceipt.uploadFailedTooLargeClient", "Skipped: larger than 10 MB."),
      }));

    if (uploadable.length === 0) {
      setUploadFeedback(feedbackRows);
      setMessage({
        kind: "error",
        text:
          tooLarge.length === 1
            ? tr(t, "settingsReceipt.fileTooLargeSingle", "File is larger than 10 MB.")
            : tr(t, "settingsReceipt.fileTooLargePlural", "{count} files are larger than 10 MB.", {
                count: tooLarge.length,
              }),
      });
      return;
    }

    setCompressing(true);
    const preparedResults = await Promise.allSettled(
      uploadable.map(async (file) => ({
        originalName: file.name,
        preparedFile: await compressReceiptImageIfNeeded(file),
      })),
    );
    setCompressing(false);

    const preparedUploads: Array<{ originalName: string; preparedFile: File }> = [];
    preparedResults.forEach((result, idx) => {
      if (result.status === "fulfilled") {
        preparedUploads.push(result.value);
        return;
      }
      feedbackRows.push({
        fileName: sanitizedUploadFileName(
          uploadable[idx]?.name ?? `receipt-${idx + 1}`,
          uploadable[idx]?.type,
        ),
        kind: "error",
        detail: tr(t, "settingsReceipt.prepareFailed", "Could not prepare file for upload."),
      });
    });

    if (preparedUploads.length === 0) {
      setUploadFeedback(feedbackRows);
      setMessage({
        kind: "error",
        text: tr(t, "settingsReceipt.prepareAllFailed", "No files could be uploaded."),
      });
      return;
    }

    setBatchUploading(true);
    const results = await Promise.allSettled(
      preparedUploads.map(({ preparedFile }) => uploadReceipt.mutateAsync({ file: preparedFile })),
    );
    setBatchUploading(false);

    const succeeded = results.filter((result) => result.status === "fulfilled").length;
    const failed = results.length - succeeded;

    results.forEach((result, idx) => {
      const fileName = sanitizedUploadFileName(
        preparedUploads[idx]?.originalName ?? `receipt-${idx + 1}`,
        preparedUploads[idx]?.preparedFile.type,
      );
      if (result.status === "fulfilled") {
        feedbackRows.push({
          fileName,
          kind: "ok",
          detail: tr(t, "settingsReceipt.uploadQueued", "Uploaded, OCR queued."),
        });
        return;
      }
      feedbackRows.push({
        fileName,
        kind: "error",
        detail: uploadErrorDetail(result.reason),
      });
    });
    setUploadFeedback(feedbackRows);

    if (failed === 0 && tooLarge.length === 0) {
      setMessage({
        kind: "ok",
        text:
          succeeded === 1
            ? tr(
                t,
                "settingsReceipt.uploadSuccessSingle",
                "Receipt uploaded. OCR is processing in the background.",
              )
            : tr(
                t,
                "settingsReceipt.uploadSuccessPlural",
                "{count} receipts uploaded. OCR is processing in the background.",
                { count: succeeded },
              ),
      });
      void inboxQuery.refetch();
      return;
    }

    const parts: string[] = [];
    if (succeeded > 0) {
      parts.push(
        tr(t, "settingsReceipt.uploadSummaryUploaded", "{count} uploaded", { count: succeeded }),
      );
    }
    if (failed > 0) {
      parts.push(tr(t, "settingsReceipt.uploadSummaryFailed", "{count} failed", { count: failed }));
    }
    if (tooLarge.length > 0) {
      parts.push(
        tr(t, "settingsReceipt.uploadSummaryTooLarge", "{count} too large", {
          count: tooLarge.length,
        }),
      );
    }
    setMessage({
      kind: failed > 0 ? "error" : "ok",
      text: tr(t, "settingsReceipt.uploadSummary", "Upload summary: {summary}.", {
        summary: parts.join(" · "),
      }),
    });
    void inboxQuery.refetch();
  }

  async function handleLink(attachmentId: number) {
    const transactionId = selectedTxnByAttachment[attachmentId];
    if (!transactionId) {
      return;
    }

    setMessage(null);
    try {
      await linkAttachment.mutateAsync({ attachmentId, transactionId });
      setMessage({
        kind: "ok",
        text: tr(t, "settingsReceipt.linkSuccess", "Receipt linked to transaction."),
      });
      setSelectedTxnByAttachment((prev) => {
        const next = { ...prev };
        delete next[attachmentId];
        return next;
      });
      setOpenId(null);
    } catch {
      setMessage({
        kind: "error",
        text: tr(t, "settingsReceipt.linkFailed", "Could not link receipt."),
      });
    }
  }

  /**
   * R14 names this one as the exception in the other direction: it deletes the stored FILE on
   * the server, so no rollback can exist at any layer. A toast offering an undo it cannot
   * honour would be worse than the silence it replaces — so it gains a dialog instead.
   */
  async function handleDelete(attachmentId: number) {
    const ok = await confirm({
      title: tr(t, "settingsReceipt.deleteTitle", "Delete receipt"),
      message: tr(
        t,
        "settingsReceipt.deleteConfirm",
        "The file is removed from the server, so this cannot be undone.",
      ),
      confirmLabel: tr(t, "common.delete", "Delete"),
      tone: "danger",
    });
    if (!ok) return;
    setMessage(null);
    try {
      await deleteAttachment.mutateAsync({ attachmentId });
      setMessage({ kind: "ok", text: tr(t, "settingsReceipt.deleteSuccess", "Receipt deleted.") });
      setOpenId(null);
    } catch {
      setMessage({
        kind: "error",
        text: tr(t, "settingsReceipt.deleteFailed", "Could not delete receipt."),
      });
    }
  }

  async function handleRerun(attachmentId: number) {
    setMessage(null);
    try {
      await rerunAttachmentOcr.mutateAsync({ attachmentId });
      setMessage({ kind: "ok", text: tr(t, "settingsReceipt.rerunSuccess", "OCR job restarted.") });
    } catch {
      setMessage({
        kind: "error",
        text: tr(t, "settingsReceipt.rerunFailed", "Could not restart OCR for this receipt."),
      });
    }
  }

  /**
   * THE FOOT OF THE CARD — the OCR runtime, and it only speaks up when something is wrong. Her
   * 1a of 18 September: the healthy state stood in a green-bordered box to say nothing was the
   * matter, and that is the normal state; it becomes one quiet line with the versions in it,
   * because the versions are what say the right binaries are there. The three other states keep
   * their own line, and the missing-dependencies one keeps its expense edge and the install
   * command.
   */
  function renderRuntimeFoot() {
    const line =
      "flex items-center gap-[9px] border-t border-border px-[18px] py-[11px] text-[11.5px]";
    if (ocrHealthQuery.isLoading)
      return (
        <div className={cn(line, "bg-bg-surface text-text-muted")}>
          {tr(t, "settingsReceipt.checkingOcrRuntime", "Checking OCR runtime...")}
        </div>
      );
    const health = ocrHealthQuery.data;
    if (!health)
      return (
        <div className={cn(line, "bg-bg-surface text-text-muted")}>
          {tr(t, "settingsReceipt.ocrRuntimeUnavailable", "OCR runtime check is unavailable.")}
        </div>
      );
    if (!health.ready)
      return (
        <div
          data-ocr-runtime="missing"
          className={cn(line, "flex-wrap bg-expense-soft text-expense")}
        >
          <span className="font-medium">
            {tr(
              t,
              "settingsReceipt.ocrRuntimeMissingDeps",
              "OCR runtime is missing required dependencies.",
            )}
          </span>
          <span>
            {tr(
              t,
              "settingsReceipt.ocrRuntimeMissingList",
              "Missing: {missing}. Install with: {command}",
              {
                missing: health.missing.join(", "),
                command: health.recommended_install_command,
              },
            )}
          </span>
        </div>
      );
    const versions = [health.checks.tesseract?.version, health.checks.pdftoppm?.version]
      .filter(Boolean)
      .join(" · ");
    return (
      <div data-ocr-runtime="healthy" className={cn(line, "bg-bg-surface text-text-muted")}>
        <span aria-hidden="true" className="h-[7px] w-[7px] flex-none rounded-round bg-income" />
        <span>{tr(t, "settingsReceipt.ocrRuntimeHealthy", "OCR runtime healthy")}</span>
        {versions ? <span className="font-mono text-text-subtle">{versions}</span> : null}
      </div>
    );
  }

  /** The status pill a row carries — only the two loud states; "unmatched" is the list's own rest. */
  function renderStatusPill(attachment: TransactionAttachment) {
    if (attachment.ocr_status === "processing")
      return (
        <span className="label-micro inline-flex rounded-round bg-brand-soft px-[9px] py-[3px] text-text-secondary">
          {tr(t, "settingsReceipt.statusProcessing", "processing")}
        </span>
      );
    if (attachment.ocr_status === "ocr_failed")
      return (
        <span className="label-micro inline-flex rounded-round bg-expense-soft px-[9px] py-[3px] text-expense">
          {tr(t, "settingsReceipt.statusOcrFailed", "ocr failed")}
        </span>
      );
    return null;
  }

  function renderRow(attachment: TransactionAttachment) {
    const open = openId === attachment.id;
    const extractedAmount = attachment.extracted_amount;
    const strictAmountMatches =
      extractedAmount == null
        ? recentTransactions
        : recentTransactions.filter((tx) => amountMatchesReceipt(tx.amount, extractedAmount));
    const hasExactAmountMatch = extractedAmount != null && strictAmountMatches.length > 0;
    const candidateTransactions = hasExactAmountMatch ? strictAmountMatches : recentTransactions;
    const searchQuery = (searchByAttachment[attachment.id] ?? "").trim().toLowerCase();
    const visibleCandidateTransactions = searchQuery
      ? candidateTransactions.filter((tx) => candidateSearchText(tx).includes(searchQuery))
      : candidateTransactions;
    const selectedTransaction = selectedTxnByAttachment[attachment.id] ?? "";
    const selectedTransactionExists =
      selectedTransaction !== "" &&
      candidateTransactions.some((tx) => tx.id === selectedTransaction);
    const selectedTransactionValue = selectedTransactionExists ? selectedTransaction : "";
    const fileUrl = api.transactions.attachmentFileUrlById(attachment.id);
    /* NO PICKER FOR A RECEIPT THAT IS NO LONGER ON DISK — her third card. It drew the
       detected-amount box saying "not detected" twice, a list of five hundred transactions and a
       dead Match button, for a file the server cannot open. Her drawing leaves that row two
       buttons: run OCR again, or delete it. Keyed on the MISSING FILE and not on the failed OCR,
       so a receipt that failed while still on disk keeps everything — asked. */
    const needsManualMatch =
      attachment.transaction_id == null &&
      !attachment.file_missing &&
      (attachment.ocr_status === "unmatched" || attachment.ocr_status === "ocr_failed");
    const isProcessing = attachment.ocr_status === "processing";
    const canRerun =
      attachment.ocr_status === "unmatched" || attachment.ocr_status === "ocr_failed";
    /* THE TOP CANDIDATE IS NOT PRINTED: its confidence is score / topScore, so it is 100% by
       definition, and its amount is the detected amount that already stands in the row. Only
       the alternatives carry information — hers, 18 September. ONE PILL PER AMOUNT: the engine
       lists the same figure twice when it reads it on two lines (measured on the review build:
       7.48, 7.48, 4.49), and a footnote that repeats the figure it annotates says nothing. */
    const rankedCandidates = attachment.ocr_amount_candidates ?? [];
    const topCandidateScore = rankedCandidates[0]?.score ?? 0;
    const seenAmounts = new Set<number>(rankedCandidates[0] ? [rankedCandidates[0].amount] : []);
    const alternatives: AttachmentOcrAmountCandidate[] = [];
    for (const candidate of rankedCandidates.slice(1)) {
      if (seenAmounts.has(candidate.amount)) continue;
      seenAmounts.add(candidate.amount);
      alternatives.push(candidate);
      if (alternatives.length === 2) break;
    }
    const displayFileName = sanitizedAttachmentName(attachment);
    const fileSizeLabel = formatFileSizeLabel(attachment.file_size);
    const pill = renderStatusPill(attachment);

    return (
      <div
        key={attachment.id}
        data-receipt-row={attachment.id}
        className={cn("border-t border-border-soft first:border-t-0", open && "bg-bg-elevated")}
      >
        {/* THE ROW — her 1a: tile, name, amount, date, size, chevron. The whole row is the
          button; a receipt in processing or failed carries its pill where the figures would be,
          and "niet gekoppeld" says nothing, because the list consists of it. */}
        <button
          type="button"
          onClick={() => setOpenId((cur) => (cur === attachment.id ? null : attachment.id))}
          aria-expanded={open}
          className="grid w-full grid-cols-[40px_minmax(0,1fr)_auto_16px] items-center gap-[14px] px-[18px] py-[9px] text-left sm:grid-cols-[40px_minmax(0,1fr)_104px_96px_72px_16px]"
        >
          <ReceiptTile
            attachment={attachment}
            name={displayFileName}
            fileUrl={fileUrl}
            open={open}
          />
          <span className="min-w-0">
            <span
              className={cn(
                "block truncate text-[13px]",
                attachment.file_missing ? "text-text-muted" : "text-text-primary",
              )}
              title={displayFileName}
            >
              {displayFileName}
            </span>
            {attachment.file_missing ? (
              <span className="block text-[11.5px] text-text-subtle">
                {tr(t, "settingsReceipt.fileMissingLine", "The file is no longer on the server.")}
              </span>
            ) : null}
          </span>
          {pill ? (
            <span className="sm:col-span-3">{pill}</span>
          ) : (
            <>
              {/* An OCR amount is matched to a transaction to the cent
                  (RECEIPT_MATCH_AMOUNT_TOLERANCE), so it stays "exact" here too. */}
              <span className="num tabular text-right text-[13px] text-text-primary">
                {extractedAmount != null ? formatEur(extractedAmount, "exact") : ""}
              </span>
              <span className="hidden text-[11.5px] tabular text-text-muted sm:block">
                {attachment.extracted_date ? formatDate(attachment.extracted_date) : ""}
              </span>
              <span className="hidden text-right text-[11.5px] tabular text-text-muted sm:block">
                {fileSizeLabel ?? ""}
              </span>
            </>
          )}
          <ChevronDown
            size={13}
            strokeWidth={1.9}
            aria-hidden="true"
            className={cn(
              "transition-transform duration-[var(--t-kaart)]",
              open ? "rotate-180 text-text-primary" : "text-text-muted",
            )}
          />
        </button>

        {open ? (
          /* THE OPEN BLOCK reads top to bottom as the decision itself — hers: "dit las OCR →
             deze transactie → koppelen". 72px in from the left: the row's 18 plus the 40px tile
             plus the 14px gap, so it starts under the name. */
          <div
            data-receipt-open={attachment.id}
            className="flex flex-col gap-3 px-[18px] pb-4 pt-[2px] sm:pl-[72px]"
          >
            {needsManualMatch ? (
              <>
                <div className="flex flex-wrap items-center gap-[10px] text-xs text-text-muted">
                  {extractedAmount == null ? (
                    <span>
                      {tr(
                        t,
                        "settingsReceipt.noExtractedAmountHint",
                        "No amount extracted yet; showing recent transactions.",
                      )}
                    </span>
                  ) : (
                    <>
                      <span>
                        {tr(
                          t,
                          "settingsReceipt.matchedOnOcrAmount",
                          "Matched on the amount OCR read.",
                        )}
                        {alternatives.length > 0
                          ? ` ${tr(t, "settingsReceipt.alsoFound", "Also found:")}`
                          : ""}
                      </span>
                      {/* THE ALTERNATIVES ARE A FOOTNOTE TO ONE FIGURE, not a column — two small
                        pills after the sentence that says what the match is on. */}
                      {alternatives.map((candidate, idx) => (
                        <span
                          key={`${attachment.id}-alt-${idx}-${candidate.amount}`}
                          data-receipt-alternative
                          className="inline-flex items-center gap-[7px] rounded-round border border-border bg-[color:rgb(var(--c-card-bg))] px-[10px] py-[3px] tabular text-text-secondary"
                        >
                          {formatEur(candidate.amount, "exact")}
                          <span className="text-text-subtle">
                            {amountCandidateConfidence(candidate.score, topCandidateScore)}%
                          </span>
                        </span>
                      ))}
                    </>
                  )}
                </div>

                <div className="flex max-w-[460px] flex-col gap-[6px]">
                  <span className="label-micro">
                    {tr(t, "settingsReceipt.linkTo", "Link to a transaction")}
                  </span>
                  <Select
                    value={selectedTransactionValue || SELECT_NONE}
                    onValueChange={(value) => {
                      setSelectedTxnByAttachment((prev) => ({
                        ...prev,
                        [attachment.id]: value === SELECT_NONE ? "" : value,
                      }));
                    }}
                  >
                    <SelectTrigger
                      className="h-9 w-full bg-bg-surface text-xs text-text-primary tabular"
                      aria-label={tr(t, "settingsReceipt.linkTo", "Link to a transaction")}
                    >
                      <SelectValue placeholder={t("common.selectTransaction")} />
                    </SelectTrigger>
                    <SelectContent className="max-h-80">
                      <div className="px-1 pb-1" onPointerDown={(event) => event.stopPropagation()}>
                        <input
                          type="search"
                          value={searchByAttachment[attachment.id] ?? ""}
                          onChange={(event) => {
                            const value = event.target.value;
                            setSearchByAttachment((prev) => ({
                              ...prev,
                              [attachment.id]: value,
                            }));
                          }}
                          onKeyDown={(event) => event.stopPropagation()}
                          placeholder={tr(
                            t,
                            "settingsReceipt.searchCandidates",
                            "Search in suggested transactions",
                          )}
                          className="h-8 w-full rounded-input border border-border-soft bg-bg-surface px-2 text-xs text-text-primary"
                          aria-label={tr(
                            t,
                            "settingsReceipt.searchCandidates",
                            "Search in suggested transactions",
                          )}
                        />
                      </div>
                      <SelectItem value={SELECT_NONE}>{t("common.selectTransaction")}</SelectItem>
                      {visibleCandidateTransactions.length > 0 ? (
                        visibleCandidateTransactions.map((tx) => (
                          <SelectItem key={tx.id} value={tx.id} className="tabular">
                            {`${formatDate(tx.booking_date)} · ${formatEur(tx.amount, "exact", tx.currency)} · ${tx.counterparty_name ?? tx.description ?? tx.id}`}
                          </SelectItem>
                        ))
                      ) : (
                        <div className="px-2 py-1.5 text-[11.5px] text-text-muted">
                          {tr(
                            t,
                            "settingsReceipt.noSearchResults",
                            "No suggested transactions found for this search.",
                          )}
                        </div>
                      )}
                    </SelectContent>
                  </Select>
                  {/* THE LINE UNDER THE LIST SAYS WHAT THE LIST IS: the transactions within two
                    cents when there are any, and the fall-back to recent ones when there are
                    not — the behaviour of panel 12, unchanged. */}
                  <span className="text-[11.5px] text-text-muted">
                    {hasExactAmountMatch
                      ? tr(
                          t,
                          "settingsReceipt.candidateHint",
                          "Only transactions within 2 cents of this amount. You can search in the list.",
                        )
                      : extractedAmount != null
                        ? tr(
                            t,
                            "settingsReceipt.noAmountMatches",
                            "No exact amount match found; showing recent transactions as fallback.",
                          )
                        : null}
                  </span>
                </div>
              </>
            ) : null}

            {isProcessing ? (
              <span className="text-xs text-text-muted">
                {tr(t, "settingsReceipt.ocrStillProcessing", "OCR is still processing this file.")}
              </span>
            ) : null}

            {/* THE BUTTONS ARE SORTED BY CONSEQUENCE, hers: on the left the three that do
              something with the file, on the right the one that closes the matter — the only
              filled button on the screen. */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3">
              <span className="flex flex-wrap items-center gap-2">
                {!attachment.file_missing ? (
                  <button
                    type="button"
                    onClick={() => openPreview(attachment.id)}
                    className={actionButtonNeutral}
                  >
                    {tr(t, "settingsReceipt.zoom", "Zoom")}
                  </button>
                ) : null}
                {canRerun ? (
                  <button
                    type="button"
                    onClick={() => void handleRerun(attachment.id)}
                    disabled={rerunAttachmentOcr.isPending}
                    className={actionButtonNeutral}
                  >
                    {tr(t, "settingsReceipt.rerunOcr", "Re-run OCR")}
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={() => void handleDelete(attachment.id)}
                  disabled={deleteAttachment.isPending}
                  className={actionButtonDelete}
                >
                  {t("common.delete")}
                </button>
              </span>
              {needsManualMatch ? (
                <button
                  type="button"
                  onClick={() => void handleLink(attachment.id)}
                  disabled={!selectedTransactionValue || linkAttachment.isPending}
                  className="btn-primary h-8 px-4 py-0 text-[13px] disabled:opacity-[var(--disabled-opacity)]"
                >
                  {tr(t, "settingsReceipt.match", "Match")}
                </button>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <SectionCard
      help={<SettingsHelp topic="receipt-inbox" />}
      bare
      icon={Receipt}
      title={tr(t, "settingsReceipt.sectionTitle", "Receipts")}
      description={tr(
        t,
        "settingsReceipt.sectionDescription",
        "Upload receipts, monitor OCR extraction and manually match unmatched documents.",
      )}
    >
      <div className="space-y-[18px]">
        {message && <Toast kind={message.kind}>{message.text}</Toast>}

        {/* ONE CARD, 964px, the sidebar in place — her 1a/1b of 18 September, "paneel 35 voor de
          derde keer". The strip to drop files on, one line per receipt, the runtime at the foot.
          Dropping works on the whole card: "dat hoeft geen omlijnd vak om te bestaan". */}
        <section
          className="card overflow-hidden p-0"
          onDragOver={(event) => {
            event.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragOver(false);
            void handleFiles(event.dataTransfer.files);
          }}
        >
          <SettingsIntroBand />

          {/* THE STRIP. It was a box of over 100px with a title, an explaining line, two buttons
            and the queue in it; the explaining line belongs to CHOOSING a file, not to waiting
            for one, so it moves under the buttons, on one line. */}
          <div
            data-receipt-strip
            className={cn(
              "flex flex-col gap-[6px] border-b border-border px-[18px] py-[13px] transition-colors",
              dragOver ? "bg-brand-soft/40" : "bg-bg-surface",
            )}
          >
            <div className="flex flex-wrap items-center justify-between gap-4">
              <span className="flex items-center gap-[9px] text-[13px] text-text-primary">
                <Upload
                  size={14}
                  strokeWidth={1.9}
                  aria-hidden="true"
                  className="text-text-muted"
                />
                {tr(t, "settingsReceipt.dragDropTitle", "Drop receipts here")}
              </span>
              <span className="flex flex-none items-center gap-2">
                {/* Her house rule B of 17 September: a settings button row carries words, not
                  glyphs — this row and every other on this topic. */}
                <button
                  type="button"
                  onClick={() => uploadInputRef.current?.click()}
                  className={`${actionButtonNeutral} whitespace-nowrap`}
                >
                  <span className="hidden sm:inline">
                    {tr(t, "settingsReceipt.chooseFiles", "Choose files")}
                  </span>
                  <span className="sm:hidden">
                    {tr(t, "settingsReceipt.chooseFilesShort", "Files")}
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => cameraInputRef.current?.click()}
                  className={`${actionButtonNeutral} whitespace-nowrap`}
                >
                  {/* THE ONE EXCEPTION TO HOUSE RULE B, hers on 19 September 2026: Camera is not
                    a setting but an action that addresses the device, and there the glyph says
                    what the word alone does not — now, with the phone in your hand. Glyph and
                    word, in that order; the other buttons on this topic stay words. */}
                  <Camera size={13} strokeWidth={1.9} aria-hidden="true" />
                  {tr(t, "settingsReceipt.camera", "Camera")}
                </button>
              </span>
            </div>
            <span className="text-[11.5px] text-text-subtle">
              {tr(
                t,
                "settingsReceipt.dragDropHint",
                "png, jpg, webp, heic/heif and pdf · several at once · up to 10 MB each",
              )}
            </span>

            {(compressing || batchUploading || uploadReceipt.isPending) && (
              <div className="inline-flex items-center gap-2 text-xs text-text-muted">
                <Loader2 size={13} className="animate-spin" />
                {compressing
                  ? tr(t, "settingsReceipt.preparingFiles", "Preparing files...")
                  : batchUploading
                    ? tr(t, "settingsReceipt.uploadingFiles", "Uploading files and queueing OCR...")
                    : tr(t, "settingsReceipt.uploadingSingle", "Uploading and queueing OCR...")}
              </div>
            )}

            {uploadFeedback.length > 0 && (
              <div className="mt-1 rounded-input border border-border-soft bg-[color:rgb(var(--c-card-bg))] p-2">
                <p className="text-xs font-medium text-text-secondary">
                  {tr(t, "settingsReceipt.uploadResultTitle", "Upload results")}
                </p>
                <div className="mt-1 space-y-1">
                  {uploadFeedback.slice(0, 8).map((row) => (
                    <div
                      key={`${row.fileName}-${row.detail}`}
                      className="flex items-start justify-between gap-2 text-[11.5px]"
                    >
                      <span className="min-w-0 truncate text-text-secondary">{row.fileName}</span>
                      <span
                        className={cn(
                          "shrink-0 rounded-full px-1.5 py-0",
                          row.kind === "ok"
                            ? "bg-income-soft/40 text-income"
                            : "bg-expense-soft text-expense",
                        )}
                      >
                        {row.detail}
                      </span>
                    </div>
                  ))}
                  {uploadFeedback.length > 8 && (
                    <p className="text-[11.5px] text-text-muted">
                      {tr(t, "settingsReceipt.uploadResultMore", "{count} more files...", {
                        count: uploadFeedback.length - 8,
                      })}
                    </p>
                  )}
                </div>
              </div>
            )}

            <input
              ref={uploadInputRef}
              type="file"
              multiple
              accept={ACCEPTED_RECEIPT_FILES}
              className="hidden"
              onChange={(event) => {
                void handleFiles(event.target.files);
                if (uploadInputRef.current) {
                  uploadInputRef.current.value = "";
                }
              }}
            />
            <input
              ref={cameraInputRef}
              type="file"
              accept="image/*"
              capture="environment"
              className="hidden"
              onChange={(event) => {
                void handleFiles(event.target.files);
                if (cameraInputRef.current) {
                  cameraInputRef.current.value = "";
                }
              }}
            />
          </div>

          {inboxQuery.isLoading ? (
            <div className="px-[18px] py-3 text-sm text-text-muted">
              {tr(t, "settingsReceipt.loadingInbox", "Loading receipt inbox...")}
            </div>
          ) : inboxItems.length === 0 ? (
            <div className="inline-flex items-center gap-2 px-[18px] py-3 text-sm text-text-muted">
              <Paperclip size={14} />
              {tr(t, "settingsReceipt.noUnmatchedReceipts", "No unmatched receipts.")}
            </div>
          ) : (
            <>
              {/* ONCE, ABOVE THE LIST — hers: the Escape rule belongs to the list and not to
                every row. And the stand with its one number, when the list outgrows a screen. */}
              <div className="flex items-center justify-between gap-4 px-[18px] pb-[6px] pt-[10px] text-[11.5px] text-text-subtle">
                <span>{t("common.openHint")}</span>
                {inboxItems.length > ROWS_ON_ONE_SCREEN ? (
                  <span data-receipt-waiting className="tabular text-text-muted">
                    {tr(t, "settingsReceipt.waitingForYou", "{count} waiting for you", {
                      count: waitingCount,
                    })}
                  </span>
                ) : null}
              </div>
              <div>{inboxItems.map((attachment) => renderRow(attachment))}</div>
            </>
          )}

          {renderRuntimeFoot()}
        </section>
      </div>

      {previewAttachment && (
        <DialogShell
          onClose={closePreview}
          ariaLabel={tr(t, "settingsReceipt.previewDialogAria", "Receipt preview dialog")}
          size="broad"
        >
          <div className="flex flex-col gap-3 px-[22px] pb-[20px] pt-[20px]">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="max-w-[60ch] truncate text-sm font-semibold text-text-primary">
                {sanitizedAttachmentName(previewAttachment)}
              </p>
              {/* Her house rules B and C of 17 September: this toolbar carries words, not glyphs,
                and every control on it takes the app's 9px button radius. */}
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={zoomOutPreview}
                  disabled={previewScale <= PREVIEW_MIN_SCALE}
                  className="inline-flex items-center gap-1 rounded-pill border border-border px-2 py-1 text-xs font-medium text-text-secondary hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
                  aria-label={tr(t, "settingsReceipt.zoomOut", "Zoom out")}
                >
                  {tr(t, "settingsReceipt.zoomOut", "Zoom out")}
                </button>
                <button
                  type="button"
                  onClick={zoomInPreview}
                  disabled={previewScale >= PREVIEW_MAX_SCALE}
                  className="inline-flex items-center gap-1 rounded-pill border border-border px-2 py-1 text-xs font-medium text-text-secondary hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
                  aria-label={tr(t, "settingsReceipt.zoomIn", "Zoom in")}
                >
                  {tr(t, "settingsReceipt.zoomIn", "Zoom in")}
                </button>
                <button
                  type="button"
                  onClick={() => setPreviewScale(PREVIEW_MIN_SCALE)}
                  className="inline-flex items-center gap-1 rounded-pill border border-border px-2 py-1 text-xs font-medium text-text-secondary hover:text-text-primary"
                >
                  {tr(t, "settingsReceipt.zoomReset", "Reset")}
                </button>
                <a
                  href={api.transactions.attachmentFileUrlById(previewAttachment.id)}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-pill border border-border px-2 py-1 text-xs font-medium text-text-secondary hover:text-text-primary"
                >
                  {tr(t, "settingsReceipt.openInNewTab", "Open")}
                </a>
                <button
                  type="button"
                  onClick={closePreview}
                  className="inline-flex items-center gap-1 rounded-pill border border-border px-2 py-1 text-xs font-medium text-text-secondary hover:text-text-primary"
                  aria-label={t("common.close")}
                >
                  {t("common.close")}
                </button>
              </div>
            </div>

            {previewAttachment.content_type.startsWith("image/") ? (
              <div className="max-h-[72vh] overflow-auto rounded-card border border-border-soft bg-black/70 p-2">
                <div className="flex min-h-[240px] items-start justify-center">
                  <Image
                    src={api.transactions.attachmentFileUrlById(previewAttachment.id)}
                    alt={sanitizedAttachmentName(previewAttachment)}
                    width={1600}
                    height={2200}
                    unoptimized
                    className="h-auto w-auto max-w-none rounded-input"
                    style={{
                      transform: `scale(${previewScale})`,
                      transformOrigin: "top center",
                    }}
                  />
                </div>
              </div>
            ) : (
              <div className="rounded-card border border-border-soft bg-bg-elevated p-3 text-sm text-text-muted">
                {tr(
                  t,
                  "settingsReceipt.previewUnsupported",
                  "Preview zoom is available for image receipts. Open this file in a new tab for full view.",
                )}
              </div>
            )}

            <div className="sm:hidden">
              <button type="button" onClick={closePreview} className="btn-ghost w-full">
                {t("common.close")}
              </button>
            </div>
          </div>
        </DialogShell>
      )}
    </SectionCard>
  );
}
