import type { QueryClient } from "@tanstack/react-query";

/**
 * WHAT A SIGN-OUT TAKES OFF THE DEVICE, not only out of the session (#1379).
 *
 * Three copies of the owner's figures outlived the session cookie. The service worker keeps the
 * JSON of accounts, transactions, budgets and every dashboard card in `balance-api-<build>` so an
 * offline reload can replay it; the query cache holds the same answers in memory; and the persister
 * writes that cache to `localStorage` as `balance-rq-cache`. Sign-out removed only the last, and
 * the persister wrote it straight back: it saves on every query-cache event, and the pages
 * unmounting behind the login screen are such events. So memory goes first — after that an empty
 * cache is all there is to persist — then the stored copy, then the worker's API caches.
 *
 * The page documents the session navigated to go too: the worker keeps them in `balance-pages-*`,
 * and a page is that session's document. `balance-static-*` stays. It holds the offline page and the
 * static files, which carry no API data, and the login screen needs them offline.
 */
export async function purgeSignedInData(queryClient: QueryClient): Promise<void> {
  // The worker hears of it first (#1379): an answer to a request sent before this point can still
  // reach it after the caches below are gone, and from this message on it stores none of those.
  try {
    navigator.serviceWorker?.controller?.postMessage({ type: "balance-signed-out" });
  } catch {
    /* a worker that cannot take the message: the deletes below still run */
  }
  queryClient.clear();
  try {
    window.localStorage.removeItem("balance-rq-cache");
  } catch {
    /* localStorage may be unavailable */
  }
  try {
    // Cache Storage exists only in a secure context — the same place the worker does, so where it
    // is missing nothing was cached.
    if (typeof caches === "undefined") return;
    const stale = (await caches.keys()).filter(
      (name) => name.startsWith("balance-api-") || name.startsWith("balance-pages-"),
    );
    await Promise.all(stale.map((name) => caches.delete(name)));
  } catch {
    /* a refused Cache Storage is nothing to report on the way out */
  }
}
