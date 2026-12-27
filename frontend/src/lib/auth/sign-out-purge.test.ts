/**
 * The worker hears of a sign-out before the purge deletes its caches (#1379).
 *
 * An answer to a request sent before the sign-out can still reach the service worker after the
 * purge has emptied its API cache, and the worker stored it: the previous owner's figures, back
 * where the purge had just taken them away. `public/sw.js` stores no answer to a request older than
 * the last sign-out it was told of — so it has to be told, and before the caches go.
 */
import { QueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { purgeSignedInData } from "./sign-out-purge";

afterEach(() => {
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, "serviceWorker");
});

describe("purgeSignedInData", () => {
  it("tells the worker in control before it deletes the API caches", async () => {
    const order: string[] = [];
    const postMessage = vi.fn(() => order.push("told the worker"));
    Object.defineProperty(navigator, "serviceWorker", {
      configurable: true,
      value: { controller: { postMessage } },
    });
    const stores = new Set(["balance-api-b1", "balance-static-b1"]);
    vi.stubGlobal("caches", {
      keys: async () => [...stores],
      delete: async (name: string) => {
        order.push(`deleted ${name}`);
        return stores.delete(name);
      },
    });

    await purgeSignedInData(new QueryClient());

    expect(postMessage).toHaveBeenCalledWith({ type: "balance-signed-out" });
    expect(order).toEqual(["told the worker", "deleted balance-api-b1"]);
  });

  it("deletes the stored pages too, without a worker in control, and keeps the static cache", async () => {
    // A page the session navigated to is that session's document (#1379); the offline page and the
    // static files sit in `balance-static-*`, which the login screen needs offline.
    const stores = new Set(["balance-api-b1", "balance-pages-b1", "balance-static-b1"]);
    vi.stubGlobal("caches", {
      keys: async () => [...stores],
      delete: async (name: string) => stores.delete(name),
    });

    await purgeSignedInData(new QueryClient());

    expect([...stores]).toEqual(["balance-static-b1"]);
  });
});
