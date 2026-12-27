"use client";

import { useEffect, useRef, useState } from "react";
import { KeyRound, Loader2 } from "lucide-react";
import { ApiError, authApi } from "@/lib/api";
import { useT } from "@/lib/i18n/context";
import { forgetResetToken, resetToken } from "@/lib/auth/reset-token";
import { holdSetupToken } from "@/lib/auth/setup-token";
import type { PasswordResetCheckResponse } from "@/lib/types";

/**
 * THE RESET LINK'S PAGE. The hosting side mailed `/reset-password#token=...`; this page asks the
 * server what the token resets (`check`), then takes a new password, and the second factor only
 * when the server says the link asks it (a `password` link on an account with 2FA). A `full` link
 * resets 2FA too: the setup wizard enrols it again after the next load of the app, and the spent
 * link's token goes with the tab as its setup token, which the server takes for an hour (#2628).
 *
 * Every link that cannot be used reads the same (the server tells nothing more), and the token is
 * dropped from the tab once it is refused or spent.
 */

type State =
  | { kind: "checking" }
  | { kind: "invalid" }
  | { kind: "form"; link: PasswordResetCheckResponse }
  | { kind: "done"; scope: PasswordResetCheckResponse["scope"] };

const MIN_LENGTH = 12;
const MAX_LENGTH = 256;
const INVALID_LINK = "password_reset.invalid_link";

