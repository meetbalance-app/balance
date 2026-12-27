"use client";

import { Camera } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { useAccounts, useUploadReceipt } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import {
  ACCEPTED_RECEIPT_FILES,
  MAX_RECEIPT_UPLOAD_BYTES,
  compressReceiptImageIfNeeded,
} from "@/lib/receipt-upload";
import { cn } from "@/lib/utils";

/**
 * Photograph a receipt from the dashboard — a phone control, and only a phone control (#513).
 *
 * IT WAS ON THE DESKTOP AND THAT WAS THE WRONG HALF OF #480. The button carried `sm:hidden` while
 * the desktop dashboard only ever renders from 768px up, so it drew at no width at all; taking
 * the class off made it visible on the one surface that cannot honour it. `capture="environment"`
 * asks the browser for a camera, and a desktop browser answers with a file picker — a second,
 * worse route to the Receipt inbox that Settings already offers properly. On a phone it is the
 * only route that does not go through Settings at all.
 *
 * SO ITS PLACE IS THE SHELL, NOT A BREAKPOINT. `auth-gate.tsx` hands to the phone shell below
 * 768px, this renders from the phone dashboard, and nothing in here mentions a width. A
 * responsive-hidden class inside a component whose shell already decides is a second answer to a
 * question that has one, which is how #480 happened.
 *
 * SELF-CONTAINED ON PURPOSE. Input, toast, state and handler all left `dashboard-page.tsx`
 * together. Half of them staying behind is what leaves an import trail that invites the button
 * back; the acceptance in `receipt-entry.test.ts` asserts the desktop page keeps none of it.
 */
export function ReceiptQuickScan() {
  const t = useT();
  const uploadReceipt = useUploadReceipt();
  const inputRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  // NOTHING TO ATTACH A RECEIPT TO. A receipt hangs off a transaction, and an install with no
  // active account has none — offering the camera there photographs paper into an empty inbox.
  const accounts = useAccounts().data;
  const hasAccounts = (Array.isArray(accounts) ? accounts : []).some(
    (account) => account.is_active,
  );

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 3500);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const handleUpload = useCallback(
    async (files: FileList | null) => {
      const file = files?.item(0);
      if (!file) return;

      setToast(null);

      // MEASURED ON THE FILE THAT WAS PICKED, before the compressor touches it — the backend
      // applies the same ceiling, and a photo refused there after a shrink here would be refused
      // for a size the reader never saw.
      if (file.size > MAX_RECEIPT_UPLOAD_BYTES) {
        setToast({ kind: "error", text: t("dashboard.quickScanFileTooLarge") });
        return;
      }

      setBusy(true);
      try {
        const prepared = await compressReceiptImageIfNeeded(file);
        await uploadReceipt.mutateAsync({ file: prepared });
        setToast({ kind: "ok", text: t("dashboard.quickScanUploadSuccess") });
      } catch {
        setToast({ kind: "error", text: t("dashboard.quickScanUploadError") });
      } finally {
        setBusy(false);
      }
    },
    [uploadReceipt, t],
  );

  if (!hasAccounts) return null;

  const waiting = busy || uploadReceipt.isPending;

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPTED_RECEIPT_FILES}
        capture="environment"
        className="hidden"
        onChange={(event) => {
          void handleUpload(event.target.files);
          if (inputRef.current) inputRef.current.value = "";
        }}
      />

      {toast && (
        <div
          className={cn(
            "fixed z-40 left-4 right-4",
            // Clear of the tab bar, which is the phone shell's own furniture.
            "bottom-[calc(env(safe-area-inset-bottom)+5.25rem)]",
            "rounded-xl border px-3.5 py-2.5 text-sm shadow-soft backdrop-blur",
            toast.kind === "ok"
              ? "border-income/35 bg-income-soft/90 text-income"
              : "border-expense/35 bg-expense-soft/90 text-expense",
          )}
        >
          {toast.text}
        </div>
      )}

      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        disabled={waiting}
        className={cn(
          "fixed bottom-[calc(env(safe-area-inset-bottom,0px)+5rem)] right-5 z-50",
          "inline-flex items-center gap-2 rounded-full px-4 py-3",
          "bg-bg-elevated text-text-primary border border-border",
          "shadow-soft",
          "transition-[background-color,box-shadow,transform] duration-[var(--t-vinger)]",
          "disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed",
        )}
        aria-label={t("common.quickScanReceiptAria")}
        title={t("common.quickScanReceiptAria")}
      >
        <Camera size={16} />
        <span className={cn("text-sm font-semibold", waiting && "is-waiting")}>
          {t("common.receipt")}
        </span>
      </button>
    </>
  );
}
