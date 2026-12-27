"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { usePathname } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { abortPendingReads, authApi, setCsrfToken, setUnauthorizedHandler } from "@/lib/api";
import { forgetSetupToken, setupTokenGeneration } from "@/lib/auth/setup-token";
import { purgeSignedInData } from "@/lib/auth/sign-out-purge";
import { setAppLockSessionUnlocked } from "@/lib/security/app-lock";
import type { AuthStatus } from "@/lib/types";

interface AuthContextValue {
  status: AuthStatus | null;
  loading: boolean;
  /** Re-reads the auth status (and refreshes the CSRF token). */
  refresh: () => Promise<void>;
  /**
   * Mark as signed in after a successful login (token and username from the login response).
   *
   * The username travels with it because `/auth/status` withholds it while logged out, so the
   * status this spreads over holds `username: null` — and the avatar in the header derived "?"
   * from that until the next full refresh re-read the status. The login responses all carry the
   * name, so it is taken from there rather than paid for with a second round-trip.
   */
  markAuthenticated: (csrfToken: string, username: string) => void;
  /** `endedOnServer`: the server already ended this session (a sign-out everywhere it answered). */
  logout: (options?: { endedOnServer?: boolean }) => Promise<void>;
  /** The last sign-out was not confirmed by the server: the sign-in screen says so (#2016). */
  signOutUnconfirmed: boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const isInitializedRef = useRef(false);
  const initRetryCountRef = useRef(0);
  const initRetryTimerRef = useRef<number | null>(null);
  // The sign-ins and sign-outs this tab made, numbered in one sequence: an answer read before the
  // latest one is old news (#2822, #2824), and the higher of the two says which came last (#3000).
  const authEventsRef = useRef(0);
  const signInsRef = useRef(0);
  const signOutsRef = useRef(0);
  // Status reads still out, and whether one has ever been applied: until then the status holds only
  // what `markAuthenticated` assumed (#3006).
  const readsOutRef = useRef(0);
  const statusReadRef = useRef(false);
  const [loading, setLoading] = useState(true);
  const [signOutUnconfirmed, setSignOutUnconfirmed] = useState(false);
  const queryClient = useQueryClient();
  // The headless PDF render routes (/render/*) are exempt from AuthGate and never authenticate
  // from the browser — their payload is injected server-side and the render egress blocks /api.
  const isRenderRoute = usePathname()?.startsWith("/render") ?? false;

  const clearInitRetryTimer = useCallback(() => {
    if (initRetryTimerRef.current !== null) {
      window.clearTimeout(initRetryTimerRef.current);
      initRetryTimerRef.current = null;
    }
  }, []);

