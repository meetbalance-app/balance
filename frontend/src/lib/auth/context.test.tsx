/**
 * The name is known the moment the login lands — the avatar's "?" after signing in.
 *
 * WHAT WAS SEEN, on the demo instance, 13 September 2026: log in, and the account button top
 * right reads "?" until the page is refreshed. `/auth/status` withholds the username while logged
 * out, so the status held before the login has `username: null`; `markAuthenticated` spread that
 * status and flipped `authenticated` — and every consumer that derives a letter from the name
 * (`header.tsx`, `mobile-header.tsx`, the phone dashboard's greeting) read `null` until the next
 * full bootstrap. The login responses all carry the name, so it travels with the token.
 */
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

// Logged out: the status carries no name — the shape the defect grew from.
const status = vi.fn(() =>
  Promise.resolve({
    setup_complete: true,
    authenticated: false,
    username: null,
    totp_enabled: true,
    demo_instance: true,
  }),
);

const logout = vi.fn(() => Promise.resolve());
// Logged out, `/auth/me` refuses; a test with a live session answers it (#2103: a failed one
// at start-up holds the gate closed and asks again).
const me = vi.fn((): Promise<unknown> => Promise.reject(new Error("401")));
const abortPendingReads = vi.fn();
// The provider hands its 401 handler to the API layer; kept here so a test can answer with a 401.
let unauthorized: (() => void) | null = null;

vi.mock("@/lib/api", () => ({
  abortPendingReads: () => abortPendingReads(),
  authApi: {
    status: () => status(),
    me: () => me(),
    logout: () => logout(),
  },
  setCsrfToken: vi.fn(),
  setUnauthorizedHandler: (handler: (() => void) | null) => {
    unauthorized = handler;
  },
}));

import { isAppLockSessionUnlocked, setAppLockSessionUnlocked } from "@/lib/security/app-lock";
import { AuthProvider, useAuth } from "./context";

// The provider reads the query client — its sign-out clears it — so it mounts inside one, as it
// does in `providers.tsx`.
let client: QueryClient;
function wrapper({ children }: { children: React.ReactNode }) {
  return (
    <QueryClientProvider client={client}>
      <AuthProvider>{children}</AuthProvider>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  client = new QueryClient();
  status.mockClear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("markAuthenticated", () => {
  it("carries the username, so the avatar has its letter before any refresh", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.status?.username, "logged out, no name — the starting state").toBeNull();

    act(() => {
      result.current.markAuthenticated("csrf-token", "demo");
    });

    expect(result.current.status?.authenticated).toBe(true);
    expect(
      result.current.status?.username,
      "the name must not wait for the next /auth/status read",
    ).toBe("demo");
    // And it did not BUY the name with a second bootstrap: `/auth/status` with a session can
    // stall on the idle-touch write while the first-run seed holds the database, so a refresh
    // here would make the login itself look hung. The response already carried it.
    expect(status).toHaveBeenCalledTimes(1);
  });
});

/**
 * Sign-out takes the previous owner's figures off the device (#1379).
 *
 * It removed one localStorage key and nothing else: the service worker's `balance-api-*` cache —
 * accounts, transactions, budgets, every dashboard card — stayed for whoever opened the app next,
 * offline, and the query cache in memory stayed too, from which the persister wrote the removed key
 * straight back on its next event.
 */
describe("logout", () => {
  it("clears the worker's API caches and the query cache, and keeps the app shell", async () => {
    const stores = new Set(["balance-api-b1", "balance-api-b0", "balance-static-b1"]);
    vi.stubGlobal("caches", {
      keys: async () => [...stores],
      delete: async (name: string) => stores.delete(name),
    });
    client.setQueryData(["accounts"], [{ id: "acc-1" }]);
    window.localStorage.setItem("balance-rq-cache", "{}");
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));

    await act(async () => {
      await result.current.logout();
    });

    expect(logout).toHaveBeenCalledTimes(1);
    // The shell stays: the login screen needs it offline, and it carries no API data.
    expect([...stores]).toEqual(["balance-static-b1"]);
    // An empty in-memory cache is what keeps the removed key removed: the persister writes from it.
    expect(client.getQueryCache().getAll()).toHaveLength(0);
    expect(window.localStorage.getItem("balance-rq-cache")).toBeNull();
  });

  it("aborts the reads still on their way before it signs out", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    abortPendingReads.mockClear();
    logout.mockClear();

    await act(async () => {
      await result.current.logout();
    });

    // `cancelQueries` alone only abandoned them, and an answer after the purge refilled the cache.
    const [aborted] = abortPendingReads.mock.invocationCallOrder;
    const [signedOut] = logout.mock.invocationCallOrder;
    expect(aborted).toBeLessThan(signedOut ?? 0);
  });

  it("a 401 that ends a signed-in session clears the same copies", async () => {
    const stores = new Set(["balance-api-b1", "balance-static-b1"]);
    vi.stubGlobal("caches", {
      keys: async () => [...stores],
      delete: async (name: string) => stores.delete(name),
    });
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    act(() => {
      result.current.markAuthenticated("csrf-token", "demo");
    });
    client.setQueryData(["accounts"], [{ id: "acc-1" }]);

    // What `api.ts` calls on a 401: an expired session, or one signed out from another device.
    act(() => {
      unauthorized?.();
    });

    expect(result.current.status?.authenticated).toBe(false);
    await waitFor(() => expect([...stores]).toEqual(["balance-static-b1"]));
    expect(client.getQueryCache().getAll()).toHaveLength(0);
  });
});

