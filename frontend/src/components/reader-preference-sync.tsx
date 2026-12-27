"use client";

import { useEffect, useRef } from "react";

import { useAuth } from "@/lib/auth/context";
import { syncReaderPrefs } from "@/lib/reader-prefs";

/**
 * Fetch the reader's own choices once per load and reconcile this browser with them.
 *
 * RENDERS NOTHING and blocks nothing. The board, the theme and the language are painted from the
 * mirror in `localStorage` first — waiting for a request there would trade a board that resets for
 * a board that flashes — and this arrives a moment later to correct anything the reader changed
 * elsewhere. On a single device it does nothing at all after the first load.
 *
 * It also carries the migration: a browser whose choices the server has never seen pushes them up,
 * so an upgrade hands the reader's existing board over instead of starting them at the default.
 * The backend cannot do that — it cannot see `localStorage`.
 *
 * IT WAITS FOR AUTH, AND THAT IS NOT CAUTION — IT IS THE BUG THAT SHIPPED.
 *
 * Measured on the running app on 30 August 2026, right after the deploy: the GET returned 200 and
 * every adoption PUT came back **403 CSRF token is missing or invalid**. The token is set by
 * `AuthProvider` once `/auth/me` resolves (`lib/auth/context.tsx:57`), and this effect fired
 * first. So the read worked, the writes did not, and `.catch()` swallowed all three — an existing
 * reader would have kept their board in this browser and started at the default on their next
 * device, silently. The one thing this component exists to prevent.
 *
 * Being mounted inside `AuthProvider` was never enough: mounting is not readiness. It now waits
 * for `loading` to clear AND for the session to be authenticated, which is exactly when the token
 * exists.
 */
export function ReaderPreferenceSync() {
  const { status, loading } = useAuth();
  const ran = useRef(false);

  useEffect(() => {
    if (loading || !status?.authenticated || ran.current) return;
    ran.current = true;
    void (async () => {
      const { failed } = await syncReaderPrefs();
      // A failed adoption is the reader's own board not travelling, so it does not get to be
      // silent. One retry, because the realistic cause is a token that arrived a moment late;
      // if it fails twice the reader still has their board here and the next load tries again.
      if (failed > 0) {
        ran.current = false;
        window.setTimeout(() => {
          if (!ran.current) {
            ran.current = true;
            void syncReaderPrefs();
          }
        }, 3000);
      }
    })();
  }, [loading, status?.authenticated]);

  return null;
}