  const refresh = useCallback(async () => {
    const tokensBefore = setupTokenGeneration();
    const signInsBefore = signInsRef.current;
    const signOutsBefore = signOutsRef.current;
    const retry = () => {
      const attempt = initRetryCountRef.current;
      initRetryCountRef.current = attempt + 1;
      clearInitRetryTimer();
      initRetryTimerRef.current = window.setTimeout(
        () => {
          // A retry this read scheduled is as old as the read (#3000): a sign-out since — one the
          // server did not confirm above all — leaves the session to `logout()`, which reads again
          // only once the end is confirmed. It can be set while `logout()` waits on the server,
          // after the timer that one cleared.
          if (signOutsRef.current !== signOutsBefore) return;
          void refresh();
        },
        Math.min(4000, 400 * 2 ** attempt),
      );
    };
    try {
      // Fire status + me in PARALLEL — me() is only needed for the CSRF token when authenticated,
      // so it doesn't have to wait for status() to resolve first. This removes one full round-trip
      // before first paint (the auth check gates the entire app shell). status() stays the source
      // of truth for the authenticated decision; for a logged-out user me() simply 401s and is
      // ignored. (allSettled so a me() rejection never sinks the whole bootstrap.)
      // The sign-in form shows before the status answers (#2822), so a sign-in can finish while
      // this read is out: its "signed out" predates the session and would put the form back. It is
      // dropped, and a fresh read takes its place. A sign-out while it is out drops it too (#2824):
      // its "signed in" predates the sign-out and would bring the dead session back until the first
      // 401. No fresh read follows that one: `logout()` reads again itself, and only once the server
      // confirmed the end — after an unconfirmed one a read would put the live session back. Where
      // a sign-in came after that sign-out, the sign-in is what holds, and it reads again (#3000).
      const stale = () => {
        const signedInSince = signInsRef.current !== signInsBefore;
        if (!signedInSince && signOutsRef.current === signOutsBefore) return false;
        if (signedInSince && signInsRef.current > signOutsRef.current) void refresh();
        return true;
      };
      readsOutRef.current += 1;
      const [statusRes, meRes] = await Promise.allSettled([authApi.status(), authApi.me()]);
      readsOutRef.current -= 1;
      if (stale()) return;
      if (statusRes.status === "rejected") throw statusRes.reason;
      const next = statusRes.value;
      // Signed in with no token is no start (#2103): every write would answer 403 until a reload,
      // so a failed me() takes the start-up's retry below, as a failed status() does.
      const tokenUnread = next.authenticated && meRes.status === "rejected";
      if (tokenUnread && !isInitializedRef.current) throw meRes.reason;
      // A session that ended while the app was closed (#1763): the persisted query cache and the
      // worker's API caches still hold its figures, and neither the 401 handler nor the
      // signed-in → signed-out effect below sees a start that is signed out from the beginning. So
      // the first answer that says "not signed in" empties them here, while the gate still shows
      // its loading screen — before anything restored from them can be drawn. The gate waits on
      // this answer only where the device holds such answers (`heldSignedInAnswers`); elsewhere
      // the sign-in form is already up (#2822), and this empties the rest all the same.
      if (!next.authenticated && !isInitializedRef.current) await purgeSignedInData(queryClient);
      if (stale()) return;
      setStatus(next);
      statusReadRef.current = true;
      // A finished setup needs no activation link: an old one opened later does not stay in this
      // tab's storage (#2625). A token taken in while the read was out stays: the answer may
      // predate the full reset link that reopened setup (#2628).
      if (next.setup_complete && setupTokenGeneration() === tokensBefore) forgetSetupToken();
      if (next.authenticated && meRes.status === "fulfilled") {
        setCsrfToken(meRes.value.csrf_token);
      } else if (!next.authenticated) {
        setCsrfToken(null);
      }
      isInitializedRef.current = true;
      setLoading(false);
      // Nor after it (#2146): the token held stays, and the retry reads it again.
      if (tokenUnread) {
        retry();
        return;
      }
      initRetryCountRef.current = 0;
      clearInitRetryTimer();
    } catch {
      // Keep the current state, the token included (#2146), if initialization already completed.
      // This prevents auth flashes when the status endpoint has a transient failure.
      if (isInitializedRef.current) {
        setLoading(false);
        return;
      }
      setCsrfToken(null);
      retry();
    }
  }, [clearInitRetryTimer, queryClient]);

  const markAuthenticated = useCallback(
    (csrfToken: string, username: string) => {
      authEventsRef.current += 1;
      signInsRef.current = authEventsRef.current;
      setSignOutUnconfirmed(false);
      setCsrfToken(csrfToken);
      isInitializedRef.current = true;
      setLoading(false);
      setStatus((prev) =>
        prev
          ? { ...prev, authenticated: true, setup_complete: true, username }
          : {
              setup_complete: true,
              authenticated: true,
              username,
              totp_enabled: true,
              demo_instance: false,
            },
      );
      // No read has answered yet, so the fields above are assumed (#3006): `totp_enabled`,
      // `demo_instance`, `hosted`, the reset link. A read still out reads again when it answers
      // (#2822, #3000); without one, one that answered between an unconfirmed sign-out and this
      // sign-in was dropped as old news, and nothing would correct them.
      if (!statusReadRef.current && readsOutRef.current === 0) void refresh();
    },
    [refresh],
  );

