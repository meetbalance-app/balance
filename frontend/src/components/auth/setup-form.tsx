"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { QRCodeSVG } from "qrcode.react";
import { ShieldCheck, ArrowRight, Download, Copy, Check } from "lucide-react";
import { ApiError, api, authApi, setCsrfToken } from "@/lib/api";
import { useAuth } from "@/lib/auth/context";
import {
  captureSetupToken,
  forgetSetupToken,
  renewSetupGrant,
  setupTokenRefused,
} from "@/lib/auth/setup-token";
import { copyText } from "@/lib/clipboard";
import { COUNTRY_CODES } from "@/lib/countries";
import { adoptInstallationRegion } from "@/hooks/queries/region";
import { RecoveryKeyShown } from "@/components/auth/recovery-key-shown";
import { useT } from "@/lib/i18n/context";
import { getActiveLanguageTag } from "@/lib/i18n/runtime";
import { DEFAULT_REGION } from "@/lib/installation-region";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

type Step = "credentials" | "enroll" | "recovery" | "recoveryKey";

const MIN_PASSWORD = 12;
const MAX_PASSWORD = 256;

/**
 * WHERE THIS INSTALLATION IS, guessed from the browser that sets it up (#1799): its time zone, and
 * the country of its language tag ("en-US" is the United States, a bare "nl" the Netherlands).
 * Only a first guess — both are chosen on the form, and changed later in Settings → Region.
 */
function browserZones(): string[] {
  try {
    return Intl.supportedValuesOf("timeZone");
  } catch {
    return [DEFAULT_REGION.timeZone];
  }
}

function guessRegion(zones: string[]): { country: string; timezone: string } {
  let timezone = DEFAULT_REGION.timeZone;
  let country = DEFAULT_REGION.country;
  try {
    const own = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (own && zones.includes(own)) timezone = own;
    const guess = new Intl.Locale(navigator.language).maximize().region;
    if (guess && (COUNTRY_CODES as readonly string[]).includes(guess)) country = guess;
  } catch {
    // A browser that cannot say: the defaults.
  }
  return { country, timezone };
}

/**
 * A refused setup token's sentence: a reset link's grant that ended asks for a new reset link
 * (#2628). Both refusals end it: where no setup token is configured, a link whose grant ran is let
 * through, so a `token_not_configured` sent with one says its grant is over too.
 */
function tokenRefusalMessage(err: ApiError): string {
  return (err.code === "setup.token_required" || err.code === "setup.token_not_configured") &&
    setupTokenRefused()
    ? "auth.setupResetLinkEnded"
    : "auth.setupTokenRequired";
}

/** A 429's sentence: the account's setup brake names its wait (`Retry-After`, #2628). */
function brakeMessage(err: ApiError, t: ReturnType<typeof useT>): string {
  if (err.code === "setup.account_braked" && err.retryAfter) {
    return t("auth.setupAccountBraked", { minutes: Math.max(1, Math.ceil(err.retryAfter / 60)) });
  }
  return t("auth.tooManyAttempts");
}

