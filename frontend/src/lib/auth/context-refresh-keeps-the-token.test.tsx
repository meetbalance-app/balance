/**
 * A refresh after start-up keeps the app's CSRF token, or reads it again (#2146, item 8).
 *
 * The start-up retries a failed `/auth/me` while the session is live (#2103), but a later refresh
 * did not: the setup form's finish, which signs in, refreshed with a failed `/auth/me` and the app
 * went on signed in with its token cleared, so every write answered 403 until a reload. Such a
 * refresh now keeps the token it holds and asks `/auth/me` again; a refresh whose `/auth/status`
 * fails keeps it too, as it keeps the rest of the state.
 */
import { act, renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

import { api, setCsrfToken } from "@/lib/api";
import { AuthProvider, useAuth } from "./context";

const SIGNED_IN = {
  setup_complete: true,
  authenticated: true,
  username: "reader",
  totp_enabled: true,
  demo_instance: false,
};
const SIGNED_OUT = { ...SIGNED_IN, authenticated: false, username: null };
const me = (csrf_token: string) => ({ username: "reader", totp_enabled: true, csrf_token });

function answer(status: number, body: unknown): Promise<Response> {
  return Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } }),
  );
}
const serverError = () => answer(500, { detail: "Internal Server Error" });

let statusAnswer: () => Promise<Response>;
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

async function tokenOfTheNextWrite(): Promise<string | null> {
  const write = api.preferences.write("dashboard.density", "compact");
  await act(() => vi.advanceTimersByTimeAsync(0));
  await write;
  return writes[writes.length - 1]?.get("X-CSRF-Token") ?? null;
}

beforeEach(() => {
  vi.useFakeTimers();
  client = new QueryClient();
  writes = [];
  meCalls = 0;
  statusAnswer = () => answer(200, SIGNED_IN);
  meAnswers = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/auth/status")) return statusAnswer();
      if (url.endsWith("/auth/me")) {
        meCalls += 1;
        return (meAnswers.shift() ?? (() => answer(200, me("token-from-me"))))();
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

describe("a refresh after start-up and the CSRF token", () => {
  it("keeps the token it holds when /auth/me fails", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await act(() => vi.advanceTimersByTimeAsync(50));
    expect(result.current.loading).toBe(false);

    meAnswers = [serverError];
    await act(() => result.current.refresh());

    expect(result.current.status?.authenticated).toBe(true);
    expect(await tokenOfTheNextWrite()).toBe("token-from-me");
  });

  it("asks /auth/me again after a sign-in whose refresh could not read the token", async () => {
    // The setup form's finish: the app started signed out, the confirm signed it in.
    statusAnswer = () => answer(200, SIGNED_OUT);
    meAnswers = [() => answer(401, { detail: "Authentication required." })];
    const { result } = renderHook(() => useAuth(), { wrapper });
    await act(() => vi.advanceTimersByTimeAsync(50));
    expect(result.current.status?.authenticated).toBe(false);

    statusAnswer = () => answer(200, SIGNED_IN);
    meAnswers = [serverError, () => answer(200, me("token-after-setup"))];
    await act(() => result.current.refresh());
    expect(result.current.status?.authenticated).toBe(true);
    const asked = meCalls;

    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(meCalls).toBe(asked + 1);
    expect(await tokenOfTheNextWrite()).toBe("token-after-setup");
  });

  it("keeps the token it holds when /auth/status fails", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await act(() => vi.advanceTimersByTimeAsync(50));

    statusAnswer = serverError;
    await act(() => result.current.refresh());

    expect(result.current.status?.authenticated).toBe(true);
    expect(await tokenOfTheNextWrite()).toBe("token-from-me");
  });
});

describe("a sign-out the server did not confirm, with a refresh's retry pending (#2166)", () => {
  it("cancels the retry, so the still-live session does not bring the app back", async () => {
    let statusCalls = 0;
    const statusOf = statusAnswer;
    statusAnswer = () => {
      statusCalls += 1;
      return statusOf();
    };
    const { result } = renderHook(() => useAuth(), { wrapper });
    await act(() => vi.advanceTimersByTimeAsync(50));
    expect(result.current.status?.authenticated).toBe(true);

    // A refresh whose /auth/me fails keeps the token and schedules the retry 400 ms on (#2146).
    meAnswers = [serverError];
    await act(() => result.current.refresh());
    const fetchOf = vi.mocked(fetch).getMockImplementation();
    vi.mocked(fetch).mockImplementation((url: string | URL | Request, init?: RequestInit) =>
      String(url).endsWith("/auth/logout") ? serverError() : fetchOf!(url, init),
    );
    await act(() => result.current.logout());
    expect(result.current.signOutUnconfirmed).toBe(true);
    const asked = statusCalls;

    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(result.current.status?.authenticated).toBe(false);
    expect(statusCalls).toBe(asked);
  });
});