  const logout = useCallback(
    async (options?: { endedOnServer?: boolean }) => {
      const signInsBefore = signInsRef.current;
      // A refresh's pending retry would read a session the server did not end and undo this (#2166).
      clearInitRetryTimer();
      initRetryCountRef.current = 0;
      // A status read out now is old news from here on (#3000): one that answered while the server
      // was asked below set a retry after the timer cleared above.
      authEventsRef.current += 1;
      signOutsRef.current = authEventsRef.current;
      // In-flight page requests are aborted first: one that answered after the purge below would
      // put its answer back into the worker's cache (#1379). `cancelQueries` alone only abandoned
      // them — no query function here passes the query's signal on — so every read carries one
      // of its own, which this aborts.
      abortPendingReads();
      await queryClient.cancelQueries();
      // A session that had already ended answers 204 since #1778, so a failure here — the brake,
      // a 5xx, no network — leaves the session valid as far as anyone knows, and the sign-in
      // screen says so (#2016). After a sign-out everywhere the server answered, it is no news.
      let confirmed = true;
      try {
        await authApi.logout();
      } catch {
        confirmed = options?.endedOnServer === true;
      }
      // Every status read still out is old news from here on (#2824), its "signed in" included, and
      // so is any read sent while the server was asked.
      authEventsRef.current += 1;
      signOutsRef.current = authEventsRef.current;
      setSignOutUnconfirmed(!confirmed);
      setCsrfToken(null);
      // This tab's unlock goes with it (#2103): an unconfirmed sign-out leaves the session valid,
      // and a reload opened the app past the lock.
      setAppLockSessionUnlocked(false);
      setStatus((prev) => (prev ? { ...prev, authenticated: false } : prev));
      // Not after an unconfirmed one: the status would read the still-live session and put the
      // app back. The figures go all the same, and the effect below purges again once the login
      // screen has replaced the pages.
      if (confirmed) await refresh();
      // The previous owner's figures leave the device HERE, after the refresh (#1379): the login
      // screen has replaced the pages by now, so no mounted query refetches what is cleared, and
      // the session is dead server-side, so a request that still goes out answers 401 and caches
      // nothing; the ones already in flight were cancelled above. Removing only the stored copy,
      // as this did before, lasted until the persister's next write — see `sign-out-purge.ts`.
      // Not where the reader signed in again while the read above was out (#3006): what is cached
      // now is the new session's, and the previous one's went when the login screen replaced the
      // pages (the effect below).
      if (signInsRef.current === signInsBefore) await purgeSignedInData(queryClient);
    },
    [clearInitRetryTimer, refresh, queryClient],
  );

  useEffect(() => {
    // On a render route, skip the auth bootstrap entirely: firing authApi.status() would hit
    // /api/v1/auth/status, which the render egress aborts → an endless backoff-retry loop that
    // wastes work and can perturb Playwright's networkidle gate on a contended host.
    if (isRenderRoute) {
      setLoading(false);
      return;
    }
    void refresh();
    return () => clearInitRetryTimer();
  }, [isRenderRoute, clearInitRetryTimer, refresh]);

  // Global 401 handling: expired session → back to login.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      setCsrfToken(null);
      setStatus((prev) => (prev ? { ...prev, authenticated: false } : prev));
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  // A session that ends under an open app WITHOUT `logout()` takes the figures off the device too
  // (#1379). The 401 above — an expired session, one signed out from another device — only flipped
  // the status, and every copy `logout()` purges stayed for whoever opened the app next. This runs
  // after the render that put the login screen in place of the pages, so no mounted query fetches
  // again what it clears. `logout()` purges as well; a second purge changes nothing.
  const signedIn = status?.authenticated === true;
  const wasSignedInRef = useRef(false);
  useEffect(() => {
    if (wasSignedInRef.current && !signedIn) void purgeSignedInData(queryClient);
    wasSignedInRef.current = signedIn;
  }, [signedIn, queryClient]);

  const value = useMemo<AuthContextValue>(
    () => ({ status, loading, refresh, markAuthenticated, logout, signOutUnconfirmed }),
    [status, loading, refresh, markAuthenticated, logout, signOutUnconfirmed],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return ctx;
}