export function SetupForm() {
  const t = useT();
  const { refresh, status } = useAuth();
  /* A HOSTED BALANCE (launch audit, hosted onboarding; #2903): before a session the screen has no
     config to read, so the status says whether the installation is hosted (`hosted`, the one
     deployment fact it shows), and names the hosting side's recovery page where there is one
     (`forgot_password_url`, as the sign-in form reads it). A hosted reader runs no server, so the
     texts that send them to its `.env` or to `reset_2fa` say what is theirs; every hosted text
     follows the flag alone, and a status without it is a self-hosted one. */
  const hosted = status?.hosted === true;
  const forgotPasswordUrl = status?.forgot_password_url ?? null;
  const [passwordRefused, setPasswordRefused] = useState(false);
  const [step, setStep] = useState<Step>("credentials");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [secret, setSecret] = useState("");
  const [uri, setUri] = useState("");
  const [code, setCode] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);
  /* THE BACKUPS' RECOVERY KEY (#2081): in the confirm's answer, never in install.sh's output; null
     when the installation had one already. Held here only until the screen closes. */
  const [recoveryKey, setRecoveryKey] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [codesCopied, setCodesCopied] = useState(false);
  const [secretCopyFailed, setSecretCopyFailed] = useState(false);
  const [codesCopyFailed, setCodesCopyFailed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const queryClient = useQueryClient();
  const zones = useMemo(() => browserZones(), []);
  const [place, setPlace] = useState(() => guessRegion(zones));
  const countries = useMemo(() => {
    const tag = getActiveLanguageTag();
    let names: Intl.DisplayNames | null = null;
    try {
      names = new Intl.DisplayNames([tag], { type: "region" });
    } catch {
      names = null;
    }
    return COUNTRY_CODES.map((code) => ({ code, name: names?.of(code) ?? code })).sort((a, b) =>
      a.name.localeCompare(b.name, tag),
    );
  }, []);

  // The welcome link's setup token leaves the address bar as soon as the form shows (#2467).
  useEffect(() => {
    captureSetupToken();
  }, []);

  /* EACH STEP OPENS AT ITS TOP. On a phone the sign-in shell is its own scroll box (`AuthShell`),
     and the button that moves on sits at the bottom of the step before: without this, step 2 opened
     where step 1 was left, below its title and its QR code. */
  useEffect(() => {
    document.querySelector("[data-auth-shell]")?.scrollTo(0, 0);
  }, [step]);

  /* LEAVING FROM THE CODES OR THE KEY IS ASKED ABOUT FIRST. The account is set up and signed in
     from step 2 on, so a reload, a closed tab or the back button here opens the app at the next
     start and never this screen again: the codes and the key it shows once would be gone without
     a word. The browser asks in its own words; Safari on a phone does not ask at all. */
  const showsWhatIsShownOnce = step === "recovery" || step === "recoveryKey";
  useEffect(() => {
    if (!showsWhatIsShownOnce) return;
    const ask = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [showsWhatIsShownOnce]);

  /* THE PLACE IS WRITTEN ONCE THE SESSION EXISTS: `/region` is behind the sign-in. The session
     comes with the confirmed code, so the place is written right then, with the session's token
     read from `/auth/me` — not after the last step, which a reload or a closed tab never reaches.
     The last step writes it only when that did not land. A refusal keeps the defaults, which
     Settings → Region changes. */
  const placeSaved = useRef(false);
  async function savePlace() {
    try {
      const saved = await api.region.write(place);
      placeSaved.current = true;
      queryClient.setQueryData(["region"], saved);
      adoptInstallationRegion(saved);
    } catch {
      // The installation keeps the Netherlands and Amsterdam; Settings → Region says so.
    }
  }

  async function submitCredentials(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setPasswordRefused(false);
    // In code points, as the server counts: an emoji is one character, not two (#2049).
    const length = Array.from(password).length;
    if (length < MIN_PASSWORD) {
      setError(t("auth.passwordTooShort"));
      return;
    }
    if (length > MAX_PASSWORD) {
      setError(t("auth.passwordTooLong"));
      return;
    }
    if (password !== confirm) {
      setError(t("auth.passwordMismatch"));
      return;
    }
    setBusy(true);
    try {
      const res = await authApi.setup(username.trim(), password);
      // A reset link's grant counts its hour from this step again, as the server does (#2628).
      renewSetupGrant();
      setSecret(res.secret);
      setUri(res.provisioning_uri);
      setStep("enroll");
    } catch (err) {
      // An account is already there — a first run cut short, or one a 2FA reset dropped back
      // here — and the server restarts setup only for its own password (#1614).
      if (err instanceof ApiError && err.status === 401) {
        // A hosted reader without the recovery page asks whoever runs this Balance (#2903).
        setError(
          t(
            !hosted
              ? "auth.setupPasswordRefused"
              : forgotPasswordUrl
                ? "auth.setupPasswordRefusedHosted"
                : "auth.setupPasswordRefusedHostedNoLink",
          ),
        );
        setPasswordRefused(true);
      } else if (
        err instanceof ApiError &&
        (err.code === "setup.token_required" || err.code === "setup.token_not_configured")
      ) {
        // A hosted installation opens setup to its welcome link only (#2467), and stays closed
        // when the hosting side configured no token (#2230): either way, ask whoever runs it. A
        // spent reset link's grant that ended asks for a new reset link instead (#2628).
        setError(t(tokenRefusalMessage(err)));
      } else if (err instanceof ApiError && err.code === "setup.token_expired") {
        // The welcome link ran out while the form was open (#2623): the host mails a new one.
        setError(t("auth.setupLinkExpired"));
      } else if (err instanceof ApiError && err.status === 409) {
        // Another tab or browser created the one account first (#2623): sign in with that one.
        setError(t("auth.setupAlreadyClaimed"));
      } else if (err instanceof ApiError && err.code === "password.common") {
        setError(t("auth.passwordCommon"));
      } else if (err instanceof ApiError && err.code === "password.guessable") {
        setError(t("auth.passwordGuessable"));
      } else if (err instanceof ApiError && err.code === "password.short") {
        setError(t("auth.passwordShortWithoutSpaces"));
      } else if (err instanceof ApiError && err.code === "username.spelled_by_password") {
        // That account's password spells the new name: another name, since no other password does.
        setError(t("auth.usernameSpelledByPassword"));
      } else if (err instanceof ApiError && err.status === 423) {
        setError(t("auth.accountLocked"));
      } else if (err instanceof ApiError && err.status === 429) {
        setError(brakeMessage(err, t));
      } else if (err instanceof ApiError && err.code === "setup.database_unsupported") {
        setError(t("auth.setupDatabaseUnsupported"));
      } else {
        setError(t("auth.genericError"));
      }
    } finally {
      setBusy(false);
    }
  }

  async function submitEnroll(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await authApi.setupConfirm(username.trim(), password, code.trim());
      // The account exists now and its password guards setup: the token opens nothing any more.
      forgetSetupToken();
      void authApi.me().then(
        (signedIn) => {
          setCsrfToken(signedIn.csrf_token);
          return savePlace();
        },
        () => undefined,
      );
      setRecoveryCodes(res.recovery_codes);
      setRecoveryKey(res.recovery_key ?? null);
      setStep("recovery");
    } catch (err) {
      if (err instanceof ApiError && err.status === 400) {
        setError(t("auth.invalidCode"));
      } else if (
        err instanceof ApiError &&
        (err.code === "setup.token_required" || err.code === "setup.token_not_configured")
      ) {
        setError(t(tokenRefusalMessage(err)));
      } else if (err instanceof ApiError && err.code === "setup.token_expired") {
        setError(t("auth.setupLinkExpired"));
      } else if (err instanceof ApiError && err.status === 409) {
        // Another window confirmed first; its recovery codes stand, this one has none (#2623).
        setError(t("auth.setupAlreadyClaimed"));
      } else if (err instanceof ApiError && err.status === 423) {
        setError(t("auth.accountLocked"));
      } else if (err instanceof ApiError && err.status === 429) {
        // The code step spends from the sign-in's brakes since #1614.
        setError(brakeMessage(err, t));
      } else if (err instanceof ApiError && err.code === "setup.database_unsupported") {
        setError(t("auth.setupDatabaseUnsupported"));
      } else {
        setError(t("auth.genericError"));
      }
    } finally {
      setBusy(false);
    }
  }

  function downloadCodes() {
    const blob = new Blob([recoveryCodes.join("\n") + "\n"], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "balance-recovery-codes.txt";
    a.click();
    URL.revokeObjectURL(url);
  }

  /* THE COPY BUTTON ON THE CODES (#1068, form B): the download is one way out, the clipboard is
     the other — a password manager takes a paste, not a file. Same feedback as the secret's. */
  async function copyCodes() {
    // Through `copyText`: the Clipboard API does not exist over plain http on the LAN, and
    // both copy buttons here did nothing there and said nothing (#1379).
    if (await copyText(recoveryCodes.join("\n") + "\n")) {
      setCodesCopied(true);
      setTimeout(() => setCodesCopied(false), 1500);
    } else {
      setCodesCopyFailed(true);
      setTimeout(() => setCodesCopyFailed(false), 1800);
    }
  }

  async function copySecret() {
    if (await copyText(secret)) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } else {
      setSecretCopyFailed(true);
      setTimeout(() => setSecretCopyFailed(false), 1800);
    }
  }

  /* The button comes back when the refresh changed nothing: a refresh that could not reach the
     server keeps the status it had, and this screen with it. */
  async function finish() {
    setBusy(true);
    try {
      await refresh();
      if (!placeSaved.current) await savePlace();
    } finally {
      setBusy(false);
    }
  }

  if (step === "recoveryKey") {
    return (
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <span className="text-caption text-text-subtle">
            {t("auth.step", { current: 4, total: 4 })}
          </span>
          <h1 className="font-display text-xl font-bold text-text-primary">
            {t("auth.recoveryKeyTitle")}
          </h1>
          <p className="text-caption text-text-muted">
            {recoveryKey
              ? t(hosted ? "auth.recoveryKeySubtitleHosted" : "auth.recoveryKeySubtitle")
              : t("auth.recoveryKeyKept")}
          </p>
        </div>

        {recoveryKey && <RecoveryKeyShown recoveryKey={recoveryKey} hosted={hosted} />}

        <button
          type="button"
          className="btn-primary justify-center"
          disabled={busy}
          onClick={() => void finish()}
        >
          <ShieldCheck size={15} />
          {busy
            ? t("auth.finishing")
            : recoveryKey
              ? t("auth.recoveryKeyConfirm")
              : t("auth.continue")}
        </button>
      </div>
    );
  }

  if (step === "recovery") {
    return (
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <span className="text-caption text-text-subtle">
            {t("auth.step", { current: 3, total: 4 })}
          </span>
          <h1 className="font-display text-xl font-bold text-text-primary">
            {t("auth.recoveryTitle")}
          </h1>
          <p className="text-caption text-text-muted">{t("auth.recoverySubtitle")}</p>
        </div>

        <div className="grid grid-cols-2 gap-2 rounded-card border border-border bg-bg-elevated p-4">
          {recoveryCodes.map((rc) => (
            <code key={rc} className="font-mono text-caption text-text-primary">
              {rc}
            </code>
          ))}
        </div>

        <div className="grid grid-cols-2 gap-2">
          <button type="button" className="btn-ghost justify-center" onClick={copyCodes}>
            {codesCopied ? <Check size={14} className="text-income" /> : <Copy size={14} />}
            {codesCopied
              ? t("common.copied")
              : codesCopyFailed
                ? t("common.copyFailed")
                : t("auth.recoveryCopy")}
          </button>
          <button type="button" className="btn-ghost justify-center" onClick={downloadCodes}>
            <Download size={14} />
            {t("auth.recoveryDownload")}
          </button>
        </div>

        <button
          type="button"
          className="btn-primary justify-center"
          onClick={() => setStep("recoveryKey")}
        >
          <ShieldCheck size={15} />
          {t("auth.recoveryConfirm")}
        </button>
      </div>
    );
  }

  if (step === "enroll") {
    return (
      <form onSubmit={submitEnroll} className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <span className="text-caption text-text-subtle">
            {t("auth.step", { current: 2, total: 4 })}
          </span>
          <h1 className="font-display text-xl font-bold text-text-primary">
            {t("auth.enrollTitle")}
          </h1>
          <p className="text-caption text-text-muted">{t("auth.scanQr")}</p>
        </div>

        <div className="flex justify-center rounded-card border border-border bg-[color:rgb(var(--c-card-bg))] p-4">
          <QRCodeSVG value={uri} size={176} />
        </div>

        <div className="flex flex-col gap-1.5">
          <span className="text-caption text-text-muted">{t("auth.manualSecret")}</span>
          <button
            type="button"
            onClick={copySecret}
            className="flex items-center justify-between gap-2 rounded-input border border-border bg-bg-elevated px-3 py-2 text-left transition-colors hover:border-border-strong"
          >
            <code className="font-mono text-caption tracking-wider text-text-primary break-all">
              {secret}
            </code>
            {copied ? (
              <Check size={14} className="text-income" />
            ) : secretCopyFailed ? (
              <span className="shrink-0 text-caption text-warn">{t("common.copyFailed")}</span>
            ) : (
              <Copy size={14} className="text-text-subtle" />
            )}
          </button>
        </div>

        <label className="flex flex-col gap-1.5">
          <span className="text-caption font-medium text-text-secondary">
            {t("auth.enrollConfirm")}
          </span>
          <input
            className="input-base font-mono tracking-widest"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            inputMode="numeric"
            autoComplete="one-time-code"
            autoFocus
            required
          />
        </label>

        {error && <p className="text-caption text-danger">{error}</p>}

        <button type="submit" className="btn-primary justify-center" disabled={busy}>
          <ShieldCheck size={15} />
          {busy ? t("auth.finishing") : t("auth.verify")}
        </button>
      </form>
    );
  }

  return (
    <form onSubmit={submitCredentials} className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <span className="text-caption text-text-subtle">
          {t("auth.step", { current: 1, total: 4 })}
        </span>
        <h1 className="font-display text-xl font-bold text-text-primary">{t("auth.setupTitle")}</h1>
        <p className="text-caption text-text-muted">{t("auth.setupSubtitle")}</p>
      </div>

      <label className="flex flex-col gap-1.5">
        <span className="text-caption font-medium text-text-secondary">{t("auth.username")}</span>
        <input
          className="input-base"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="username"
          /* The server's bounds (`SetupRequest`): outside them its 422 carries no code of its own,
             and the form could only say "Something went wrong". The browser says what is wrong. */
          minLength={3}
          maxLength={64}
          /* The sign-in compares the name exactly: a phone keyboard must not capitalise or correct
             it here, or the first sign-in on another device is refused. */
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          autoFocus
          required
        />
      </label>

      <label className="flex flex-col gap-1.5">
        <span className="text-caption font-medium text-text-secondary">{t("auth.password")}</span>
        <input
          type="password"
          className="input-base"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="new-password"
          required
        />
      </label>

      <label className="flex flex-col gap-1.5">
        <span className="text-caption font-medium text-text-secondary">
          {t("auth.confirmPassword")}
        </span>
        <input
          type="password"
          className="input-base"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          autoComplete="new-password"
          required
        />
      </label>

      <div className="flex flex-col gap-1.5">
        <span className="text-caption font-medium text-text-secondary">
          {t("auth.countryLabel")}
        </span>
        <Select
          value={place.country}
          onValueChange={(country) => setPlace((p) => ({ ...p, country }))}
        >
          <SelectTrigger aria-label={t("auth.countryLabel")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent className="max-h-80">
            {countries.map((c) => (
              <SelectItem key={c.code} value={c.code}>
                {c.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div className="flex flex-col gap-1.5">
        <span className="text-caption font-medium text-text-secondary">
          {t("auth.timezoneLabel")}
        </span>
        <Select
          value={place.timezone}
          onValueChange={(timezone) => setPlace((p) => ({ ...p, timezone }))}
        >
          <SelectTrigger aria-label={t("auth.timezoneLabel")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent className="max-h-80">
            {zones.map((zone) => (
              <SelectItem key={zone} value={zone}>
                {zone.replaceAll("_", " ")}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <span className="text-caption text-text-muted">{t("auth.regionHint")}</span>
      </div>

      {error && <p className="text-caption text-danger">{error}</p>}
      {error && passwordRefused && forgotPasswordUrl && (
        <a
          href={forgotPasswordUrl}
          className="text-caption text-text-secondary underline underline-offset-2 hover:text-text-primary"
        >
          {t("auth.forgotPassword")}
        </a>
      )}

      <button type="submit" className="btn-primary justify-center" disabled={busy}>
        {busy ? t("auth.finishing") : t("auth.continue")}
        <ArrowRight size={15} />
      </button>
    </form>
  );
}
