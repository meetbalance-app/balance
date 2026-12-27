// Balance service worker — app-shell offline support.
// Network-first for navigation (always fresh data when online, fall back to
// cache when offline), cache-first for static assets.
// Cache name is derived from the ?v= query string passed during registration, which
// the registrar fills from NEXT_PUBLIC_BUILD_ID (next.config's single BUILD_ID), so
// each new build really does invalidate the old caches.
//
// It did not, for the whole life of this file: the registrar read a Pages-Router
// global App Router never emits, so `?v=` was the literal "dev" on every build and
// this comment described a mechanism that had never run. `service-worker.test.ts`
// now exercises the real file — cache name moves with the id, activate deletes the
// previous build's caches — so the claim is checked rather than asserted.
const _buildId = new URL(self.location.href).searchParams.get("v") ?? "dev";
const STATIC_CACHE = `balance-static-${_buildId}`;
const API_CACHE = `balance-api-${_buildId}`;
// The page documents a session navigated to, `/help` included (#1379). Apart from the static cache,
// so a sign-out can delete every one of them and keep the offline page and the static files.
const PAGES_CACHE = `balance-pages-${_buildId}`;
const OFFLINE_URL = "/";
const MAX_API_CACHE_ENTRIES = 120;

// How many sign-outs this worker has been told of (#1379). A request remembers the count it
// started under, and its answer is stored only while that count still stands: an answer to a
// request the page sent before signing out can land after the sign-out emptied the API cache, and
// storing it put the previous owner's figures straight back.
let signOuts = 0;

const API_CACHEABLE_PATHS = new Set([
  "/api/v1/accounts",
  "/api/v1/budgets/envelopes",
  "/api/v1/categories",
  "/api/v1/transactions",
  "/api/v1/transactions/date-range",
  "/api/v1/sync/status",
  "/api/v1/system/version",
  "/api/v1/system/fx/rates",
]);

function isCacheableApiPath(pathname) {
  if (pathname.startsWith("/api/v1/dashboard/")) {
    return true;
  }
  return API_CACHEABLE_PATHS.has(pathname);
}

async function cacheStaticResponse(request, response) {
  const cache = await caches.open(STATIC_CACHE);
  await cache.put(request, response);
}

async function cachePageResponse(request, response, startedUnder) {
  if (startedUnder !== signOuts) return;
  const cache = await caches.open(PAGES_CACHE);
  // Again after the wait: a sign-out handled meanwhile has deleted this cache.
  if (startedUnder !== signOuts) return;
  await cache.put(request, response);
}

async function trimApiCache(cache, maxEntries) {
  const keys = await cache.keys();
  if (keys.length <= maxEntries) {
    return;
  }
  const staleKeys = keys.slice(0, keys.length - maxEntries);
  await Promise.all(staleKeys.map((entry) => cache.delete(entry)));
}

async function cacheApiResponse(request, response, startedUnder) {
  if (startedUnder !== signOuts) return;
  const contentType = (response.headers.get("content-type") || "").toLowerCase();
  if (!contentType.includes("application/json")) {
    return;
  }

  const cache = await caches.open(API_CACHE);
  // Again after the wait: a sign-out handled meanwhile has deleted this cache.
  if (startedUnder !== signOuts) return;
  await cache.put(request, response);
  await trimApiCache(cache, MAX_API_CACHE_ENTRIES);
}

// THE FIRST SCREEN IN ONE READ (#2696): on the first load of `/` the page sends its first-screen
// reads as one `/api/v1/first-screen?part=…`. Each part that answered 200 is stored here under its
// own address, as its own read would have been, so the offline copies stay as fresh as before; the
// bundle itself is never stored or served from the store (offline, its fetch fails and the page
// reads each part on its own, which the handler below answers from these copies).
const FIRST_SCREEN_PATH = "/api/v1/first-screen";

async function cacheFirstScreenParts(url, response, startedUnder) {
  let parts;
  try {
    parts = (await response.json()).parts;
  } catch {
    return;
  }
  const asked = url.searchParams.getAll("part");
  if (!Array.isArray(parts) || parts.length !== asked.length) return;
  for (let i = 0; i < asked.length; i += 1) {
    const part = parts[i];
    const partUrl = new URL(asked[i], self.location.origin);
    if (partUrl.origin !== self.location.origin || !isCacheableApiPath(partUrl.pathname)) continue;
    if (!part || part.status !== 200 || !("body" in part)) continue;
    if (startedUnder !== signOuts) return;
    const cache = await caches.open(API_CACHE);
    // Again after the wait: a sign-out handled meanwhile has deleted this cache.
    if (startedUnder !== signOuts) return;
    await cache.put(
      partUrl.toString(),
      new Response(JSON.stringify(part.body), { headers: { "Content-Type": "application/json" } }),
    );
  }
  const cache = await caches.open(API_CACHE);
  if (startedUnder === signOuts) await trimApiCache(cache, MAX_API_CACHE_ENTRIES);
}

