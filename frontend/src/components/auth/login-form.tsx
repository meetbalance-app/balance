"use client";

import { useState, useEffect, useRef } from "react";
import { ShieldCheck, KeyRound, ArrowLeft, Sparkles, Fingerprint } from "lucide-react";
import { WebAuthnError, startAuthentication } from "@simplewebauthn/browser";
import { ApiError, authApi } from "@/lib/api";
import { useAuth } from "@/lib/auth/context";
import { useT } from "@/lib/i18n/context";
import { setAppLockSessionUnlocked } from "@/lib/security/app-lock";
import { isPasskeyCancelled } from "@/lib/security/passkey-cancelled";

type Step = "password" | "totp";
type AuthenticationOptionsJSON = Parameters<typeof startAuthentication>[0]["optionsJSON"];

function errorMessage(err: unknown, t: ReturnType<typeof useT>): string {
  if (err instanceof ApiError) {
    if (err.status === 423) return t("auth.accountLocked");
    if (err.status === 429) return t("auth.tooManyAttempts");
    if (err.status === 401) return t("auth.invalidCredentials");
  }
  return t("auth.genericError");
}

export function LoginForm() {
  const t = useT();
  const { markAuthenticated, status: authStatus, signOutUnconfirmed } = useAuth();
  const isDemoInstance = authStatus?.demo_instance ?? false;
  const [step, setStep] = useState<Step>("password");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [challenge, setChallenge] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const totpInputRef = useRef<HTMLInputElement>(null);
  const usernameInputRef = useRef<HTMLInputElement>(null);

  // Delayed focus: give the layout time to settle before iOS shows the keyboard.
  // Direct autoFocus during a React state transition causes iOS to apply a
  // viewport transform simultaneously with the re-render, breaking position:fixed.
  useEffect(() => {
    const ref = step === "totp" ? totpInputRef : usernameInputRef;
    const id = setTimeout(() => ref.current?.focus(), 120);
    return () => clearTimeout(id);
  }, [step]);

  /* A DEMO VISITOR WHO SUBMITTED BEFORE THE STATUS ANSWERED (#2824) took the password route, as
     the form shows before that answer (#2822), and stood on the code step, which the demo account
     cannot pass. The answer that says demo takes them on into the demo. The submit does not wait
     for the answer instead: every other reader would wait on it again. */
  const demoFromCodeStep = useRef(false);
  useEffect(() => {
    if (step !== "totp" || !isDemoInstance || demoFromCodeStep.current) return;
    demoFromCodeStep.current = true;
    // Busy while it runs, as the submit is (#3000): the code step's own submit stays shut.
    setBusy(true);
    void (async () => {
      try {
        const res = await authApi.demoLogin();
        setAppLockSessionUnlocked(true);
        markAuthenticated(res.csrf_token, res.username);
      } catch (err) {
        // Back to the first step, where the next submit takes the demo route.
        demoFromCodeStep.current = false;
        setStep("password");
        setError(errorMessage(err, t));
      } finally {
        setBusy(false);
      }
    })();
  }, [step, isDemoInstance, markAuthenticated, t]);

  async function submitPassword(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (isDemoInstance) {
        const res = await authApi.demoLogin();
        // Mark app-lock as unlocked so the passkey prompt doesn't appear
        // immediately after a fresh password login.
        setAppLockSessionUnlocked(true);
        markAuthenticated(res.csrf_token, res.username);
        return;
      }
      const res = await authApi.login(username.trim(), password);
      setChallenge(res.challenge);
      // Reset iOS Safari viewport zoom BEFORE rendering the TOTP step.
      // The TOTP input has autoFocus — if the viewport is already zoomed from
      // the password field, iOS will keep it zoomed and break position:fixed.
      const viewportMeta = document.querySelector('meta[name="viewport"]');
      if (viewportMeta) {
        const original = viewportMeta.getAttribute("content") ?? "";
        viewportMeta.setAttribute("content", "width=device-width, initial-scale=1");
        requestAnimationFrame(() => viewportMeta.setAttribute("content", original));
      }
      setStep("totp");
    } catch (err) {
      setError(errorMessage(err, t));
    } finally {
      setBusy(false);
    }
  }

  async function submitTotp(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = useRecovery
        ? await authApi.loginTotp(challenge, undefined, code.trim())
        : await authApi.loginTotp(challenge, code.trim());
      // Mark app-lock as unlocked — user just proved identity with password+TOTP,
      // no need to immediately prompt for passkey unlock as well.
      setAppLockSessionUnlocked(true);
      markAuthenticated(res.csrf_token, res.username);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setError(t("auth.invalidCode"));
      } else {
        setError(errorMessage(err, t));
      }
    } finally {
      setBusy(false);
    }
  }

  async function loginWithPasskey() {
    setError(null);
    setBusy(true);
    try {
      const ceremony = await authApi.webauthnLoginOptions();
      const assertion = await startAuthentication({
        optionsJSON: ceremony.options as unknown as AuthenticationOptionsJSON,
        useBrowserAutofill: false,
      });
      const res = await authApi.webauthnLoginVerify(
        ceremony.challenge_id,
        assertion as unknown as Record<string, unknown>,
      );
      // The passkey (with user verification) is a complete login — no password/TOTP needed.
      setAppLockSessionUnlocked(true);
      markAuthenticated(res.csrf_token, res.username);
    } catch (err) {
      if (isPasskeyCancelled(err)) {
        // The reader dismissed the browser's passkey sheet — not an error. What arrives here is
        // simplewebauthn's WebAuthnError with the DOMException in `cause`, never the DOMException
        // itself, so the `instanceof DOMException` test that stood here never matched and every
        // dismissal read "Passkey sign-in failed" (#1145).
        setError(null);
      } else if (err instanceof WebAuthnError && err.code === "ERROR_INVALID_RP_ID") {
        // The passkey is bound to another address than the one this page was served from: the
        // derived RP ID moved under it (a proxy that rewrites Host, a new domain — #1116). The
        // sentence names WEBAUTHN_RP_ID, because "ask your administrator" sends nobody anywhere.
        setError(t("auth.passkeyRpIdMismatch"));
      } else if (err instanceof ApiError && err.status === 400) {
        setError(t("auth.noPasskey"));
      } else {
        setError(t("auth.passkeyFailed"));
      }
    } finally {
      setBusy(false);
    }
  }

  if (step === "totp") {
    return (
      <form onSubmit={submitTotp} className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <h1 className="font-display text-xl font-bold text-text-primary">
            {t("auth.twoFactorTitle")}
          </h1>
          <p className="text-caption text-text-muted">
            {useRecovery ? t("auth.recoveryCode") : t("auth.twoFactorSubtitle")}
          </p>
        </div>

        <label className="flex flex-col gap-1.5">
          <span className="text-caption font-medium text-text-secondary">
            {useRecovery ? t("auth.recoveryCode") : t("auth.code")}
          </span>
          <input
            ref={totpInputRef}
            className="input-base font-mono tracking-widest"
            style={{ fontSize: "16px" }}
            value={code}
            onChange={(e) => setCode(e.target.value)}
            autoComplete="one-time-code"
            inputMode={useRecovery ? "text" : "numeric"}
            required
          />
        </label>

        {error && <p className="text-caption text-danger">{error}</p>}

        <button type="submit" className="btn-primary justify-center" disabled={busy}>
          <ShieldCheck size={15} />
          {busy ? t("auth.finishing") : t("auth.verify")}
        </button>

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

        {/* A PASSKEY CONFIRMS THE PASSWORD LOGIN TOO (#1085, owner 20 September 2026: A). It runs
            the same ceremony the first step runs: the passkey demands user verification, so
            it is two factors on its own, and the password challenge above is simply left
            behind — the server is unchanged. The demo instance never reaches this step. */}
        <button
          type="button"
          onClick={loginWithPasskey}
          disabled={busy}
          className="inline-flex items-center justify-center gap-1.5 text-caption text-text-secondary transition-colors hover:text-text-primary"
        >
          <Fingerprint size={14} />
          {t("auth.confirmWithPasskey")}
        </button>

        <button
          type="button"
          className="inline-flex items-center justify-center gap-1.5 text-caption text-text-subtle hover:text-text-secondary transition-colors"
          onClick={() => {
            setStep("password");
            setCode("");
            setError(null);
          }}
        >
          <ArrowLeft size={13} />
          {t("auth.back")}
        </button>
      </form>
    );
  }

  return (
    <form onSubmit={submitPassword} className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <h1 className="font-display text-xl font-bold text-text-primary">{t("auth.loginTitle")}</h1>
        {!isDemoInstance && (
          <p className="text-caption text-text-muted">{t("auth.loginSubtitle")}</p>
        )}
      </div>

      {/* A sign-out the server did not confirm lands here too, and must not look like one it did
          (#2016): the session may still be valid. */}
      {signOutUnconfirmed && (
        <p
          role="alert"
          className="rounded-xl bg-danger-soft px-4 py-3 text-xs leading-[1.45] text-danger-text"
        >
          {t("auth.signOutUnconfirmed")}
        </p>
      )}

      {isDemoInstance && (
        <div className="flex items-center gap-2 rounded-xl border border-border bg-bg-surface px-4 py-3 text-xs text-text-secondary">
          <Sparkles size={13} className="shrink-0 text-text-muted" />
          <span>
            {(() => {
              const hint = t("auth.demoHint");
              return hint.split(/(demo|balance)/).map((part, i) =>
                part === "demo" || part === "balance" ? (
                  <strong key={i} className="font-semibold text-text-primary font-mono">
                    {part}
                  </strong>
                ) : (
                  part
                ),
              );
            })()}
          </span>
        </div>
      )}

      <label className="flex flex-col gap-1.5">
        <span className="text-caption font-medium text-text-secondary">{t("auth.username")}</span>
        <input
          ref={usernameInputRef}
          className="input-base"
          style={{ fontSize: "16px" }}
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="username"
          // Compared exactly, as setup took it: a phone keyboard must not capitalise or correct it.
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          required
        />
      </label>

      <label className="flex flex-col gap-1.5">
        <span className="text-caption font-medium text-text-secondary">{t("auth.password")}</span>
        <input
          type="password"
          className="input-base"
          style={{ fontSize: "16px" }}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="current-password"
          required
        />
      </label>

      {error && <p className="text-caption text-danger">{error}</p>}

      <button type="submit" className="btn-primary justify-center" disabled={busy}>
        <KeyRound size={15} />
        {busy ? t("auth.finishing") : t("auth.login")}
      </button>

      {!isDemoInstance && (
        <button
          type="button"
          onClick={loginWithPasskey}
          disabled={busy}
          className="inline-flex items-center justify-center gap-1.5 text-caption text-text-secondary transition-colors hover:text-text-primary"
        >
          <Fingerprint size={14} />
          {t("auth.signInWithPasskey")}
        </button>
      )}

      {/* Only where the hosting side runs a recovery page (FORGOT_PASSWORD_URL, Balance Cloud): a
          self-hosted box has no mail path, and its reset is an operator step on the host. */}
      {!isDemoInstance && authStatus?.forgot_password_url && (
        <a
          href={authStatus.forgot_password_url}
          className="text-center text-caption text-text-secondary transition-colors hover:text-text-primary"
        >
          {t("auth.forgotPassword")}
        </a>
      )}
    </form>
  );
}
