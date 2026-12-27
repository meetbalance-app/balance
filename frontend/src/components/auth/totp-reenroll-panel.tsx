"use client";

import { useRef, useState } from "react";
import { Check, Copy } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";

import { useAttemptSave } from "@/hooks/use-attempt-save";
import { useWaiting } from "@/hooks/use-waiting";
import { ApiError, authApi, signedOutOnEndedSession } from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { useT } from "@/lib/i18n/context";
import type { TotpReenrollBeginResponse } from "@/lib/types";
import { cn } from "@/lib/utils";
import {
  PanelAttemptSummary,
  PanelFooter,
  PanelPrimaryButton,
  PanelSecondaryButton,
  PanelSection,
  SidePanel,
} from "@/components/ui/side-panel";
import { SignOutOtherDevicesOffer } from "./sign-out-other-devices";

/**
 * A NEW AUTHENTICATOR FROM THE APP (#1235). Until now a new phone meant `scripts.reset_2fa` on
 * the server, which drops the whole install back to the setup wizard. This panel, behind the
 * account menu beside Recovery codes (the place #1068 chose for the other half of two-step
 * verification), does what the issue names: behind the password and the current code — or a
 * recovery code where the old phone is gone — a new QR and its text; the old authenticator keeps
 * working until the first code from the new one is right, so nobody is locked out between
 * scanning and confirming; the passkeys stay. The pending secret rides in a server-signed token
 * with a ten-minute life, so a panel left open past that is refused in words and starts again.
 * Once confirmed, it offers to sign out everywhere (#2028): the other devices stay signed in.
 *
 * Category B panel like the recovery-codes one: credentials typed, so it does not close on an
 * outside click, and it remounts per open so nothing typed — least of all the new secret —
 * survives a close.
 */
export function TotpReenrollPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  return <TotpReenrollBody key={open ? "open" : "closed"} open={open} onClose={onClose} />;
}

type Step = "credentials" | "enroll" | "done";

