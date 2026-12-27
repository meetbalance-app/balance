"use client";

import { useRef, useState } from "react";

import { useAttemptSave } from "@/hooks/use-attempt-save";
import { useWaiting } from "@/hooks/use-waiting";
import { ApiError } from "@/lib/api";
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

type Props = {
  open: boolean;
  onClose: () => void;
  /** Makes the key with the two factors; rejects with the server's `ApiError`. */
  onConfirm: (currentPassword: string, totpCode: string) => Promise<void>;
};

/**
 * MAKING AN API KEY ASKS FIRST (#1584, the owner's decision of 26 September 2026). A key lets a
 * script in without the password or a code for as long as it exists, so an open session alone
 * was enough to leave a way in behind that outlived it. The server now wants the password and the
 * current authenticator code first — the step-up a new passkey asks for (#1353) — so this is the
 * passkey's panel: the same two fields, the same Category B rule (two credentials typed, so an
 * outside click does not close it), remounted on every open so nothing typed survives a close.
 *
 * A REFUSAL IS A 403 HERE, where the passkey's is a 401: this call goes through the app's own
 * request layer, and there a 401 means the session has ended and sends the reader to sign in. It
 * keeps the panel open with its sentence and clears the spent code. A name already taken — a
 * revoked key keeps its name until it is deleted — is said here too, because the name field is
 * behind the panel; anything else gets the generic sentence.
 */
export function ApiKeyStepUpPanel(props: Props) {
  return <ApiKeyStepUpBody key={props.open ? "open" : "closed"} {...props} />;
}

function ApiKeyStepUpBody({ open, onClose, onConfirm }: Props) {
  const t = useT();
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { failures, attempt } = useAttemptSave();
  const waiting = useWaiting(busy);
  const passwordRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);

  async function submit() {
    const ok = attempt([
      { ok: password.length > 0, message: t("auth.attemptCurrentRequired"), ref: passwordRef },
      { ok: /^\d{6,8}$/.test(code.trim()), message: t("auth.invalidCode"), ref: codeRef },
    ]);
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await onConfirm(password, code.trim());
    } catch (err) {
      // A stale CSRF token answers 403 too, and is no wrong password or code (#2146).
      if (
        err instanceof ApiError &&
        err.status === 403 &&
        !err.message.startsWith("CSRF token is missing or invalid.")
      ) {
        // A code works once; the next attempt needs the next one.
        setCode("");
        setError(t("settings.apiKeys.stepUpRefused"));
      } else if (err instanceof ApiError && err.status === 409) {
        setError(t("settings.apiKeys.nameTaken"));
      } else {
        setError(t("auth.genericError"));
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
      eyebrow={t("settings.apiKeys.title")}
      title={t("settings.apiKeys.stepUpTitle")}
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
              {t("settings.apiKeys.create")}
            </PanelPrimaryButton>
          }
        />
      }
    >
      <PanelSection className="gap-[16px]">
        <p className="text-[13px] leading-[1.45] text-text-muted">
          {t("settings.apiKeys.stepUpWhat")}
        </p>
        <div className="flex flex-col gap-[6px]">
          <label className="label-micro" htmlFor="ak-password">
            {t("auth.currentPassword")}
          </label>
          <input
            ref={passwordRef}
            id="ak-password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={fieldClass}
          />
        </div>
        <div className="flex flex-col gap-[6px]">
          <label className="label-micro" htmlFor="ak-code">
            {t("auth.code")}
          </label>
          <input
            ref={codeRef}
            id="ak-code"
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
