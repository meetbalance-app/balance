"use client";

import { Activity, useEffect, useRef, useState } from "react";
import { LockKeyhole, ShieldCheck } from "lucide-react";

import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";
import {
  type AppLockState,
  AppLockNoPasskeyError,
  isAppLockedByServer,
  isAppLockSessionUnlocked,
  isAppLockSupported,
  markAppLockedByServer,
  readAppLockState,
  requestAppLockNow,
  setAppLockSessionUnlocked,
  subscribeAppLockEvents,
  unlockWithAppLock,
} from "@/lib/security/app-lock";
import { useQueryClient } from "@tanstack/react-query";
import { abortPendingReads, ApiError, authApi, setAppLockedHandler } from "@/lib/api";
import { purgeSignedInData } from "@/lib/auth/sign-out-purge";
import { hardScrollReset } from "@/components/pwa/pull-to-refresh";

const LOCK_AFTER_HIDDEN_MS = 5 * 60_000;
/** The server lock's retries (#2270): the first wait, doubled up to the last. */
const LOCK_RETRY_FIRST_MS = 1_000;
const LOCK_RETRY_LAST_MS = 30_000;

function tr(
  t: (key: string, vars?: Record<string, string | number>) => string,
  key: string,
  fallback: string,
  vars?: Record<string, string | number>,
): string {
  const value = t(key, vars);
  return value === key ? fallback : value;
}

/* FAIL CLOSED (#2755): a state that cannot be read counts as on. Reading it as "off" let one
   storage error take the lock off without a word; the unlock asks for any of the account's passkeys
   instead, and an account with none is offered signing out, as for a lock no passkey opens. */
function lockIsOn(state: AppLockState): boolean {
  return (
    isAppLockSupported() &&
    (state.unreadable || isAppLockedByServer() || (state.enabled && Boolean(state.credentialId)))
  );
}

function appLockActive(): boolean {
  return lockIsOn(readAppLockState());
}

