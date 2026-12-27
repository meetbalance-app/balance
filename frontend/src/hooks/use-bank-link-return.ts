"use client";

import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useT } from "@/lib/i18n/context";

/**
 * A FINISHED BANK LINK, HEARD WHEREVER THE READER IS. The bank's return page
 * (`public/connected.html`) posts `{type: "connected"}` on the "balance-connect" channel and tells
 * the reader the app will notice the new connection. Only the desktop dashboard listened, and the
 * phone shell mounts instead of that page on "/", so the phone app never refreshed and never said
 * "Account connected" (#2825, MOB-9). One listener now, for both shells: it refreshes the sync
 * status, the accounts and the bank links, and hands the sentence to say to `onConnected`.
 */
export function useBankLinkReturn(onConnected: (message: string) => void): void {
  const t = useT();
  const queryClient = useQueryClient();
  // The latest callback, without listening anew each render.
  const heard = useRef(onConnected);
  useEffect(() => {
    heard.current = onConnected;
  }, [onConnected]);

  // PWA reconnect: listen for BroadcastChannel message from the OAuth popup tab.
  // Falls back to visibilitychange for browsers without BroadcastChannel support.
  useEffect(() => {
    if (typeof window === "undefined") return;

    if ("BroadcastChannel" in window) {
      const bc = new BroadcastChannel("balance-connect");
      bc.onmessage = (
        event: MessageEvent<{ type: string; batch?: boolean; remaining?: number | null }>,
      ) => {
        if (event.data.type !== "connected") return;
        const evtBatch = event.data.batch ?? false;
        const evtRemaining = event.data.remaining ?? null;
        try {
          localStorage.removeItem("balance_pending_connect");
          localStorage.removeItem("balance_connect_done");
        } catch {
          /* noop */
        }
        void queryClient.invalidateQueries({ queryKey: ["sync-status"] });
        void queryClient.invalidateQueries({ queryKey: ["accounts"] });
        void queryClient.invalidateQueries({ queryKey: ["sync-sessions"] });
        heard.current(
          evtBatch && evtRemaining !== null && Number.isFinite(evtRemaining)
            ? evtRemaining > 0
              ? t("dashboard.linkRestoredRemaining", { count: evtRemaining })
              : t("dashboard.allLinksRestored")
            : t("dashboard.accountConnected"),
        );
      };
      return () => bc.close();
    }

    // Fallback for older browsers: watch for PWA regaining visibility.
    function handleVisibilityChange() {
      if (document.visibilityState !== "visible") return;
      try {
        // balance_connect_done is written by the OAuth callback page (auth-gate
        // OAuthReturnBanner) when the user was not logged in to Safari — it means
        // the bank auth succeeded and we just need to refetch.
        const done = localStorage.getItem("balance_connect_done");
        if (done) {
          localStorage.removeItem("balance_connect_done");
          localStorage.removeItem("balance_pending_connect");
          void queryClient.invalidateQueries({ queryKey: ["sync-status"] });
          void queryClient.invalidateQueries({ queryKey: ["accounts"] });
          void queryClient.invalidateQueries({ queryKey: ["sync-sessions"] });
          heard.current(t("dashboard.accountConnected"));
          return;
        }
        const raw = localStorage.getItem("balance_pending_connect");
        if (!raw) return;
        const pending = JSON.parse(raw) as { aspsp: string; startedAt: number };
        const ageMs = Date.now() - (pending.startedAt ?? 0);
        // Only act on intents that are < 15 minutes old
        if (ageMs > 15 * 60 * 1000) {
          localStorage.removeItem("balance_pending_connect");
          return;
        }
        localStorage.removeItem("balance_pending_connect");
        void queryClient.invalidateQueries({ queryKey: ["sync-status"] });
        void queryClient.invalidateQueries({ queryKey: ["accounts"] });
        void queryClient.invalidateQueries({ queryKey: ["sync-sessions"] });
        heard.current(t("dashboard.accountConnected"));
      } catch {
        // ignore JSON/localStorage errors
      }
    }
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => document.removeEventListener("visibilitychange", handleVisibilityChange);
  }, [queryClient, t]);
}
