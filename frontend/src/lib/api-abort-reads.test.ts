/**
 * A sign-out aborts the reads still on their way (#1379).
 *
 * `queryClient.cancelQueries()` only abandons a fetch whose query function passes the query's own
 * signal on, and none in this app does: the request went on, and an answer that landed after the
 * sign-out's purge went back into the service worker's cache. Every `get()` carries one shared
 * signal now, which `abortPendingReads()` aborts and replaces.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { abortPendingReads, api } from "./api";

afterEach(() => vi.unstubAllGlobals());

describe("abortPendingReads", () => {
  it("aborts a read already sent, and a read sent afterwards starts unaborted", () => {
    const signals: (AbortSignal | null | undefined)[] = [];
    const fetchStub = vi.fn((_url: string, init?: RequestInit) => {
      signals.push(init?.signal);
      return new Promise<Response>(() => {});
    });
    vi.stubGlobal("fetch", fetchStub);

    void api.accounts.list();
    abortPendingReads();
    void api.accounts.list();

    expect(signals).toHaveLength(2);
    expect(signals[0]?.aborted).toBe(true);
    expect(signals[1]?.aborted).toBe(false);
  });
});
