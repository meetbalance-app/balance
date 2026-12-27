/**
 * The app opens with its CSRF token, also when `/auth/me` answers after a read's deadline (#2004).
 *
 * Under a long writer's lock every session check waits out its lock budget, about two seconds:
 * `/auth/status` checks the session once, `/auth/me` three times, so status answered in about two
 * seconds and me in about six. With the five-second read deadline on `/auth/me` as well, the
 * bootstrap opened the app signed in with no token, and every write after that was refused with
 * 403 "CSRF token is missing or invalid" until the page was reloaded.
 */
import { act, renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

import { api, setCsrfToken } from "@/lib/api";
import { AuthProvider, useAuth } from "./context";

const STATUS = {
  setup_complete: true,
  authenticated: true,
  username: "reader",
  totp_enabled: true,
  demo_instance: false,
};
const ME = { username: "reader", totp_enabled: true, csrf_token: "token-from-me" };

/** An answer that arrives after `ms`, or ends the way the browser's fetch does when aborted. */
function answerAfter(ms: number, body: unknown, signal?: AbortSignal | null): Promise<Response> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(
      () =>
        resolve(
          new Response(JSON.stringify(body), {
            status: 200,
            headers: { "content-type": "application/json" },
          }),
        ),
      ms,
    );
    signal?.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(signal.reason);
    });
  });
}

let writes: Headers[];
let client: QueryClient;
function wrapper({ children }: { children: React.ReactNode }) {
  return (
    <QueryClientProvider client={client}>
      <AuthProvider>{children}</AuthProvider>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.useFakeTimers();
  client = new QueryClient();
  writes = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/auth/status")) return answerAfter(2_000, STATUS, init?.signal);
      if (url.endsWith("/auth/me")) return answerAfter(6_000, ME, init?.signal);
      writes.push(new Headers(init?.headers));
      return answerAfter(0, { items: {} });
    }),
  );
});

afterEach(() => {
  setCsrfToken(null);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a bootstrap whose /auth/me is slow under a held lock (#2004)", () => {
  it("keeps the gate closed until the token is there, and the first write carries it", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(() => vi.advanceTimersByTimeAsync(5_999));
    expect(result.current.loading, "status has answered, me has not: the gate stays closed").toBe(
      true,
    );

    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(result.current.loading).toBe(false);
    expect(result.current.status?.authenticated).toBe(true);

    const write = api.preferences.write("dashboard.density", "compact");
    await act(() => vi.advanceTimersByTimeAsync(0));
    await write;
    expect(writes[0]?.get("X-CSRF-Token")).toBe("token-from-me");
  });
});
