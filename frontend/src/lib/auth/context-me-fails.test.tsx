/**
 * The app opens with its CSRF token, also when `/auth/me` fails once at start-up (#2103).
 *
 * The bootstrap asks `/auth/status` and `/auth/me` side by side and takes the token from the
 * second. When status said signed in and me failed — a 5xx, a dropped connection — it finished the
 * start-up anyway, signed in and with no token, and every write after that was refused with 403
 * until the page was reloaded. Such an answer now runs the start-up's own retry instead.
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

function answer(status: number, body: unknown): Promise<Response> {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } }),
  );
}

let meAnswers: (() => Promise<Response>)[];
let meCalls: number;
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
  meCalls = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/auth/status")) return answer(200, STATUS);
      if (url.endsWith("/auth/me")) {
        meCalls += 1;
        return (meAnswers.shift() ?? (() => answer(200, ME)))();
      }
      writes.push(new Headers(init?.headers));
      return answer(200, { items: {} });
    }),
  );
});

afterEach(() => {
  setCsrfToken(null);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a start-up whose /auth/me fails while the session is live (#2103)", () => {
  it.each([
    ["a server error (500)", () => answer(500, { detail: "Internal Server Error" })],
    ["no network", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("on %s keeps the gate closed, asks again, and opens with the token", async (_, failure) => {
    meAnswers = [failure];
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(() => vi.advanceTimersByTimeAsync(50));
    expect(meCalls).toBe(1);
    expect(result.current.loading, "signed in with no token: the start-up is not over").toBe(true);

    // The start-up's own retry, 400 ms after the first failure.
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(meCalls).toBe(2);
    expect(result.current.loading).toBe(false);
    expect(result.current.status?.authenticated).toBe(true);

    const write = api.preferences.write("dashboard.density", "compact");
    await act(() => vi.advanceTimersByTimeAsync(0));
    await write;
    expect(writes[0]?.get("X-CSRF-Token")).toBe("token-from-me");
  });

  it("still opens signed out when /auth/me refuses a visitor with no session", async () => {
    meAnswers = [() => answer(401, { detail: "Authentication required." })];
    vi.mocked(fetch).mockImplementation((url: string | URL | Request) =>
      String(url).endsWith("/auth/status")
        ? answer(200, { ...STATUS, authenticated: false, username: null })
        : answer(401, { detail: "Authentication required." }),
    );
    const { result } = renderHook(() => useAuth(), { wrapper });

    await act(() => vi.advanceTimersByTimeAsync(50));
    expect(result.current.loading).toBe(false);
    expect(result.current.status?.authenticated).toBe(false);
  });
});