/**
 * A plain sign-out the server did not confirm says so (#2016). `logout()` swallowed a failed
 * `/auth/logout` in an empty catch: the screen said signed out while the session stayed valid until
 * it expired — and where the server still answered, the refresh after it read that live session
 * and put the app back. The figures leave the device all the same; the sign-in screen says the
 * server did not get it.
 */
describe("a sign-out the server did not confirm (#2016)", () => {
  const signedIn = {
    setup_complete: true,
    authenticated: true,
    username: "demo",
    totp_enabled: true,
    demo_instance: false,
  };
  const loggedOut = status.getMockImplementation()!;
  const meLoggedOut = me.getMockImplementation()!;
  afterEach(() => {
    status.mockImplementation(loggedOut);
    me.mockImplementation(meLoggedOut);
  });

  it.each([
    ["the brake (429)", 429],
    ["a server error (500)", 500],
    ["no network", null],
  ])("on %s clears this device, stays on the sign-in screen and says so", async (_, code) => {
    const { ApiError } = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
    const stores = new Set(["balance-api-b1", "balance-static-b1"]);
    vi.stubGlobal("caches", {
      keys: async () => [...stores],
      delete: async (name: string) => stores.delete(name),
    });
    // The server still holds the session: every status read says signed in.
    status.mockImplementation(() => Promise.resolve(signedIn as never));
    me.mockImplementation(() =>
      Promise.resolve({ username: "demo", totp_enabled: true, csrf_token: "csrf-token" }),
    );
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.status?.authenticated).toBe(true));
    client.setQueryData(["accounts"], [{ id: "acc-1" }]);
    logout.mockRejectedValueOnce(
      code === null ? new TypeError("Failed to fetch") : new ApiError(code, "refused"),
    );

    await act(async () => {
      await result.current.logout();
    });

    expect(result.current.status?.authenticated, "the live session must not put the app back").toBe(
      false,
    );
    expect(result.current.signOutUnconfirmed).toBe(true);
    await waitFor(() => expect([...stores]).toEqual(["balance-static-b1"]));
    expect(client.getQueryCache().getAll()).toHaveLength(0);
  });

  it("says nothing after a sign-out the server confirmed", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));

    await act(async () => {
      await result.current.logout();
    });

    expect(result.current.signOutUnconfirmed).toBe(false);
  });

  it("says nothing when the server had already ended the session (sign out everywhere)", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    logout.mockRejectedValueOnce(new TypeError("Failed to fetch"));

    await act(async () => {
      await result.current.logout({ endedOnServer: true });
    });

    expect(result.current.signOutUnconfirmed).toBe(false);
  });

  it("forgets it at the next sign-in", async () => {
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    logout.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await act(async () => {
      await result.current.logout();
    });
    expect(result.current.signOutUnconfirmed).toBe(true);

    act(() => {
      result.current.markAuthenticated("csrf-token", "demo");
    });

    expect(result.current.signOutUnconfirmed).toBe(false);
  });
});

/**
 * A sign-out locks the app again in this tab (#2103). The tab's "unlocked" mark outlived it: after a
 * sign-out the server did not confirm, the session was still valid, so a reload opened the app
 * signed in AND past the app lock, which this tab had been unlocked for before the sign-out.
 */
describe("the app lock after a sign-out (#2103)", () => {
  it.each([
    ["the server confirmed", null],
    ["the server did not confirm", new TypeError("Failed to fetch")],
  ])("is locked again once %s it", async (_, failure) => {
    setAppLockSessionUnlocked(true);
    const { result } = renderHook(() => useAuth(), { wrapper });
    await waitFor(() => expect(result.current.loading).toBe(false));
    if (failure) logout.mockRejectedValueOnce(failure);

    await act(async () => {
      await result.current.logout();
    });

    expect(result.current.signOutUnconfirmed).toBe(failure !== null);
    expect(isAppLockSessionUnlocked()).toBe(false);
  });
});
