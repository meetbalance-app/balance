/**
 * A read that ran out its deadline is asked once more (#2087, the owner's decision of 6 October
 * 2026), as any other failed read is, and never twice.
 *
 * `retryRead` let every failed read try again a second later except the one that ran out its
 * deadline (#1786). On a first dashboard load a read waits in the browser's queue of six before the
 * server sees it, so the reads that timed out were the ones a second try would have answered: the
 * E2E evidence of #2138 had the envelopes, the questions and the insights month abort at 4.9 s
 * while the server answered the same reads in two to seven seconds.
 *
 * The query client here is the one `components/providers.tsx` builds, as far as a read's failure
 * goes: `retry: retryRead`, TanStack's own delay before the second try. The read is the real
 * `api.accounts.list()`, with its real deadline; only `fetch` is a stand-in.
 */
import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "./api";
import { retryRead } from "./read-deadline";

const ANSWER = [{ id: "acc-1" }];

/** Each call to `fetch` takes the next behaviour: "hang" never answers (until its signal aborts),
 *  "answer" answers at once. Returns the URLs asked, in order. */
function fetchesThat(...behaviours: ("hang" | "answer")[]): string[] {
  const asked: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const behaviour = behaviours[asked.length] ?? "hang";
      asked.push(url);
      if (behaviour === "answer") {
        return Promise.resolve(
          new Response(JSON.stringify(ANSWER), {
            status: 200,
            headers: { "content-type": "application/json" },
          }),
        );
      }
      return new Promise<Response>((_, reject) => {
        init?.signal?.addEventListener("abort", () => reject(init.signal?.reason));
      });
    }),
  );
  return asked;
}

function read(client: QueryClient) {
  const state: { data?: unknown; error?: unknown; settled: boolean } = { settled: false };
  client.fetchQuery({ queryKey: ["accounts"], queryFn: api.accounts.list }).then(
    (data) => Object.assign(state, { settled: true, data }),
    (error: unknown) => Object.assign(state, { settled: true, error }),
  );
  return state;
}

let client: QueryClient;

beforeEach(() => {
  vi.useFakeTimers();
  client = new QueryClient({ defaultOptions: { queries: { retry: retryRead } } });
});
afterEach(() => {
  client.clear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a read that ran out its deadline", () => {
  it("is asked once more, and the second answer is what the reader gets", async () => {
    const asked = fetchesThat("hang", "answer");
    const state = read(client);

    await vi.advanceTimersByTimeAsync(15_000);
    expect(state.settled).toBe(false);
    expect(asked).toHaveLength(1);
    // TanStack waits a second before the second try.
    await vi.advanceTimersByTimeAsync(1_000);

    expect(asked).toHaveLength(2);
    expect(state).toEqual({ settled: true, data: ANSWER });
  });

  it("fails on the second deadline, and is not asked a third time", async () => {
    const asked = fetchesThat("hang", "hang", "answer");
    const state = read(client);

    await vi.advanceTimersByTimeAsync(15_000 + 1_000 + 14_999);
    expect(state.settled).toBe(false);
    await vi.advanceTimersByTimeAsync(1);

    expect(state.error).toMatchObject({ name: "ReadDeadlineError" });
    await vi.advanceTimersByTimeAsync(60_000);
    expect(asked).toHaveLength(2);
  });
});
