/**
 * A read that never answers fails at a deadline (#1786).
 *
 * The client set none: `get()` carried only the sign-out signal, so a read the server did not
 * answer left its page loading without a word for as long as the tab stayed open
 * (`e2e/bad-api-answers.spec.ts`, the "slow" scenario). Every read now has one; the reads that are
 * slow by nature name a longer one or none, and a write has none.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, authApi } from "./api";

type Call = { url: string; init?: RequestInit };

/** A fetch that never answers, and ends the way the browser's does when its signal aborts. */
function hangingFetch(): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      calls.push({ url, init });
      return new Promise<Response>((_, reject) => {
        init?.signal?.addEventListener("abort", () => reject(init.signal?.reason));
      });
    }),
  );
  return calls;
}

/** Whether a promise has settled yet, and with what error. */
function watch(promise: Promise<unknown>): { settled: boolean; error?: unknown } {
  const state: { settled: boolean; error?: unknown } = { settled: false };
  promise.then(
    () => (state.settled = true),
    (error: unknown) => Object.assign(state, { settled: true, error }),
  );
  return state;
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a read's deadline", () => {
  it("fails a read the server never answers after fifteen seconds, and ends its request", async () => {
    const calls = hangingFetch();
    const read = watch(api.accounts.list());

    await vi.advanceTimersByTimeAsync(14_999);
    expect(read.settled).toBe(false);
    await vi.advanceTimersByTimeAsync(1);

    expect(read.settled).toBe(true);
    expect(read.error).toMatchObject({ name: "ReadDeadlineError" });
    expect(calls[0]?.init?.signal?.aborted).toBe(true);
  });

  it("shows a read answered after six seconds, which the five-second deadline cut (#2087)", async () => {
    // The clock starts at `fetch()`, so it runs while a read waits in the browser's queue: a
    // dashboard's first load put a read two seconds behind before the server saw it.
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init?: RequestInit) =>
          new Promise<Response>((resolve, reject) => {
            init?.signal?.addEventListener("abort", () => reject(init.signal?.reason));
            setTimeout(
              () =>
                resolve(
                  new Response('[{"id":"acc-1"}]', {
                    status: 200,
                    headers: { "content-type": "application/json" },
                  }),
                ),
              6_000,
            );
          }),
      ),
    );
    const read = api.accounts.list();

    await vi.advanceTimersByTimeAsync(6_000);

    await expect(read).resolves.toEqual([{ id: "acc-1" }]);
  });

  it("leaves a read answered in time alone", async () => {
    const signals: (AbortSignal | null | undefined)[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init?: RequestInit) => {
        signals.push(init?.signal);
        return new Response("[]", { status: 200, headers: { "content-type": "application/json" } });
      }),
    );

    await expect(api.accounts.list()).resolves.toEqual([]);
    await vi.advanceTimersByTimeAsync(60_000);

    expect(signals[0]?.aborted).toBe(false);
  });

  it("gives the reads that wait on a probe or another server a longer deadline", async () => {
    hangingFetch();
    const reads = [
      api.sync.status(),
      api.system.health(),
      api.system.ocrHealth(),
      api.system.updateCheck(),
    ].map(watch);

    await vi.advanceTimersByTimeAsync(15_000);
    expect(reads.map((r) => r.settled)).toEqual([false, false, false, false]);
    await vi.advanceTimersByTimeAsync(15_000);

    for (const read of reads) expect(read.error).toMatchObject({ name: "ReadDeadlineError" });
  });

  it("sets none on the reads the backend bounds itself: the bank and the AI provider", async () => {
    const calls = hangingFetch();
    const reads = [
      api.sync.connect(),
      api.sync.listAspsps("NL"),
      api.assistant.digest("week", "en"),
    ].map(watch);

    await vi.advanceTimersByTimeAsync(10 * 60_000);

    expect(reads.map((r) => r.settled)).toEqual([false, false, false]);
    // The sign-out still ends them (#1379).
    for (const call of calls) expect(call.init?.signal).toBeInstanceOf(AbortSignal);
  });

  it("gives the report builder's preview, a read sent as a POST, the read deadline (#1792)", async () => {
    // A POST with no deadline: the builder said nothing for as long as its preview went
    // unanswered, since only a failed preview puts its sentence under the bar.
    const calls = hangingFetch();
    const preview = watch(
      api.reports.preview({
        from_date: "2026-09-01",
        to_date: "2026-09-29",
        config_json: { widgets: [] },
      } as unknown as Parameters<typeof api.reports.preview>[0]),
    );

    await vi.advanceTimersByTimeAsync(14_999);
    expect(preview.settled).toBe(false);
    await vi.advanceTimersByTimeAsync(1);

    expect(preview.error).toMatchObject({ name: "ReadDeadlineError" });
    expect(calls[0]?.init?.method).toBe("POST");
    expect(calls[0]?.init?.signal?.aborted).toBe(true);
  });

  it("gives /auth/status the read deadline, the one every page waits behind (#2004)", async () => {
    // `/auth/status` gates every page: a backend that never answered it kept the whole app on its
    // loading screen, where any other read ends in the page's own sentence.
    const calls = hangingFetch();
    const status = watch(authApi.status());

    await vi.advanceTimersByTimeAsync(14_999);
    expect(status.settled).toBe(false);
    await vi.advanceTimersByTimeAsync(1);

    expect(status.error).toMatchObject({ name: "ReadDeadlineError" });
    expect(calls[0]?.init?.signal?.aborted).toBe(true);
  });

  it("gives the auth reads that check the session more than once the slow deadline (#2004)", async () => {
    // Under a long writer's lock each session check waits about two seconds, and `/auth/me` checks
    // three times: cut at five seconds, the bootstrap opened the app with no CSRF token
    // (`auth/context-slow-me.test.tsx`). They still end, at thirty.
    const calls = hangingFetch();
    const reads = [
      authApi.me(),
      authApi.sessions(),
      authApi.webauthnListCredentials(),
      authApi.recoveryCodesStatus(),
    ].map(watch);

    await vi.advanceTimersByTimeAsync(29_999);
    expect(reads.map((r) => r.settled)).toEqual([false, false, false, false]);
    await vi.advanceTimersByTimeAsync(1);

    for (const read of reads) expect(read.error).toMatchObject({ name: "ReadDeadlineError" });
    for (const call of calls) expect(call.init?.signal?.aborted).toBe(true);
  });

  it("sets none on signing in, a passkey ceremony or any other auth write", async () => {
    const calls = hangingFetch();
    const writes = [
      authApi.login("reader", "secret"),
      authApi.loginTotp("challenge", "123456"),
      authApi.webauthnLoginOptions(),
      authApi.logout(),
    ].map(watch);

    await vi.advanceTimersByTimeAsync(10 * 60_000);

    expect(writes.map((w) => w.settled)).toEqual([false, false, false, false]);
    for (const call of calls) expect(call.init?.signal).toBeUndefined();
  });

  it("sets no deadline on a write", async () => {
    const calls = hangingFetch();
    const writes = [
      api.sync.trigger(),
      api.rules.update(1, { is_active: false }),
      api.rules.delete(1),
      api.preferences.write("k", "v"),
    ].map(watch);

    await vi.advanceTimersByTimeAsync(10 * 60_000);

    expect(writes.map((w) => w.settled)).toEqual([false, false, false, false]);
    for (const call of calls) expect(call.init?.signal).toBeUndefined();
  });
});
