import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * THE MIRROR AND THE TRUTH.
 *
 * The server holds the reader's choices; `localStorage` holds a copy so the first frame can be
 * painted without waiting for a request. Three properties carry that arrangement, and all three
 * are the kind that fail silently:
 *
 *   · a browser whose choices the server has never seen must PUSH them up — that is the whole
 *     migration, and the backend cannot do it because it cannot see `localStorage`. Get it wrong
 *     and every existing install opens on the default board once;
 *   · a browser whose mirror disagrees with the server must take the SERVER's answer and tell the
 *     live consumers, or the reader opens their laptop and sees the default until they refresh;
 *   · a write survives if EITHER side took it, so a private window no longer means the change is
 *     lost — and must not be reported as if it were.
 */

const server: {
  items: Record<string, string>;
  writes: [string, string][];
  fail: boolean;
  /** The server is reachable but refuses the WRITE — the 403 shape that shipped. */
  rejectWrites: boolean;
} = { items: {}, writes: [], fail: false, rejectWrites: false };

vi.mock("@/lib/api", () => ({
  api: {
    preferences: {
      read: () =>
        server.fail
          ? Promise.reject(new Error("offline"))
          : Promise.resolve({ items: server.items }),
      write: (key: string, value: string) => {
        if (server.fail) return Promise.reject(new Error("offline"));
        if (server.rejectWrites) return Promise.reject(new Error("403 CSRF"));
        server.writes.push([key, value]);
        server.items[key] = value;
        return Promise.resolve({ items: server.items });
      },
    },
  },
}));

import {
  READER_PREFS,
  onReaderPrefChange,
  readLocal,
  syncReaderPrefs,
  writePreference,
} from "./reader-prefs";

beforeEach(() => {
  server.items = {};
  server.writes = [];
  server.fail = false;
  server.rejectWrites = false;
  localStorage.clear();
});
afterEach(() => vi.restoreAllMocks());

describe("an adoption that the server refuses", () => {
  it("is COUNTED, not swallowed — the caller has to be able to see it", async () => {
    /* This shipped broken, and the measurement after the deploy is what found it. The three
       adoption writes came back 403 (the CSRF token is set when `/auth/me` resolves, and the
       sync ran first); a bare `.catch()` made them vanish. An existing reader would have kept
       their board in this browser and met the default on their next device, silently — the one
       thing this module exists to prevent. */
    localStorage.setItem(READER_PREFS["dashboard.config"], '{"hidden":["goals"]}');
    localStorage.setItem(READER_PREFS.theme, "dark");
    server.rejectWrites = true;

    const result = await syncReaderPrefs();

    expect(result.failed, "two choices could not travel").toBe(2);
    expect(result.adopted).toBe(0);
  });

  it("counts the ones that did land", async () => {
    localStorage.setItem(READER_PREFS.theme, "dark");
    const result = await syncReaderPrefs();
    expect(result).toEqual({ adopted: 1, failed: 0 });
  });
});

describe("an install that has never used the server", () => {
  it("hands this browser's existing choices up, so an upgrade loses nothing", async () => {
    localStorage.setItem(READER_PREFS["dashboard.config"], '{"hidden":["goals"]}');
    localStorage.setItem(READER_PREFS.theme, "dark");

    await syncReaderPrefs();

    expect(Object.fromEntries(server.writes)).toEqual({
      "dashboard.config": '{"hidden":["goals"]}',
      theme: "dark",
    });
  });

  it("pushes nothing for a key this browser never chose either", async () => {
    await syncReaderPrefs();
    expect(server.writes).toEqual([]);
  });
});

describe("a second device", () => {
  it("takes the reader's board instead of its own default", async () => {
    server.items = { "dashboard.config": '{"hidden":["currency"]}' };
    await syncReaderPrefs();
    expect(readLocal("dashboard.config")).toBe('{"hidden":["currency"]}');
  });

  it("tells the live consumers, so the screen changes without a reload", async () => {
    server.items = { "dashboard.rest": "1" };
    const heard: [string, string | null][] = [];
    const off = onReaderPrefChange((k, v) => heard.push([k, v]));
    await syncReaderPrefs();
    off();
    expect(heard).toEqual([["dashboard.rest", "1"]]);
  });

  it("says nothing when the two already agree — which is every load after the first", async () => {
    localStorage.setItem(READER_PREFS.theme, "dark");
    server.items = { theme: "dark" };
    const heard: string[] = [];
    const off = onReaderPrefChange((k) => heard.push(k));
    await syncReaderPrefs();
    off();
    expect(heard).toEqual([]);
    expect(server.writes).toEqual([]);
  });
});

describe("when a side is unavailable", () => {
  it("keeps the board in front of the reader if the server cannot be reached", async () => {
    localStorage.setItem(READER_PREFS.theme, "dark");
    server.fail = true;
    // Nothing adopted and nothing failed: an unreachable server is not a refused write, and the
    // caller must be able to tell those apart — the second deserves a retry, the first does not.
    await expect(syncReaderPrefs()).resolves.toEqual({ adopted: 0, failed: 0 });
    expect(readLocal("theme"), "the mirror is untouched").toBe("dark");
  });

  it("survives a blocked localStorage once the server has taken it", async () => {
    // The contract that changed on 30 aug 2026: before the server existed this had to answer
    // false, and the app said "not saved on this device" — true then, and a false alarm now.
    const setItem = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("QuotaExceededError");
    });
    await expect(writePreference("theme", "light")).resolves.toBe(true);
    setItem.mockRestore();
  });

  it("reports false only when BOTH sides refused", async () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("QuotaExceededError");
    });
    server.fail = true;
    await expect(writePreference("theme", "light")).resolves.toBe(false);
    setItem.mockRestore();
  });
});

describe("what deliberately stays on this device", () => {
  it("carries neither the app lock nor the offline stamp", () => {
    // A credential registered here is not a credential there; and the offline stamp says when
    // THIS browser last reached the API, so sharing it would date another device's data wrongly.
    const mirrored = Object.values(READER_PREFS);
    expect(mirrored.some((k) => k.includes("app-lock.v1"))).toBe(false);
    expect(mirrored).not.toContain("balance.offline.last-live-read-at");
  });
});
