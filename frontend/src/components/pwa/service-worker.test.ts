import { describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

/**
 * The service worker's cache invalidation, exercised rather than described.
 *
 * `public/sw.js` says: "Cache name is derived from the ?v= query string passed during
 * registration so each new build automatically invalidates old caches." That sentence
 * was true of the code and false in practice for the whole life of the file — the
 * registrar fed it `?v=dev` on every build, because it read `__NEXT_DATA__.buildId`,
 * a Pages-Router global App Router does not emit. The mechanism never ran once.
 *
 * So this test runs the REAL file. It loads `public/sw.js` into a stubbed worker
 * scope with two different `?v=` values and asserts the three things that have to
 * hold for an update to reach a user who does not hard-refresh:
 *
 *   1. the cache NAME moves with the build id
 *   2. `activate` DELETES the previous build's caches
 *   3. `activate` KEEPS the current build's caches
 *
 * A comment cannot make those true. This can.
 */

const SW_SOURCE = readFileSync(resolve(__dirname, "../../../public/sw.js"), "utf8");

class FakeCache {
  entries = new Map<string, unknown>();
  async put(req: Request | string, res: unknown) {
    this.entries.set(typeof req === "string" ? req : req.url, res);
  }
  async match(req: Request | string) {
    return this.entries.get(typeof req === "string" ? req : req.url);
  }
  async addAll(urls: string[]) {
    for (const u of urls) this.entries.set(u, { ok: true });
  }
  async keys() {
    return [...this.entries.keys()];
  }
  async delete(k: string) {
    return this.entries.delete(k);
  }
}

class FakeCacheStorage {
  stores = new Map<string, FakeCache>();
  async open(name: string) {
    const existing = this.stores.get(name);
    if (existing) return existing;
    const created = new FakeCache();
    this.stores.set(name, created);
    return created;
  }
  async keys() {
    return [...this.stores.keys()];
  }
  async delete(name: string) {
    return this.stores.delete(name);
  }
}

type Listener = (event: { waitUntil: (p: unknown) => void }) => void;

/** What the worker's `fetch` reaches: an answer to every request, unless a test brings its own. */
type Network = (request: unknown) => Promise<unknown>;

/** Evaluate the real sw.js against a stubbed ServiceWorkerGlobalScope. */
function loadServiceWorker(
  swUrl: string,
  caches: FakeCacheStorage,
  network: Network = async () => ({ ok: true, clone: () => ({}) }),
) {
  const listeners = new Map<string, Listener[]>();
  const self = {
    location: { href: swUrl, origin: new URL(swUrl).origin },
    addEventListener: (type: string, fn: Listener) => {
      listeners.set(type, [...(listeners.get(type) ?? []), fn]);
    },
    skipWaiting: vi.fn(),
    clients: { claim: vi.fn(), matchAll: vi.fn(async () => []) },
    registration: { showNotification: vi.fn() },
  };
  const factory = new Function(
    "self",
    "caches",
    "fetch",
    "Response",
    "URL",
    "console",
    "clients",
    SW_SOURCE,
  );
  factory(self, caches, vi.fn(network), class {}, URL, console, self.clients);

  const fire = async (type: string) => {
    const pending: unknown[] = [];
    for (const fn of listeners.get(type) ?? []) fn({ waitUntil: (p) => pending.push(p) });
    await Promise.all(pending);
  };
  /** Any other event, with the fields the worker reads from it (#1379). */
  const dispatch = async (type: string, event: object) => {
    const pending: unknown[] = [];
    for (const fn of listeners.get(type) ?? []) {
      fn({ ...event, waitUntil: (p) => pending.push(p) });
    }
    await Promise.all(pending);
  };
  return { fire, dispatch, self };
}

/** Install one build, and report which cache names it created. */
async function installBuild(buildId: string, caches: FakeCacheStorage) {
  const sw = loadServiceWorker(`https://app.test/sw.js?v=${buildId}`, caches);
  await sw.fire("install");
  return sw;
}

describe("service worker cache invalidation", () => {
  it("derives the cache name from the ?v= build id", async () => {
    const caches = new FakeCacheStorage();
    await installBuild("build-111", caches);
    expect(await caches.keys()).toContain("balance-static-build-111");
  });

  it("moves the cache name when the build id changes", async () => {
    const a = new FakeCacheStorage();
    await installBuild("build-111", a);
    const b = new FakeCacheStorage();
    await installBuild("build-222", b);

    expect(await a.keys()).toContain("balance-static-build-111");
    expect(await b.keys()).toContain("balance-static-build-222");
    expect(await b.keys()).not.toContain("balance-static-build-111");
  });

  it("deletes the previous build's caches on activate, and keeps its own", async () => {
    const caches = new FakeCacheStorage();

    // Build 1 installs and warms its caches — including an API cache, which only the
    // fetch path creates in real use.
    await installBuild("build-111", caches);
    await caches.open("balance-api-build-111");
    expect(await caches.keys()).toEqual(
      expect.arrayContaining(["balance-static-build-111", "balance-api-build-111"]),
    );

    // Build 2 ships. Its worker installs, then activates.
    const next = await installBuild("build-222", caches);
    await next.fire("activate");

    const remaining = await caches.keys();
    expect(remaining).toContain("balance-static-build-222");
    expect(remaining).not.toContain("balance-static-build-111");
    expect(remaining).not.toContain("balance-api-build-111");
  });

  it("REGRESSION: a constant build id cannot invalidate anything", async () => {
    // The shipped bug, encoded. Both builds registered at ?v=dev, so the second
    // "new" worker reused the first's cache and activate found nothing stale to
    // remove — the user kept the old shell. If this ever passes with the two names
    // differing, the registrar has started feeding a real id again.
    const caches = new FakeCacheStorage();
    await installBuild("dev", caches);
    const stale = await caches.open("balance-static-dev");
    await stale.put("/app.js", { build: 1 });

    const second = await installBuild("dev", caches);
    await second.fire("activate");

    // The static family only: the pages cache (#1379) sits beside it under the same constant id.
    expect((await caches.keys()).filter((k) => k.startsWith("balance-static-"))).toEqual([
      "balance-static-dev",
    ]);
    expect(await stale.match("/app.js")).toEqual({ build: 1 });
  });

  it("calls skipWaiting on install and claims clients on activate", async () => {
    // Without both, a new worker sits in `waiting` until every tab closes — so even a
    // correct build id would not reach an open tab.
    const caches = new FakeCacheStorage();
    const sw = await installBuild("build-333", caches);
    expect(sw.self.skipWaiting).toHaveBeenCalled();
    await sw.fire("activate");
    expect(sw.self.clients.claim).toHaveBeenCalled();
  });
});

/**
 * An answer that lands after a sign-out is not stored (#1379).
 *
 * The sign-out deletes every `balance-api-*` cache, but a request the page sent before it can still
 * be on its way, and the worker stored whatever came back: the previous owner's accounts, in the
 * cache the sign-out had just emptied. The page tells the worker first now (`sign-out-purge.ts`),
 * and from that message on the worker stores no answer to a request that started before it.
 */
describe("sign-out and the worker's API cache", () => {
  const ACCOUNTS = { method: "GET", url: "https://app.test/api/v1/accounts", mode: "cors" };
  const SIGNED_OUT = { data: { type: "balance-signed-out" } };

  /** The worker with one read of the accounts on its way; `land()` lets the answer arrive. */
  async function oneReadOnItsWay(caches: FakeCacheStorage) {
    let arrive: (answer: unknown) => void = () => {};
    const network = () => new Promise((resolve) => (arrive = resolve));
    const sw = loadServiceWorker("https://app.test/sw.js?v=b1", caches, network);
    let responded: unknown;
    const respondWith = (answer: unknown) => {
      responded = answer;
    };
    await sw.dispatch("fetch", { request: ACCOUNTS, respondWith });
    const land = async () => {
      const json = { get: () => "application/json" };
      arrive({ ok: true, headers: json, clone: () => ({ ok: true, headers: json }) });
      await responded;
      // The store runs behind the answer (`void cacheApiResponse`); a macrotask lets it finish.
      await new Promise((resolve) => setTimeout(resolve, 0));
    };
    return { sw, land };
  }

  it("stores an answer that lands while the session lasts", async () => {
    // The control: without it, "not stored" below could be a store this harness cannot see.
    const caches = new FakeCacheStorage();
    const { land } = await oneReadOnItsWay(caches);
    await land();
    expect(await (await caches.open("balance-api-b1")).keys()).toEqual([ACCOUNTS.url]);
  });

  it("stores no answer that lands after the sign-out", async () => {
    const caches = new FakeCacheStorage();
    const { sw, land } = await oneReadOnItsWay(caches);
    await sw.dispatch("message", SIGNED_OUT);
    await land();
    expect(await caches.keys()).not.toContain("balance-api-b1");
  });

  it("deletes its API caches on the message, and keeps the shell", async () => {
    const caches = new FakeCacheStorage();
    const sw = await installBuild("b1", caches);
    await (await caches.open("balance-api-b1")).put("/api/v1/accounts", { owner: "previous" });
    await sw.dispatch("message", SIGNED_OUT);
    expect(await caches.keys()).toEqual(["balance-static-b1"]);
  });

  it("keeps no page in any cache after the sign-out, only the offline page and the static files", async () => {
    // A page the worker stored while signed in is that session's document; after the sign-out no
    // cache may hold one. `/help` is a page too, warmed with the session at install.
    const caches = new FakeCacheStorage();
    const sw = await installBuild("b1", caches);
    const page = { method: "GET", url: "https://app.test/transactions", mode: "navigate" };
    let responded: unknown;
    await sw.dispatch("fetch", {
      request: page,
      respondWith: (answer: unknown) => (responded = answer),
    });
    await responded;
    await new Promise((resolve) => setTimeout(resolve, 0));
    const stored = async () =>
      (
        await Promise.all(
          (await caches.keys()).map(async (name) => (await caches.open(name)).keys()),
        )
      ).flat();
    expect(await stored()).toEqual(expect.arrayContaining([page.url, "/help"]));

    await sw.dispatch("message", SIGNED_OUT);

    const left = await stored();
    expect(left).not.toContain(page.url);
    expect(left).not.toContain("/help");
    expect(left).toEqual(
      expect.arrayContaining(["/", "/manifest.webmanifest", "/android-chrome-192x192.png"]),
    );
  });

  it("still answers a page offline from what it stored, and with the offline page after the sign-out", async () => {
    const caches = new FakeCacheStorage();
    let online = true;
    const network = async () => {
      if (!online) throw new Error("offline");
      return { ok: true, clone: () => ({ body: "page" }) };
    };
    const sw = loadServiceWorker("https://app.test/sw.js?v=b1", caches, network);
    await sw.fire("install");
    const page = { method: "GET", url: "https://app.test/transactions", mode: "navigate" };
    const open = async () => {
      let responded: unknown;
      await sw.dispatch("fetch", {
        request: page,
        respondWith: (answer: unknown) => (responded = answer),
      });
      const answer = await responded;
      await new Promise((resolve) => setTimeout(resolve, 0));
      return answer;
    };
    await open();
    online = false;
    expect(await open()).toEqual({ body: "page" });

    await sw.dispatch("message", SIGNED_OUT);
    expect(await open()).toEqual({ ok: true });
  });
});

describe("the first screen's one read and the worker's API cache (#2696)", () => {
  const PARTS = [
    "/api/v1/accounts",
    "/api/v1/dashboard/summary?from_date=2026-11-01&to_date=2026-11-11",
    "/api/v1/preferences",
    "/api/v1/dashboard/alerts",
  ];
  const BUNDLE_URL = `https://app.test/api/v1/first-screen?${PARTS.map((p) => `part=${encodeURIComponent(p)}`).join("&")}`;
  const BODY = {
    parts: [
      { status: 200, body: [{ id: "acc-1" }] },
      { status: 200, body: { total: "1.00" } },
      { status: 200, body: { theme: "dark" } },
      { status: 500 },
    ],
  };

  async function bundleLands(caches: FakeCacheStorage, signOutFirst = false) {
    let arrive: (answer: unknown) => void = () => {};
    const network = () => new Promise((resolve) => (arrive = resolve));
    const sw = loadServiceWorker("https://app.test/sw.js?v=b1", caches, network);
    let responded: unknown;
    await sw.dispatch("fetch", {
      request: { method: "GET", url: BUNDLE_URL, mode: "cors" },
      respondWith: (answer: unknown) => (responded = answer),
    });
    if (signOutFirst) await sw.dispatch("message", { data: { type: "balance-signed-out" } });
    arrive({ ok: true, clone: () => ({ json: async () => BODY }) });
    await responded;
    await new Promise((resolve) => setTimeout(resolve, 0));
  }

  it("stores each part that answered under its own address, the reads it caches anyway only", async () => {
    const caches = new FakeCacheStorage();
    await bundleLands(caches);
    expect((await (await caches.open("balance-api-b1")).keys()).sort()).toEqual(
      [`https://app.test${PARTS[0]}`, `https://app.test${PARTS[1]}`].sort(),
    );
  });

  it("stores no part of a bundle that lands after the sign-out", async () => {
    const caches = new FakeCacheStorage();
    await bundleLands(caches, true);
    expect(await caches.keys()).not.toContain("balance-api-b1");
  });
});
