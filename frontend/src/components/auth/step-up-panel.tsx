"use client";

import { useId, useRef, useState } from "react";

import { useAttemptSave } from "@/hooks/use-attempt-save";
import { useWaiting } from "@/hooks/use-waiting";
import { ApiError, authApi, signedOutOnEndedSession } from "@/lib/api";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";
import {
  PanelAttemptSummary,
  PanelFooter,
  PanelPrimaryButton,
  PanelSecondaryButton,
  PanelSection,
  SidePanel,
} from "@/components/ui/side-panel";

/** The two factors a step-up asks for, as the lib functions and the API take them. */
export type StepUp = { currentPassword: string; totpCode: string };

type Props = {
  open: boolean;
  onClose: () => void;
  eyebrow: string;
  title: string;
  /** What the act does and why it asks first — the sentence above the two fields. */
  what: string;
  act: string;
  acting: string;
  /** Runs the act with the two factors; rejects with the server's `ApiError`. */
  onConfirm: (stepUp: StepUp) => Promise<void>;
  /** Anything but a refused password or code: the panel closes it over to the caller — or, when
      the caller answers with a sentence, stays open and shows it. */
  onFailed: (error: unknown) => string | void;
  /** The status the route refuses a wrong password or code with: 401 on the auth routes, 403 on a
      route the app's own request layer calls, where a 401 reads as an ended session. */
  refusedStatus?: number;
  refused?: string;
};

/**
 * THE STEP-UP PANEL: the password and the current authenticator code, asked before an act that
 * an open session alone should not be enough for. Adding a passkey opened it first (#1353,
 * `PasskeyStepUpPanel`); deleting one passkey, signing out everywhere and restoring a backup ask
 * the same (#1759), so this is that panel, not a copy of it.
 *
 * THE RECOVERY CODES' FORM: the same two fields, the same Category B rule — two credentials
 * typed, so an outside click does not close it — remounted on every open so nothing typed survives
 * a close. A refused password or code keeps it open with the sentence under the fields, and clears
 * the code, because a code works once; anything else goes to the caller, which has its own words
 * — and an act that failed without ending anything hands them back, to keep the panel open with
 * them (#2016).
 */
async function renewedMeanwhile(err: unknown): Promise<boolean> {
  if (!(err instanceof ApiError) || err.status !== 401) return false;
  if (!err.message.startsWith("Authentication required.")) return false;
  try {
    return (await authApi.status()).authenticated;
  } catch {
    return false;
  }
}

export function StepUpPanel(props: Props) {
  return <StepUpBody key={props.open ? "open" : "closed"} {...props} />;
}

function StepUpBody({
  open,
  onClose,
  eyebrow,
  title,
  what,
  act,
  acting,
  onConfirm,
  onFailed,
  refusedStatus = 401,
  refused,
}: Props) {
  const t = useT();
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { failures, attempt } = useAttemptSave();
  const waiting = useWaiting(busy);
  const passwordRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);
  const id = useId();

  async function submit() {
    const ok = attempt([
      { ok: password.length > 0, message: t("auth.attemptCurrentRequired"), ref: passwordRef },
      { ok: /^\d{6,8}$/.test(code.trim()), message: t("auth.invalidCode"), ref: codeRef },
    ]);
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await onConfirm({ currentPassword: password, totpCode: code.trim() });
    } catch (err) {
      // An ended session is no wrong password or code (#2114): the sign-in screen takes over,
      // unless another step-up in this session renewed it meanwhile and the status says so (#2166).
      if (await renewedMeanwhile(err)) {
        setCode("");
        setError(t("auth.stepUpSessionRenewed"));
        return;
      }
      if (signedOutOnEndedSession(err)) return;
      // Nor is a stale CSRF token, which a 403 route also answers with 403 (#2146).
      if (
        err instanceof ApiError &&
        err.status === refusedStatus &&
        !err.message.startsWith("CSRF token is missing or invalid.")
      ) {
        // A code works once; the next attempt needs the next one.
        setCode("");
        setError(refused ?? t("auth.stepUpRefused"));
      } else {
        const kept = onFailed(err);
        if (kept) {
          // Whether the failed attempt spent the code is not known; the next one takes the next.
          setCode("");
          setError(kept);
        }
      }
    } finally {
      setBusy(false);
    }
  }

  const fieldClass =
    "w-full rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[13px] py-[9px] text-[13px] text-text-primary outline-none transition-colors placeholder:text-text-muted focus:border-accent";

  return (
    <SidePanel
      open={open}
      onClose={onClose}
      eyebrow={eyebrow}
      title={title}
      closeDisabled={busy}
      closeOnOutside={false}
      summary={<PanelAttemptSummary failures={failures} />}
      footer={
        <PanelFooter
          secondary={
            <PanelSecondaryButton onClick={onClose} disabled={busy}>
              {t("common.cancel")}
            </PanelSecondaryButton>
          }
          primary={
            <PanelPrimaryButton
              onClick={() => void submit()}
              disabled={busy}
              className={cn(waiting && "is-waiting")}
            >
              {busy ? acting : act}
            </PanelPrimaryButton>
          }
        />
      }
    >
      <PanelSection className="gap-[16px]">
        <p className="text-[13px] leading-[1.45] text-text-muted">{what}</p>
        <div className="flex flex-col gap-[6px]">
          <label className="label-micro" htmlFor={`${id}-password`}>
            {t("auth.currentPassword")}
          </label>
          <input
            ref={passwordRef}
            id={`${id}-password`}
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={fieldClass}
          />
        </div>
        <div className="flex flex-col gap-[6px]">
          <label className="label-micro" htmlFor={`${id}-code`}>
            {t("auth.code")}
          </label>
          <input
            ref={codeRef}
            id={`${id}-code`}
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
    </SidePanel>
  );
}
