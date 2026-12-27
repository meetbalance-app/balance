"use client";

import { useEffect } from "react";

export function ServiceWorkerRegistrar() {
  useEffect(() => {
    if (process.env.NODE_ENV !== "production") return;
    if (typeof window === "undefined") return;
    if (!("serviceWorker" in navigator)) return;

    // Inlined at build time from next.config's single BUILD_ID, so it changes with
    // every build and matches .next/BUILD_ID exactly.
    //
    // This used to read `window.__NEXT_DATA__.buildId` — a PAGES-ROUTER global that App
    // Router never emits (grep the served HTML: zero occurrences). It therefore resolved
    // to the literal "dev" on every build, the worker registered at the same
    // `/sw.js?v=dev` URL forever, the browser saw identical bytes and never installed a
    // new one, and the cache name never moved — so `activate`'s cleanup had nothing to
    // delete. Users got the previous shell until they hard-refreshed.
    const buildId = process.env.NEXT_PUBLIC_BUILD_ID ?? "dev";

    const register = () => {
      navigator.serviceWorker.register(`/sw.js?v=${encodeURIComponent(buildId)}`).catch(() => {
        // Registration failures are non-fatal for the app.
      });
    };

    if (document.readyState === "complete") {
      register();
    } else {
      window.addEventListener("load", register, { once: true });
    }
  }, []);

  return null;
}
