"use client";

/**
 * NO WIZARD WITHOUT THE ACTIVATION LINK (#2623). A hosted Balance opens setup only to the token in
 * its welcome link (#2467), and until now the wizard showed to anyone who opened the address: they
 * filled it in and learned only at the end that it would not take them. Where the backend says the
 * token is required (`setup_token_required` on `/auth/status`), this screen comes first:
 *
 * - no token in this tab: it asks for the link from the email, and shows no form;
 * - a token: it asks `/auth/setup/check` before the wizard, which opens nothing and answers 204
 *   (the wizard follows), 403 `setup.token_expired` or another 403 (a message, no form), or 409
 *   (another window made the account: the status is read again and sign-in follows; when the
 *   status says nothing new, the retry screen).
 *
 * A spent reset link's grant that ended (#2628: run out, refused, or a newer link) says so and asks
 * for a new reset link, since the owner never had a welcome link to open again.
 *
 * Every message offers a new link where the hosting side runs a page for one (`forgot_password_url`,
 * the page that also sends reset links). A self-hosted Balance never gets here: its status says no
 * token is required and the gate shows the wizard as before.
 */
import { useEffect, useState } from "react";
import { Loader2, MailOpen } from "lucide-react";
import { ApiError, authApi } from "@/lib/api";
import { useAuth } from "@/lib/auth/context";
import { setupTokenRefused, setupTokenState } from "@/lib/auth/setup-token";
import { useT } from "@/lib/i18n/context";
import { SetupForm } from "./setup-form";

type Check = "checking" | "valid" | "missing" | "invalid" | "expired" | "reset" | "busy" | "failed";

function firstCheck(): Check {
  const held = setupTokenState();
  if (held === "held") return "checking";
  if (held === "ended") return "reset";
  return held === "malformed" ? "invalid" : "missing";
}

export function SetupTokenGate() {
  const t = useT();
  const { status, refresh } = useAuth();
  const [check, setCheck] = useState<Check>(firstCheck);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (setupTokenState() !== "held") return;
    let live = true;
    authApi.setupCheck().then(
      () => {
        if (live) setCheck("valid");
      },
      (err: unknown) => {
        if (!live) return;
        if (err instanceof ApiError && err.status === 409) {
          // An account exists now: the status turns to sign-in, and this gate is replaced by it.
          // Should the status not change (a read that failed, #2625), the spinner does not stay
          // for ever: the retry screen follows.
          void (async () => {
            try {
              await refresh();
            } finally {
              if (live) setCheck("failed");
            }
          })();
          return;
        }
        if (err instanceof ApiError && err.code === "setup.token_expired") setCheck("expired");
        else if (
          err instanceof ApiError &&
          (err.code === "setup.token_required" || err.code === "setup.token_not_configured") &&
          setupTokenRefused()
        )
          setCheck("reset");
        else if (err instanceof ApiError && err.status === 403) setCheck("invalid");
        else if (err instanceof ApiError && err.status === 429) setCheck("busy");
        else setCheck("failed");
      },
    );
    return () => {
      live = false;
    };
  }, [attempt, refresh]);

  if (check === "valid") return <SetupForm />;

  if (check === "checking") {
    return (
      <div className="flex flex-col items-center gap-3 py-6" role="status">
        <Loader2 size={18} className="animate-spin text-accent" />
        <p className="text-caption text-text-muted">{t("auth.setupLinkChecking")}</p>
      </div>
    );
  }

  if (check === "busy" || check === "failed") {
    return (
      <div className="flex flex-col gap-4">
        <p role="alert" className="text-caption text-text-muted">
          {t(check === "busy" ? "auth.tooManyAttempts" : "auth.genericError")}
        </p>
        <button
          type="button"
          className="btn-primary justify-center"
          onClick={() => {
            setCheck("checking");
            setAttempt((n) => n + 1);
          }}
        >
          {t("common.retry")}
        </button>
      </div>
    );
  }

  const [title, body] =
    check === "expired"
      ? ["auth.setupLinkExpiredTitle", "auth.setupLinkExpired"]
      : check === "reset"
        ? ["auth.setupResetLinkEndedTitle", "auth.setupResetLinkEnded"]
        : check === "invalid"
          ? ["auth.setupLinkInvalidTitle", "auth.setupLinkInvalid"]
          : ["auth.setupLinkNeededTitle", "auth.setupLinkNeeded"];
  const newLink = status?.forgot_password_url;

  return (
    <div className="flex flex-col gap-4" data-setup-link={check}>
      <div className="flex flex-col gap-2">
        <MailOpen size={22} className="text-accent" aria-hidden="true" />
        <h1 className="font-display text-xl font-bold text-text-primary">{t(title)}</h1>
        <p className="text-caption text-text-muted">{t(body)}</p>
      </div>
      {newLink && (
        <a href={newLink} className="btn-primary justify-center">
          {t(check === "reset" ? "auth.setupResetLinkRequestNew" : "auth.setupLinkRequestNew")}
        </a>
      )}
    </div>
  );
}