async function withOfflineCacheHeader(response) {
  const buffer = await response.clone().arrayBuffer();
  const headers = new Headers(response.headers);
  headers.set("x-balance-offline-cache", "hit");
  headers.set("x-balance-cache-mode", "read-only");
  return new Response(buffer, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}

function offlineApiResponse() {
  return new Response(
    JSON.stringify({ detail: "Offline and no cached data available." }),
    {
      status: 503,
      headers: {
        "Content-Type": "application/json",
        "x-balance-offline": "1",
      },
    },
  );
}

/**
 * The help, warmed separately and allowed to fail.
 *
 * `/help` belongs in the cache: it is the one route whose whole purpose is to be readable when
 * something is wrong, and "something is wrong" includes having no network. Its CONTENT already
 * ships inside the JS bundle, so this is only about the route's own document.
 *
 * NOT in `addAll` above, and that is the point: `addAll` is atomic, so one route answering with a
 * redirect to the login page — which is exactly what happens when the worker installs before the
 * session cookie is set — would fail the whole install and leave the app with no offline page at
 * all. A separate, non-atomic warm can miss without taking anything else down. It is retried on
 * every activate, so a session that arrives later still gets it.
 */
async function warmHelp(cache) {
  try {
    const response = await fetch("/help", { credentials: "same-origin", redirect: "error" });
    if (response.ok) await cache.put("/help", response);
  } catch {
    // No session yet, or no network. The navigation handler still falls back to the offline page.
  }
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then(async (cache) => {
      await cache.addAll([
        OFFLINE_URL,
        "/manifest.webmanifest",
        "/android-chrome-192x192.png",
        "/android-chrome-512x512.png",
      ]);
      await warmHelp(await caches.open(PAGES_CACHE));
    }),
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const keys = await caches.keys();
      const keep = new Set([STATIC_CACHE, API_CACHE, PAGES_CACHE]);
      await Promise.all(keys.filter((k) => !keep.has(k)).map((k) => caches.delete(k)));
      // Retried here because install can run before there is a session to fetch `/help` with.
      await warmHelp(await caches.open(PAGES_CACHE));
    })(),
  );
  self.clients.claim();
});

// Sign-out (#1379): `lib/auth/sign-out-purge.ts` posts this before it deletes the API caches. The
// count moves first, so no answer still on its way is stored; the caches go here too, for an
// answer stored while this message was on its way. The pages go with them: a page the session
// navigated to is that session's document. The offline page and the static files stay.
self.addEventListener("message", (event) => {
  if (!event.data || event.data.type !== "balance-signed-out") return;
  signOuts += 1;
  event.waitUntil(
    (async () => {
      const keys = await caches.keys();
      const api = keys.filter((k) => k.startsWith("balance-api-") || k.startsWith("balance-pages-"));
      await Promise.all(api.map((k) => caches.delete(k)));
    })(),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname === FIRST_SCREEN_PATH) {
    event.respondWith(
      (async () => {
        const startedUnder = signOuts;
        const response = await fetch(request);
        if (response.ok) void cacheFirstScreenParts(url, response.clone(), startedUnder);
        return response;
      })(),
    );
    return;
  }

  if (url.pathname.startsWith("/api/")) {
    if (!isCacheableApiPath(url.pathname)) return;

    event.respondWith(
      (async () => {
        const startedUnder = signOuts;
        try {
          const response = await fetch(request);
          if (response.ok) {
            void cacheApiResponse(request, response.clone(), startedUnder);
          }
          return response;
        } catch {
          const cache = await caches.open(API_CACHE);
          const cached = await cache.match(request);
          if (cached) {
            return withOfflineCacheHeader(cached);
          }
          return offlineApiResponse();
        }
      })(),
    );
    return;
  }

  if (request.mode === "navigate") {
    event.respondWith(
      (async () => {
        const startedUnder = signOuts;
        try {
          const response = await fetch(request);
          void cachePageResponse(request, response.clone(), startedUnder);
          return response;
        } catch {
          const cached = await (await caches.open(PAGES_CACHE)).match(request);
          if (cached) {
            return cached;
          }
          const fallback = await (await caches.open(STATIC_CACHE)).match(OFFLINE_URL);
          return fallback || Response.error();
        }
      })(),
    );
    return;
  }

  event.respondWith(
    (async () => {
      const cache = await caches.open(STATIC_CACHE);
      const cached = await cache.match(request);
      if (cached) return cached;

      const response = await fetch(request);
      if (
        response.ok &&
        (request.destination === "style" ||
          request.destination === "script" ||
          request.destination === "image" ||
          request.destination === "font")
      ) {
        void cacheStaticResponse(request, response.clone());
      }
      return response;
    })(),
  );
});

// ── Web Push (X8) ────────────────────────────────────────────────────────────

self.addEventListener("push", (event) => {
  if (!event.data) return;
  let data = {};
  try {
    data = event.data.json();
  } catch {
    data = { title: "Balance", body: event.data.text(), url: "/" };
  }
  const title = data.title || "Balance";
  const options = {
    body: data.body || "",
    icon: "/android-chrome-192x192.png",
    badge: "/favicon-32x32.png",
    tag: data.trigger || "balance-notification",
    data: { url: data.url || "/" },
    requireInteraction: false,
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil(
    clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if (client.url.includes(self.location.origin) && "focus" in client) {
          client.navigate(url);
          return client.focus();
        }
      }
      if (clients.openWindow) return clients.openWindow(url);
    }),
  );
});
