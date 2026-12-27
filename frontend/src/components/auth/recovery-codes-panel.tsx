"use client";

import { useEffect, useRef, useState } from "react";
import { Check, Copy, Download } from "lucide-react";

import { useAttemptSave } from "@/hooks/use-attempt-save";
import { useWaiting } from "@/hooks/use-waiting";
import { ApiError, authApi, signedOutOnEndedSession } from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { useT } from "@/lib/i18n/context";
import type { RecoveryCodesStatus } from "@/lib/types";
import { cn } from "@/lib/utils";
import {
  PanelAttemptSummary,
  PanelFooter,
  PanelPrimaryButton,
  PanelSecondaryButton,
  PanelSection,
  SidePanel,
} from "@/components/ui/side-panel";

/**
 * RECOVERY CODES FROM THE APP (#1068, owner's decision of 19 September 2026, form B). Setup showed
 * ten codes once and offered a download; afterwards nothing said how many were left and a new set
 * meant a script on the server. This panel, behind the account menu beside Change password, does
 * the three things the issue names: how many are left (a count, never the codes), a new set —
 * behind the password AND the current authenticator code, the old set dead the moment the new one
 * exists — and the new codes shown once, with Copy and Download like at setup.
 *
 * Category B panel like the password one: two credentials typed, so it does not close on an
 * outside click, and the codes, once shown, stay until the reader closes it themselves.
 */
export function RecoveryCodesPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  /* REMOUNTED ON EVERY OPEN. The panel's state — the typed credentials, an error, the codes once
     shown — must not survive a close, and a reset effect that sets state is the shape the hooks
     lint refuses. A key does the same thing without an effect: a fresh instance per open. */
  return <RecoveryCodesBody key={open ? "open" : "closed"} open={open} onClose={onClose} />;
}

function RecoveryCodesBody({ open, onClose }: { open: boolean; onClose: () => void }) {
  const t = useT();
  const [status, setStatus] = useState<RecoveryCodesStatus | null>(null);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const { failures, attempt } = useAttemptSave();
  const waiting = useWaiting(busy);
  const passwordRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    authApi
      .recoveryCodesStatus()
      .then((s) => {
        if (!cancelled) setStatus(s);
      })
      .catch(() => {
        if (!cancelled) setStatus(null);
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  async function submit() {
    const ok = attempt([
      { ok: password.length > 0, message: t("auth.attemptCurrentRequired"), ref: passwordRef },
      { ok: /^\d{6,8}$/.test(code.trim()), message: t("auth.invalidCode"), ref: codeRef },
    ]);
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      const result = await authApi.regenerateRecoveryCodes(password, code.trim());
      setCodes(result.recovery_codes);
      setStatus({ remaining: result.recovery_codes.length, total: result.recovery_codes.length });
      setPassword("");
      setCode("");
    } catch (err) {
      if (signedOutOnEndedSession(err)) return;
      setError(
        err instanceof ApiError && err.status === 401
          ? t("auth.recoveryRegenerateRefused")
          : t("auth.genericError"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function copyCodes() {
    if (!codes) return;
    // Through `copyText`, never the Clipboard API itself: over plain http on the LAN there is
    // no clipboard object, and this button used to do nothing there and say nothing (#1379).
    if (await copyText(codes.join("\n") + "\n")) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } else {
      setCopyFailed(true);
      setTimeout(() => setCopyFailed(false), 1800);
    }
  }

  function downloadCodes() {
    if (!codes) return;
    const blob = new Blob([codes.join("\n") + "\n"], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "balance-recovery-codes.txt";
    a.click();
    URL.revokeObjectURL(url);
  }

  const fieldClass =
    "w-full rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[13px] py-[9px] text-[13px] text-text-primary outline-none transition-colors placeholder:text-text-muted focus:border-accent";

  return (
    <SidePanel
      open={open}
      onClose={onClose}
      eyebrow={t("header.account")}
      title={t("auth.recoveryPanelTitle")}
      meta={
        status
          ? t("auth.recoveryRemaining", { remaining: status.remaining, total: status.total })
          : t("auth.recoveryRemainingUnknown")
      }
      closeDisabled={busy}
      closeOnOutside={false}
      summary={<PanelAttemptSummary failures={failures} />}
      footer={
        <PanelFooter
          secondary={
            <PanelSecondaryButton onClick={onClose} disabled={busy}>
              {codes ? t("common.close") : t("common.cancel")}
            </PanelSecondaryButton>
          }
          primary={
            codes ? null : (
              <PanelPrimaryButton
                onClick={() => void submit()}
                disabled={busy}
                className={cn(waiting && "is-waiting")}
              >
                {t("auth.recoveryRegenerate")}
              </PanelPrimaryButton>
            )
          }
        />
      }
    >
      {codes ? (
        <PanelSection className="gap-[12px]">
          <p className="text-[13px] leading-[1.45] text-text-muted">{t("auth.recoverySubtitle")}</p>
          <div
            className="grid grid-cols-2 gap-2 rounded-card border border-border bg-bg-elevated p-4"
            data-testid="recovery-codes"
          >
            {codes.map((rc) => (
              <code key={rc} className="font-mono text-caption text-text-primary">
                {rc}
              </code>
            ))}
          </div>
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              className="btn-ghost justify-center"
              onClick={() => void copyCodes()}
            >
              {copied ? <Check size={14} className="text-income" /> : <Copy size={14} />}
              {copied
                ? t("common.copied")
                : copyFailed
                  ? t("common.copyFailed")
                  : t("auth.recoveryCopy")}
            </button>
            <button type="button" className="btn-ghost justify-center" onClick={downloadCodes}>
              <Download size={14} />
              {t("auth.recoveryDownload")}
            </button>
          </div>
        </PanelSection>
      ) : (
        <PanelSection className="gap-[16px]">
          <p className="text-[13px] leading-[1.45] text-text-muted">
            {t("auth.recoveryRegenerateWhat")}
          </p>
          <div className="flex flex-col gap-[6px]">
            <label className="label-micro" htmlFor="rc-password">
              {t("auth.currentPassword")}
            </label>
            <input
              ref={passwordRef}
              id="rc-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className={fieldClass}
            />
          </div>
          <div className="flex flex-col gap-[6px]">
            <label className="label-micro" htmlFor="rc-code">
              {t("auth.code")}
            </label>
            <input
              ref={codeRef}
              id="rc-code"
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              className={cn(fieldClass, "tabular")}
            />
          </div>
          {error && (
            <p className="text-[13px] text-danger" role="alert">
              {error}
            </p>
          )}
        </PanelSection>
      )}
    </SidePanel>
  );
}
