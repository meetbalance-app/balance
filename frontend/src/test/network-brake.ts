import { expect, vi } from "vitest";

/**
 * THE NETWORK BRAKE (#1907): a test that fetches without a mock fails, at once, naming itself and
 * the URL.
 *
 * jsdom's page lives at http://localhost:3000, so a fetch nobody mocked asked the box's own origin:
 * on a box where Balance runs, that is the live app. During the full gate of 1 October 2026 the
 * service log of DEV filled with 401s on `/api/v1/region`, `financial-health` and `activity/recent`,
 * and one test hung for an hour while DEV's backend was stuck. In CI nothing listens there and the
 * same fetch failed at once, so the two machines ran different tests.
 *
 * The brake REJECTS the fetch, so nothing waits on a network and nothing reaches one, and it
 * RECORDS it, because a rejected fetch inside a query is an error state a test can pass straight
 * through: the setup's `afterEach` fails the test that made it (`assertNoUnmockedFetch`). A `data:`
 * or `blob:` URL never leaves the process and goes through to the real fetch.
 *
 * A test mocks the fetch it needs with `vi.stubGlobal("fetch", …)` or
 * `vi.spyOn(globalThis, "fetch")`, mocks the hook or the `api` call above it, or names the paths
 * its screen reads with `answerFetches`.
 */

const unmocked: string[] = [];

function urlOf(input: RequestInfo | URL): string {
  const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
  try {
    return new URL(raw, window.location.href).href;
  } catch {
    return raw;
  }
}

/** The fetch every test starts with: `realFetch` for a `data:` or `blob:` URL, a refusal else. */
export function networkBrake(realFetch: typeof fetch): typeof fetch {
  return (input: RequestInfo | URL, init?: RequestInit) => {
    const url = urlOf(input);
    if (/^(?:data|blob):/i.test(url)) return realFetch(input, init);
    const test = expect.getState().currentTestName ?? "a test that has ended";
    const message =
      `Network brake (#1907): "${test}" fetched ${url} without a mock. ` +
      `Mock it with vi.stubGlobal("fetch", …) or vi.spyOn(globalThis, "fetch"), or mock the hook ` +
      `or the api call that makes it.`;
    unmocked.push(message);
    return Promise.reject(new TypeError(message));
  };
}

/** Fails with every fetch the brake refused since the last call, and forgets them. */
export function assertNoUnmockedFetch(): void {
  if (unmocked.length === 0) return;
  const refused = unmocked.splice(0);
  throw new Error(refused.join("\n"));
}

/** A path that is answered by nothing at all: the fetch fails, as it does against a server that is
 *  not there. For a read the test does not look at, so the screen behaves as it did in CI. */
export const NO_ANSWER = Symbol("no answer");

/**
 * Answers the API paths a test's screen reads, for the test that calls it (#1907): a path's JSON
 * with a 200, or `NO_ANSWER`. The query string is not part of the path. Any other URL still meets
 * the brake. Call it in `beforeEach`; the setup's `vi.restoreAllMocks` takes it off after the test.
 */
export function answerFetches(routes: Readonly<Record<string, unknown>>): void {
  const brake = globalThis.fetch;
  vi.spyOn(globalThis, "fetch").mockImplementation(
    (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(urlOf(input)).pathname;
      if (!Object.hasOwn(routes, path)) return brake(input, init);
      const answer = routes[path];
      if (answer === NO_ANSWER) {
        return Promise.reject(new TypeError(`fetch failed: ${path} is answered by nothing here`));
      }
      return Promise.resolve(
        new Response(JSON.stringify(answer), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    },
  );
}
