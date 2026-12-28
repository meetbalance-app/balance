"use client";

import { useCallback, useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";

import { useSystemConnection } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";
import { writePreference } from "@/lib/reader-prefs";
import {
  isAppLockSupported,
  isPasskeyAlreadyOnDevice,
  readAppLockState,
} from "@/lib/security/app-lock";
import { pastTheProxy } from "@/lib/security/passkey-past-the-proxy";

import { PasskeyStepUpPanel } from "./passkey-step-up-panel";
import { SignOutOtherDevicesOffer } from "./sign-out-other-devices";

function tr(
  t: (key: string, vars?: Record<string, string | number>) => string,
  key: string,
  fallback: string,
): string {
  const value = t(key);
  return value === key ? fallback : value;
}

/** The card only where a passkey may be added (#2083): not on the box's own address behind a
 *  proxy. Read once the card would show, so a screen that never shows it never asks. */
function OfferedHere({ children }: { children: React.ReactNode }) {
  const connection = useSystemConnection();
  return connection.isLoading || pastTheProxy(connection.data) ? null : children;
}

/**
 * THE PASSKEY INVITATION — one card, two shells (#765 §2, the owner's decision of 20 September
 * 2026: "de passkey-uitnodiging komt ook op de telefoon").
 *
 * It lived inline in `dashboard-page.tsx` behind `matchMedia("(max-width: 1024px)")`, and
 * `auth-gate.tsx` hands every viewport under 768px to the phone shell, which never mounts that
 * page — so the invitation to lock the app with Face ID could appear only on a tablet, and never
 * on the phones the lock exists for. The card, its timer, its "asked once" preference and its
 * two handlers moved here unchanged; the desktop page renders this and the phone shell renders
 * this, on the dashboard route only.
 *
 * WHEN IT SHOWS: passkeys are supported here, the lock is not already on, the viewport is at most
 * 1024px (true on every phone; the tablet range on the desktop page), and this browser was never
 * asked — the `app-lock-onboarding` preference, written on any answer so the question is asked
 * once. 1100ms after mount, so the board draws first.
 */
export function AppLockInvitation() {
  const t = useT();
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  // `offer`: a passkey was added, so the offer to sign out everywhere follows the note (#2028).
  const [toast, setToast] = useState<{
    kind: "ok" | "error";
    text: string;
    offer?: boolean;
  } | null>(null);

  useEffect(() => {
    if (typeof window === "undefined" || !isAppLockSupported()) return;
    const state = readAppLockState();
    if (state.enabled && Boolean(state.credentialId)) return;
    const isLikelyMobile = window.matchMedia?.("(max-width: 1024px)").matches ?? false;
    if (!isLikelyMobile) return;
    let alreadyPrompted: boolean;
    try {
      alreadyPrompted = window.localStorage.getItem("balance.app-lock-onboarding.v1") === "1";
    } catch {
      alreadyPrompted = false;
    }
    if (alreadyPrompted) return;
    const timer = window.setTimeout(() => setShow(true), 1100);
    return () => window.clearTimeout(timer);
  }, []);

  const dismiss = useCallback(() => {
    setShow(false);
    try {
      void writePreference("app-lock-onboarding", "1");
    } catch {
      // Ignore storage failures.
    }
  }, []);

  /* THE PASSWORD AND THE CODE FIRST (#1353): Enable opens the step-up panel, which runs the
     registration. Cancelling it leaves the invitation standing; an answer either way dismisses it. */
  const enrolled = useCallback(() => {
    setBusy(false);
    dismiss();
    setToast({
      kind: "ok",
      text: tr(
        t,
        "settingsAppLock.enabled",
        "Face ID is enabled for this device. App lock will protect future sessions.",
      ),
      offer: true,
    });
  }, [dismiss, t]);

  const enrolFailed = useCallback(
    (error: unknown) => {
      setBusy(false);
      if (error instanceof DOMException && error.name === "NotAllowedError") {
        setToast({
          kind: "error",
          text: tr(t, "settingsAppLock.registrationCancelled", "Face ID setup was canceled."),
        });
      } else if (isPasskeyAlreadyOnDevice(error)) {
        // Nothing is deleted for it (#1583): the reader is told the device already has one.
        setToast({
          kind: "error",
          text: tr(
            t,
            "settingsAppLock.alreadyOnDevice",
            "This device already has a passkey for your account. Delete it under Settings → App lock, then add it again.",
          ),
        });
      } else {
        setToast({
          kind: "error",
          text: tr(
            t,
            "settingsAppLock.registrationFailed",
            "Could not enable Face ID right now. You can enable it later in Settings.",
          ),
        });
      }
      // Dismiss either way, so the prompt does not reappear on every page load after a refusal.
      dismiss();
    },
    [dismiss, t],
  );

  return (
    <>
      {toast && (
        <div
          className={cn(
            "card !p-2.5 flex items-center gap-2",
            toast.kind === "ok"
              ? "border-income/30 bg-income-soft/60 text-income"
              : "border-expense/35 bg-expense-soft/65 text-expense",
          )}
        >
          <span
            className={cn("w-2 h-2 rounded-full", toast.kind === "ok" ? "bg-income" : "bg-expense")}
          />
          <p className="text-body font-medium">{toast.text}</p>
        </div>
      )}
      {toast?.offer && <SignOutOtherDevicesOffer className="card !p-3" />}

      {show && (
        <OfferedHere>
          <div className="card !p-3 border-accent/30 bg-accent-soft/25" data-app-lock-invitation="">
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-text-primary">
                  {tr(t, "settingsAppLock.title", "Enable Face ID")}
                </p>
                <p className="text-xs text-text-secondary mt-0.5">
                  {tr(
                    t,
                    "settingsAppLock.description",
                    "Unlock the app with Face ID or Touch ID on this device.",
                  )}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={dismiss}
                  disabled={busy}
                  className="chip h-8 px-3 text-xs font-medium"
                >
                  {t("common.no")}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setToast(null);
                    setBusy(true);
                  }}
                  disabled={busy}
                  className={cn(
                    "inline-flex h-8 items-center gap-1.5 rounded-input border border-border-strong bg-bg-surface px-3 text-xs font-semibold text-text-primary hover:border-accent disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed",
                    busy && "is-waiting",
                  )}
                >
                  <ShieldCheck size={13} />
                  {busy
                    ? tr(t, "settingsAppLock.enabling", "Enabling...")
                    : tr(t, "settingsAppLock.enable", "Enable")}
                </button>
              </div>
            </div>
          </div>
        </OfferedHere>
      )}

      <PasskeyStepUpPanel
        open={busy}
        onClose={() => setBusy(false)}
        onEnrolled={enrolled}
        onFailed={enrolFailed}
      />
    </>
  );
}