function TotpReenrollBody({ open, onClose }: { open: boolean; onClose: () => void }) {
  const t = useT();
  const [step, setStep] = useState<Step>("credentials");
  const [password, setPassword] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [code, setCode] = useState("");
  const [recoveryCode, setRecoveryCode] = useState("");
  const [begun, setBegun] = useState<TotpReenrollBeginResponse | null>(null);
  const [firstCode, setFirstCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const { failures, attempt } = useAttemptSave();
  const waiting = useWaiting(busy);
  const passwordRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);
  const firstCodeRef = useRef<HTMLInputElement>(null);

  async function begin() {
    const ok = attempt([
      { ok: password.length > 0, message: t("auth.attemptCurrentRequired"), ref: passwordRef },
      useRecovery
        ? {
            ok: recoveryCode.trim().length > 0,
            message: t("auth.attemptRecoveryRequired"),
            ref: codeRef,
          }
        : { ok: /^\d{6,8}$/.test(code.trim()), message: t("auth.invalidCode"), ref: codeRef },
    ]);
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      const result = await authApi.totpReenrollBegin(
        password,
        useRecovery ? undefined : code.trim(),
        useRecovery ? recoveryCode.trim() : undefined,
      );
      setBegun(result);
      setStep("enroll");
      setPassword("");
      setCode("");
      setRecoveryCode("");
    } catch (err) {
      if (signedOutOnEndedSession(err)) return;
      setError(
        err instanceof ApiError && err.status === 401
          ? t("auth.twoStepBeginRefused")
          : t("auth.genericError"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    if (!begun) return;
    const ok = attempt([
      { ok: /^\d{6,8}$/.test(firstCode.trim()), message: t("auth.invalidCode"), ref: firstCodeRef },
    ]);
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await authApi.totpReenrollConfirm(begun.token, firstCode.trim());
      setStep("done");
      setBegun(null);
      setFirstCode("");
    } catch (err) {
      if (signedOutOnEndedSession(err)) return;
      setError(
        err instanceof ApiError && err.status === 401
          ? t("auth.twoStepConfirmRefused")
          : t("auth.genericError"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function copySecret() {
    if (!begun) return;
    // Through `copyText`: over plain http on the LAN the Clipboard API does not exist, and a
    // key that did not reach the clipboard has to say so while it is on screen (#1379).
    if (await copyText(begun.secret)) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } else {
      setCopyFailed(true);
      setTimeout(() => setCopyFailed(false), 1800);
    }
  }

  const fieldClass =
    "w-full rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[13px] py-[9px] text-[13px] text-text-primary outline-none transition-colors placeholder:text-text-muted focus:border-accent";

  const meta =
    step === "credentials"
      ? t("auth.twoStepMetaCredentials")
      : step === "enroll"
        ? t("auth.twoStepMetaEnroll")
        : t("auth.twoStepMetaDone");

  return (
    <SidePanel
      open={open}
      onClose={onClose}
      eyebrow={t("header.account")}
      title={t("auth.twoStepPanelTitle")}
      meta={meta}
      closeDisabled={busy}
      closeOnOutside={false}
      summary={<PanelAttemptSummary failures={failures} />}
      footer={
        <PanelFooter
          secondary={
            <PanelSecondaryButton onClick={onClose} disabled={busy}>
              {step === "done" ? t("common.close") : t("common.cancel")}
            </PanelSecondaryButton>
          }
          primary={
            step === "credentials" ? (
              <PanelPrimaryButton
                onClick={() => void begin()}
                disabled={busy}
                className={cn(waiting && "is-waiting")}
              >
                {t("auth.twoStepBegin")}
              </PanelPrimaryButton>
            ) : step === "enroll" ? (
              <PanelPrimaryButton
                onClick={() => void confirm()}
                disabled={busy}
                className={cn(waiting && "is-waiting")}
              >
                {t("auth.twoStepConfirm")}
              </PanelPrimaryButton>
            ) : null
          }
        />
      }
    >
      {step === "done" ? (
        <PanelSection className="gap-[12px]">
          <p className="text-[13px] leading-[1.45] text-text-primary" data-testid="two-step-done">
            {t("auth.twoStepDone")}
          </p>
          <SignOutOtherDevicesOffer />
        </PanelSection>
      ) : step === "enroll" && begun ? (
        <PanelSection className="gap-[16px]">
          <p className="text-[13px] leading-[1.45] text-text-muted" data-testid="two-step-enroll">
            {t("auth.twoStepScan")}
          </p>
          <div className="flex justify-center rounded-card border border-border bg-[color:rgb(var(--c-card-bg))] p-4">
            <QRCodeSVG value={begun.provisioning_uri} size={176} />
          </div>
          <div className="flex flex-col gap-[6px]">
            <span className="label-micro">{t("auth.manualSecret")}</span>
            <button
              type="button"
              onClick={() => void copySecret()}
              className="flex items-center justify-between gap-2 rounded-input border border-border bg-bg-elevated px-3 py-2 text-left transition-colors hover:border-border-strong"
            >
              <code
                className="font-mono text-caption tracking-wider text-text-primary break-all"
                data-testid="two-step-secret"
              >
                {begun.secret}
              </code>
              {copied ? (
                <Check size={14} className="text-income" />
              ) : copyFailed ? (
                <span className="shrink-0 text-caption text-warn">{t("common.copyFailed")}</span>
              ) : (
                <Copy size={14} className="text-text-subtle" />
              )}
            </button>
          </div>
          <div className="flex flex-col gap-[6px]">
            <label className="label-micro" htmlFor="ts-first-code">
              {t("auth.enrollConfirm")}
            </label>
            <input
              ref={firstCodeRef}
              id="ts-first-code"
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              value={firstCode}
              onChange={(e) => setFirstCode(e.target.value)}
              className={cn(fieldClass, "tabular")}
            />
          </div>
          {error && (
            <p className="text-[13px] text-danger" role="alert">
              {error}
            </p>
          )}
        </PanelSection>
      ) : (
        <PanelSection className="gap-[16px]">
          <p className="text-[13px] leading-[1.45] text-text-muted">{t("auth.twoStepWhat")}</p>
          <div className="flex flex-col gap-[6px]">
            <label className="label-micro" htmlFor="ts-password">
              {t("auth.currentPassword")}
            </label>
            <input
              ref={passwordRef}
              id="ts-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className={fieldClass}
            />
          </div>
          {useRecovery ? (
            <div className="flex flex-col gap-[6px]">
              <label className="label-micro" htmlFor="ts-recovery">
                {t("auth.recoveryCode")}
              </label>
              <input
                ref={codeRef}
                id="ts-recovery"
                type="text"
                autoComplete="off"
                value={recoveryCode}
                onChange={(e) => setRecoveryCode(e.target.value)}
                className={cn(fieldClass, "font-mono")}
              />
            </div>
          ) : (
            <div className="flex flex-col gap-[6px]">
              <label className="label-micro" htmlFor="ts-code">
                {t("auth.code")}
              </label>
              <input
                ref={codeRef}
                id="ts-code"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                className={cn(fieldClass, "tabular")}
              />
            </div>
          )}
          {/* The old phone gone: the same route, a recovery code in place of the code — the
              login already accepts one, and so does the begin step. */}
          <button
            type="button"
            className="self-start text-caption text-text-muted transition-colors hover:text-text-primary"
            onClick={() => {
              setUseRecovery((v) => !v);
              setError(null);
            }}
            data-testid="two-step-toggle-factor"
          >
            {useRecovery ? t("auth.useAuthenticator") : t("auth.twoStepOldPhoneGone")}
          </button>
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