export function ResetPasswordForm() {
  const t = useT();
  const [state, setState] = useState<State>({ kind: "checking" });
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [code, setCode] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const passwordRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const token = resetToken();
    let live = true;
    // No token is the same refusal as a token the server refuses: one sentence, nothing asked.
    (token ? authApi.passwordResetCheck(token) : Promise.reject(null))
      .then((link) => {
        if (live) setState({ kind: "form", link });
      })
      .catch((err: unknown) => {
        if (!live) return;
        if (err instanceof ApiError && err.code === INVALID_LINK) forgetResetToken();
        setState({ kind: "invalid" });
      });
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    if (state.kind !== "form") return;
    // Delayed for iOS (as the sign-in form), and only while the reader has not gone to a field.
    const id = setTimeout(() => {
      const active = document.activeElement;
      if (!active || active === document.body) passwordRef.current?.focus();
    }, 120);
    return () => clearTimeout(id);
  }, [state.kind]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (state.kind !== "form") return;
    const token = resetToken();
    if (!token) {
      setState({ kind: "invalid" });
      return;
    }
    // In code points and without the spaces around it, as the server counts.
    const characters = Array.from(password.trim()).length;
    if (characters < MIN_LENGTH) return setError(t("auth.passwordTooShort"));
    if (Array.from(password).length > MAX_LENGTH) return setError(t("auth.passwordTooLong"));
    if (password !== repeat) return setError(t("auth.attemptNoMatch"));
    const factor = code.trim();
    if (state.link.needs_second_factor && !factor) return setError(t("passwordReset.codeRequired"));

    setError(null);
    setBusy(true);
    try {
      await authApi.passwordReset({
        token,
        new_password: password,
        ...(state.link.needs_second_factor
          ? useRecovery
            ? { recovery_code: factor }
            : { totp_code: factor }
          : {}),
      });
      if (state.link.scope === "full") {
        // Kept only where the wizard that follows asks a setup token (#2628): elsewhere it opens on
        // the password alone, so the browser keeps no copy. A status that cannot be read keeps it,
        // since without it a hosted owner could not finish setup; the server bounds it either way.
        let asked = true;
        try {
          asked = (await authApi.status()).setup_token_required !== false;
        } catch {
          /* unread: kept */
        }
        if (asked) holdSetupToken(token);
      }
      forgetResetToken();
      setPassword("");
      setRepeat("");
      setCode("");
      setState({ kind: "done", scope: state.link.scope });
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      const refusal = err instanceof ApiError ? err.code : undefined;
      if (refusal === INVALID_LINK) {
        forgetResetToken();
        setState({ kind: "invalid" });
        return;
      }
      // A code works once; the next attempt needs the next one.
      if (status === 401) setCode("");
      setError(
        refusal === "password.common"
          ? t("auth.passwordCommon")
          : refusal === "password.guessable"
            ? t("auth.passwordGuessable")
            : refusal === "password.short"
              ? t("auth.passwordShortWithoutSpaces")
              : refusal === "password_reset.second_factor_required"
                ? t("passwordReset.codeRequired")
                : status === 401
                  ? t("auth.invalidCode")
                  : status === 423
                    ? t("auth.accountLocked")
                    : status === 429
                      ? t("auth.tooManyAttempts")
                      : t("auth.genericError"),
      );
    } finally {
      setBusy(false);
    }
  }

  if (state.kind === "checking") {
    return (
      <div className="flex items-center justify-center gap-2 text-caption text-text-muted">
        <Loader2 size={16} className="animate-spin text-accent" />
        <span>{t("passwordReset.checking")}</span>
      </div>
    );
  }

  if (state.kind === "invalid") {
    return (
      <div className="flex flex-col gap-4">
        <h1 className="font-display text-xl font-bold text-text-primary">
          {t("passwordReset.title")}
        </h1>
        <p role="alert" className="text-caption text-danger">
          {t("passwordReset.invalid")}
        </p>
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- a full load on purpose: the auth status changed under this tab, and the gate reads it afresh (sign-in or setup wizard). */}
        <a href="/" className="btn-ghost justify-center">
          {t("auth.login")}
        </a>
      </div>
    );
  }

  if (state.kind === "done") {
    return (
      <div className="flex flex-col gap-4">
        <h1 className="font-display text-xl font-bold text-text-primary">
          {t("passwordReset.doneTitle")}
        </h1>
        <p className="text-caption text-text-muted">
          {state.scope === "full" ? t("passwordReset.doneSetup") : t("passwordReset.doneSignIn")}
        </p>
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- a full load on purpose: the auth status changed under this tab, and the gate reads it afresh (sign-in or setup wizard). */}
        <a href="/" className="btn-primary justify-center">
          {state.scope === "full" ? t("passwordReset.continue") : t("auth.login")}
        </a>
      </div>
    );
  }

  const { link } = state;
  return (
    <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
      <div className="flex flex-col gap-1">
        <h1 className="font-display text-xl font-bold text-text-primary">
          {t("passwordReset.title")}
        </h1>
        <p className="text-caption text-text-muted">
          {link.scope === "full"
            ? t("passwordReset.resetsTwoFactor")
            : link.needs_second_factor
              ? t("passwordReset.keepsTwoFactor")
              : null}{" "}
          {t("passwordReset.signsOut")}
        </p>
      </div>

      <label className="flex flex-col gap-1.5">
        <span className="text-caption font-medium text-text-secondary">
          {t("auth.newPassword")}
        </span>
        <input
          ref={passwordRef}
          type="password"
          className="input-base"
          style={{ fontSize: "16px" }}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="new-password"
          required
        />
      </label>

      <label className="flex flex-col gap-1.5">
        <span className="text-caption font-medium text-text-secondary">
          {t("auth.repeatNewPassword")}
        </span>
        <input
          type="password"
          className="input-base"
          style={{ fontSize: "16px" }}
          value={repeat}
          onChange={(e) => setRepeat(e.target.value)}
          autoComplete="new-password"
          required
        />
      </label>

      {link.needs_second_factor && (
        <>
          <label className="flex flex-col gap-1.5">
            <span className="text-caption font-medium text-text-secondary">
              {useRecovery ? t("auth.recoveryCode") : t("auth.code")}
            </span>
            <input
              className="input-base font-mono tracking-widest"
              style={{ fontSize: "16px" }}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              autoComplete="one-time-code"
              inputMode={useRecovery ? "text" : "numeric"}
              required
            />
          </label>
          <button
            type="button"
            className="text-caption text-text-muted hover:text-text-primary transition-colors"
            onClick={() => {
              setUseRecovery((v) => !v);
              setCode("");
              setError(null);
            }}
          >
            {useRecovery ? t("auth.useAuthenticator") : t("auth.useRecoveryCode")}
          </button>
        </>
      )}

      {error && (
        <p role="alert" className="text-caption text-danger">
          {error}
        </p>
      )}

      <button type="submit" className="btn-primary justify-center" disabled={busy}>
        <KeyRound size={15} />
        {busy ? t("passwordReset.saving") : t("passwordReset.submit")}
      </button>
    </form>
  );
}