export function AppLockGate({
  children,
  onlyWhileUnlocked,
}: {
  children: React.ReactNode;
  /** Drawn only while the lock is open, and unmounted the moment it comes down (#2765). */
  onlyWhileUnlocked?: React.ReactNode;
}) {
  const t = useT();
  const queryClient = useQueryClient();
  // Read in the first render, not in the effect: an effect runs after the browser has painted the
  // app it is meant to cover (#2022). This gate mounts only once the auth status is in, so no SSR.
  const [enabled, setEnabled] = useState(appLockActive);
  const [locked, setLocked] = useState(() => appLockActive() && !isAppLockSessionUnlocked());
  // Has the app been drawn under this gate yet? Until it has, a lock has nothing of it to keep.
  const [opened, setOpened] = useState(!locked);
  if (!locked && !opened) {
    setOpened(true);
  }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showFallback, setShowFallback] = useState(false);
  // No passkey left to ask for (#1615): the overlay stays and offers only signing out.
  const [noPasskey, setNoPasskey] = useState(false);
  const enabledRef = useRef(false);
  const hiddenAtRef = useRef<number | null>(null);

  useEffect(() => {
    const active = appLockActive();
    enabledRef.current = active;
    setEnabled(active);
    setLocked(active && !isAppLockSessionUnlocked());

    const unsubscribe = subscribeAppLockEvents((event) => {
      const nextEnabled = lockIsOn(event.state);

      if (event.type === "updated") {
        enabledRef.current = nextEnabled;
        setEnabled(nextEnabled);
        if (!nextEnabled) {
          setAppLockSessionUnlocked(false);
        }
        setLocked(nextEnabled && !isAppLockSessionUnlocked());
        setBusy(false);
        setError(null);
        return;
      }

      if (event.type === "lock-now" && nextEnabled) {
        /* The lock may have been switched on in another tab since this one read it, and the
           overlay draws on `enabled`: locked without it, the app is hidden behind nothing. */
        enabledRef.current = true;
        setEnabled(true);
        setAppLockSessionUnlocked(false);
        setLocked(true);
        setError(null);
      }
    });

    /* A TAB HIDDEN PAST THE LOCK'S MINUTES LOCKS WHILE HIDDEN (#2270), not only on its return, so
       the server holds the session locked from then on, before anyone shows the tab again. */
    let hiddenTimer: ReturnType<typeof setTimeout> | undefined;
    const onVisibilityChange = () => {
      clearTimeout(hiddenTimer);
      if (document.hidden) {
        hiddenAtRef.current = Date.now();
        hiddenTimer = setTimeout(() => {
          if (document.hidden && enabledRef.current) {
            setAppLockSessionUnlocked(false);
            setLocked(true);
            setError(null);
          }
        }, LOCK_AFTER_HIDDEN_MS);
        return;
      }
      if (!enabledRef.current) {
        return;
      }
      const hiddenAt = hiddenAtRef.current;
      hiddenAtRef.current = null;
      if (hiddenAt !== null && Date.now() - hiddenAt >= LOCK_AFTER_HIDDEN_MS) {
        setAppLockSessionUnlocked(false);
        setLocked(true);
        setError(null);
      }
    };

    // A session the server holds locked (#2270) draws the lock here too, whatever storage says.
    setAppLockedHandler(() => {
      markAppLockedByServer();
      requestAppLockNow();
    });

    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      unsubscribe();
      setAppLockedHandler(null);
      clearTimeout(hiddenTimer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, []);

  /* THE SERVER HOLDS THE LOCK TOO (#2270): every time it comes down here, in the first render
     included, this session is locked on the server until a passkey unlocks it. The call is tried
     until the server confirms it (204) or the session has ended (401): a failed one (a laptop that
     wakes before its network, a busy server) is tried again with a growing wait, at once when the
     browser is back online or the tab is shown, for as long as the lock stands. */
  useEffect(() => {
    if (!(locked && enabled)) {
      return;
    }
    let done = false;
    let inFlight = false;
    let wait = LOCK_RETRY_FIRST_MS;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const attempt = () => {
      if (done || inFlight) {
        return;
      }
      clearTimeout(timer);
      inFlight = true;
      authApi.lockApp().then(
        () => {
          inFlight = false;
          done = true;
        },
        (err: unknown) => {
          inFlight = false;
          if (done) {
            return;
          }
          if (err instanceof ApiError && err.status === 401) {
            done = true;
            return;
          }
          timer = setTimeout(attempt, wait);
          wait = Math.min(wait * 2, LOCK_RETRY_LAST_MS);
        },
      );
    };
    const retryNow = () => {
      if (!document.hidden) {
        wait = LOCK_RETRY_FIRST_MS;
        attempt();
      }
    };
    attempt();
    window.addEventListener("online", retryNow);
    document.addEventListener("visibilitychange", retryNow);
    return () => {
      done = true;
      clearTimeout(timer);
      window.removeEventListener("online", retryNow);
      document.removeEventListener("visibilitychange", retryNow);
    };
  }, [locked, enabled]);

  async function unlock() {
    setBusy(true);
    setError(null);
    try {
      const ok = await unlockWithAppLock();
      if (ok) {
        setAppLockSessionUnlocked(true);
        setLocked(false);
        hardScrollReset(100);
        return;
      }
      setError(tr(t, "authAppLock.cancelled", "Unlock was canceled."));
    } catch (err) {
      if (err instanceof AppLockNoPasskeyError) {
        setNoPasskey(true);
        return;
      }
      // The sign-in's per-address brake (#2166): another try and the password both answer 429.
      if (err instanceof ApiError && err.status === 429) {
        setError(
          tr(
            t,
            "authAppLock.rateLimited",
            "Too many attempts. Wait a minute, then try again; signing in with your password waits as well.",
          ),
        );
        return;
      }
      setError(
        tr(
          t,
          "authAppLock.unlockFailed",
          "Passkey unlock failed. Try again or use the password fallback below.",
        ),
      );
    } finally {
      setBusy(false);
    }
  }

  async function fallbackToPassword() {
    // As in the auth context: abort what is in flight before the purge (#1379).
    abortPendingReads();
    await queryClient.cancelQueries();
    try {
      await authApi.logout();
    } catch {
      // ignore — redirect regardless
    }
    // The purge the auth context's `logout()` runs (#1379): this path signs out around it, and the
    // reload below empties memory but not the persisted query cache or the worker's API cache.
    await purgeSignedInData(queryClient);
    /* RELOAD, NOT `/login` — there is no such route. `ls src/app` has no login directory, and
       next.config.js rewrites nothing to one, so this navigated to a 404: after signing back in,
       AuthGate fell through to the authenticated layout and rendered the "Page not found" card
       inside the full chrome, with /login in the address bar. The service worker cached that 404
       document too, so an offline reload served it back.

       The HARD navigation has to stay. This calls `authApi.logout()` directly rather than the auth
       context's own `logout()`, so nothing in memory learns the session died; a router.push would
       leave this gate mounted with `locked === true` over a dead session. A reload is the same
       full-document reset without the route that was never there. */
    window.location.reload();
  }

  /* ONE TREE WHETHER THE LOCK IS ON OR OFF (#2028). A bare fragment while it was off and two
     wrapping divs while it was on made React remount everything below on the switch, so a passkey
     added, or this browser's own deleted, took the note and the offer to sign out everywhere with
     it. While the lock is off the wrappers draw no box (`contents`): the layout is the fragment's.

     WHAT IS UNDER THE LOCK (#2755). It used to be the whole app, mounted and refetching, only made
     transparent and aria-hidden. Now, until this gate has once been opened, there is nothing under
     it: no element and no query, which is what "before Balance draws anything" promises. A lock
     that comes down over the open app (away five minutes, "Lock now", a passkey just added) cannot
     unmount it, because the note and the offer that follow a passkey change are state in the page
     below and #2028 is the bug of losing them. There `<Activity mode="hidden">` keeps that state
     but takes everything else away: the elements get `display: none`, the wrapper is inert, and
     every effect below is torn down, so no query observes, polls or refetches until the unlock
     sets them up again and the stale ones refetch. */
  const active = enabled;

  return (
    <div className={active ? "relative flex flex-col flex-1 min-h-0" : "contents"}>
      <div className={active ? "flex flex-col flex-1 min-h-0" : "contents"} inert={locked}>
        <Activity mode={locked ? "hidden" : "visible"}>{opened ? children : null}</Activity>
      </div>

      {active && locked && (
        /* It scrolls, for the reason `AuthShell` does: a phone in landscape is shorter than this
           card, and a centred overlay with no overflow cut its buttons off. `my-auto` centres it
           while it fits and starts it at the top once it does not. */
        <div className="fixed inset-0 z-[1200] flex flex-col items-center overflow-y-auto overscroll-y-contain bg-bg-base px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-[max(1rem,env(safe-area-inset-top))]">
          <div className="my-auto w-full max-w-sm rounded-2xl border border-border bg-bg-surface p-6 shadow-soft">
            <div className="mb-5 flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-accent/10 text-accent">
                <LockKeyhole size={18} />
              </div>
              <div>
                <h2 className="text-lg font-semibold text-text-primary">
                  {tr(t, "authAppLock.title", "App locked")}
                </h2>
                <p className="mt-1 text-sm text-text-muted">
                  {tr(
                    t,
                    "authAppLock.subtitle",
                    "Unlock quickly with Face ID, Touch ID, or your platform passkey.",
                  )}
                </p>
              </div>
            </div>

            {noPasskey ? (
              <div className="space-y-3">
                <p className="text-sm leading-relaxed text-text-secondary" role="alert">
                  {tr(
                    t,
                    "authAppLock.noPasskey",
                    "No passkey can unlock the app any longer. Sign out, then log in with your password and disable app lock in Settings.",
                  )}
                </p>
                <button
                  type="button"
                  onClick={() => void fallbackToPassword()}
                  className="btn-primary w-full justify-center"
                >
                  {tr(t, "authAppLock.fallbackSignOut", "Sign out and use password")}
                </button>
              </div>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => void unlock()}
                  disabled={busy}
                  className={cn("btn-primary w-full justify-center", busy && "is-waiting")}
                >
                  {<ShieldCheck size={15} />}
                  {busy
                    ? tr(t, "authAppLock.unlocking", "Unlocking...")
                    : tr(t, "authAppLock.unlock", "Unlock with passkey")}
                </button>

                {error && (
                  <p className="mt-3 text-xs text-danger" role="alert">
                    {error}
                  </p>
                )}

                <div className="mt-4 border-t border-border pt-4">
                  {!showFallback ? (
                    <button
                      type="button"
                      onClick={() => setShowFallback(true)}
                      className="w-full text-center text-xs text-text-muted hover:text-text-primary transition-colors"
                    >
                      {tr(t, "authAppLock.lostPasskey", "Lost access to your passkey?")}
                    </button>
                  ) : (
                    <div className="space-y-2">
                      <p className="text-xs text-text-muted leading-relaxed">
                        {tr(
                          t,
                          "authAppLock.fallbackHint",
                          "This will sign you out. You can then log in with your password and disable app lock in Settings.",
                        )}
                      </p>
                      <button
                        type="button"
                        onClick={() => void fallbackToPassword()}
                        className="w-full rounded-input border border-border bg-bg-elevated px-3 py-2 text-xs text-text-secondary hover:bg-bg-base hover:text-text-primary transition-colors"
                      >
                        {tr(t, "authAppLock.fallbackSignOut", "Sign out and use password")}
                      </button>
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* THE COMMAND PALETTE AND THE SHORTCUTS ARE UNDER THE LOCK TOO (#2765). They stood beside
          this gate, so under the lock Ctrl+K still opened the palette, which read the accounts,
          the categories and the transactions it finds, and every other key still did its work.
          They are not the page below: nothing in them is worth keeping across a lock, so they are
          not hidden but gone. They mount only while the lock is open, on the same `locked` the
          overlay draws on (a state that cannot be read counts as locked), so the keys have no
          listener, the palette no query and the DOM none of them until the unlock. */}
      {!locked && onlyWhileUnlocked}
    </div>
  );
}
