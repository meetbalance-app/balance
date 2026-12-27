/**
 * A session that ended while the app was closed leaves no figures on the device (#1763).
 *
 * The query cache is persisted to `localStorage` (`balance-rq-cache`) and the service worker keeps
 * API answers in `balance-api-*`. A sign-out and a 401 under an open app empty both. This covers
 * the start: the provider stack restores the persisted cache, the first session check says "not
 * signed in", and both copies are gone before the sign-in screen appears — so nothing restored
 * from them is drawn, not even after the next sign-in.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import {
  QueryClient,
  dehydrate,
  onlineManager,
  timeoutManager,
  useMutation,
  useQueryClient,
  useQuery,
} from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useEffect } from "react";

const CACHE_KEY = "balance-rq-cache";
const FIGURE = "4321.09";

// The persister saves a second after the change it saves (its throttle, through the query core's
// timeout manager), and the save of a tree that has unmounted still lands: under load the first
// test's figures were written into the second test's store after its purge. A closed page's pending
// save dies with the page, so here each test's does too: the timeouts the query core starts are
// tracked, and those still pending when a test ends are cancelled.
const pendingTimeouts = new Set<ReturnType<typeof setTimeout>>();
timeoutManager.setTimeoutProvider({
  setTimeout: (callback, delay) => {
    const id = setTimeout(() => {
      pendingTimeouts.delete(id);
      callback();
    }, delay);
    pendingTimeouts.add(id);
    return id;
  },
  clearTimeout: (id) => {
    if (id === undefined) return;
    pendingTimeouts.delete(id);
    clearTimeout(id);
  },
  setInterval: (callback, delay) => setInterval(callback, delay),
  clearInterval: (id) => clearInterval(id),
});

const h = vi.hoisted(() => ({
  signedIn: false,
  stores: new Set<string>(),
  // What the sign-in screen found in both stores the first time it was drawn.
  atSignInScreen: [] as { stored: string | null; caches: string[] }[],
  // The provider stack's query client, for the test that has to touch its cache.
  client: null as QueryClient | null,
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/lib/api", () => ({
  abortPendingReads: vi.fn(),
  authApi: {
    status: () =>
      Promise.resolve({
        setup_complete: true,
        authenticated: h.signedIn,
        username: h.signedIn ? "owner" : null,
        totp_enabled: true,
        demo_instance: false,
      }),
    me: () =>
      h.signedIn ? Promise.resolve({ csrf_token: "csrf" }) : Promise.reject(new Error("401")),
    logout: () => Promise.resolve(),
  },
  setCsrfToken: vi.fn(),
  setUnauthorizedHandler: vi.fn(),
}));

vi.mock("@/lib/reader-prefs", () => ({
  syncReaderPrefs: vi.fn(() => Promise.resolve({ adopted: 0, failed: 0 })),
}));

vi.mock("@/components/auth/login-form", async () => {
  const { useAuth } = await import("@/lib/auth/context");
  return {
    LoginForm: () => {
      const { markAuthenticated } = useAuth();
      if (h.atSignInScreen.length === 0) {
        h.atSignInScreen.push({
          stored: window.localStorage.getItem("balance-rq-cache"),
          caches: [...h.stores],
        });
      }
      return (
        <button
          type="button"
          aria-label="Sign in"
          onClick={() => markAuthenticated("csrf", "owner")}
        />
      );
    },
  };
});

vi.mock("@/hooks/use-api", () => ({
  useTriggerSync: vi.fn(() => ({ mutate: vi.fn() })),
}));
vi.mock("@/hooks/use-keyboard-shortcuts", () => ({ useKeyboardShortcuts: vi.fn() }));
vi.mock("@/hooks/use-is-mobile", () => ({ useIsMobile: () => false }));
vi.mock("@/components/auth/setup-form", () => ({ SetupForm: () => <div data-mock="setup" /> }));
vi.mock("@/components/auth/app-lock-gate", () => ({
  AppLockGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock("@/components/layout/header", () => ({ Header: () => <header /> }));
vi.mock("@/components/layout/bottom-nav", () => ({ BottomNav: () => <nav /> }));
vi.mock("@/components/mobile/mobile-shell", () => ({
  MobileAppShell: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock("@/components/command-palette/command-palette", () => ({ CommandPalette: () => null }));
vi.mock("@/components/ui/keyboard-shortcuts-overlay", () => ({
  KeyboardShortcutsOverlay: () => null,
}));

import { AuthGate } from "@/components/auth/auth-gate";
import { useAuth } from "@/lib/auth/context";
import { Providers } from "./providers";

/** A page that draws the net worth from the query cache, and fetches nothing it could finish. */
function Figures() {
  const { data } = useQuery<{ net_worth: number }>({
    queryKey: ["dashboard", "summary"],
    queryFn: () => new Promise(() => {}),
  });
  return <p>{data ? `net worth ${data.net_worth}` : "no figures"}</p>;
}

/** A form that saves an entry, and the way out: offline, the save waits as a paused mutation. */
function OfflineEntry() {
  const { logout } = useAuth();
  const client = useQueryClient();
  useEffect(() => {
    h.client = client;
  }, [client]);
  const save = useMutation<unknown, Error, { amount: string; description: string }>({
    mutationFn: () => new Promise(() => {}),
  });
  return (
    <>
      <button
        type="button"
        aria-label="Save entry"
        onClick={() => save.mutate({ amount: FIGURE, description: "Rent" })}
        data-paused={save.isPaused ? "yes" : "no"}
      />
      <button type="button" aria-label="Sign out" onClick={() => void logout()} />
    </>
  );
}

function renderApp(page: React.ReactNode = <Figures />) {
  return render(
    <Providers>
      <AuthGate>{page}</AuthGate>
    </Providers>,
  );
}

beforeEach(() => {
  h.atSignInScreen = [];
  h.stores = new Set(["balance-api-b1", "balance-static-b1"]);
  // A delete that takes a moment, as Cache Storage's does: a purge that is not awaited before the
  // sign-in screen is drawn shows up as a cache still there.
  vi.stubGlobal("caches", {
    keys: async () => [...h.stores],
    delete: (name: string) =>
      new Promise<boolean>((resolve) => setTimeout(() => resolve(h.stores.delete(name)), 20)),
  });
  // The shape the persister writes: the last session's figures, stored on this device.
  const seed = new QueryClient();
  seed.setQueryData(["dashboard", "summary"], { net_worth: Number(FIGURE) });
  window.localStorage.setItem(
    CACHE_KEY,
    JSON.stringify({
      buster: process.env.NEXT_BUILD_ID ?? "",
      timestamp: Date.now(),
      clientState: dehydrate(seed),
    }),
  );
});

afterEach(() => {
  cleanup();
  onlineManager.setOnline(true);
  for (const id of pendingTimeouts) clearTimeout(id);
  pendingTimeouts.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Providers — the start with a persisted cache", () => {
  it("draws the restored figures while the session is still valid", async () => {
    // The control: the seed above is a cache the app restores, so its absence below is a purge.
    h.signedIn = true;
    renderApp();
    expect(await screen.findByText(`net worth ${FIGURE}`)).toBeInTheDocument();
    expect([...h.stores]).toContain("balance-api-b1");
  });

  it("empties both stores before the sign-in screen when the session is gone", async () => {
    h.signedIn = false;
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const saves = () =>
      setItem.mock.calls.filter(([key]) => key === CACHE_KEY).map(([, value]) => value);
    renderApp();

    fireEvent.click(await screen.findByRole("button", { name: "Sign in" }));

    const [first] = h.atSignInScreen;
    expect(
      first?.stored ?? "",
      "the persisted cache, when the sign-in screen appeared",
    ).not.toContain(FIGURE);
    expect(first?.caches, "the worker's caches, when the sign-in screen appeared").toEqual([
      "balance-static-b1",
    ]);
    // Signed in again: the page mounts, and nothing restored from the old copy is drawn.
    await waitFor(() => expect(screen.getByText("no figures")).toBeInTheDocument());
    expect(screen.queryByText(new RegExp(FIGURE))).not.toBeInTheDocument();
    // The save the signed-in page caused lands a second later, after the purge: wait for it, so
    // the store is read as the persister left it, and no save of this run held the figures.
    await waitFor(() => expect(saves()).not.toHaveLength(0), { timeout: 10_000 });
    expect(saves().filter((value) => value.includes(FIGURE))).toEqual([]);
    expect(window.localStorage.getItem(CACHE_KEY) ?? "").not.toContain(FIGURE);
  });

  it("leaves no entry saved offline on the device after a sign-out", async () => {
    // A transaction entered without a network waits as a paused mutation, its amount among the
    // variables, and the persister kept paused mutations. Clearing the mutation cache announces each
    // removal before the list is emptied, so a snapshot taken in the purge still held the entry, and
    // its save could land a second after the purge had removed the stored copy: the amount outlived
    // the session on the device. No mutation is persisted now, so none is ever saved.
    h.signedIn = true;
    window.localStorage.removeItem(CACHE_KEY);
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const saves = () =>
      setItem.mock.calls.filter(([key]) => key === CACHE_KEY).map(([, value]) => value);
    renderApp(<OfflineEntry />);
    const save = await screen.findByRole("button", { name: "Save entry" });
    // The persister listens only once the restore is done, which can come after the page is drawn,
    // and offline nothing else changes the cache: touch it until it has saved once, so it is
    // listening when the entry is made.
    let touches = 0;
    await waitFor(
      () => {
        h.client?.setQueryData(["touch"], ++touches);
        expect(saves()).not.toHaveLength(0);
      },
      { timeout: 10_000 },
    );

    onlineManager.setOnline(false);
    fireEvent.click(save);
    await waitFor(() => expect(save).toHaveAttribute("data-paused", "yes"));
    // Signed out after the persister has saved since the entry, as someone does who signs out later.
    const listening = saves().length;
    await waitFor(() => expect(saves().length).toBeGreaterThan(listening), { timeout: 10_000 });
    h.signedIn = false;
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await screen.findByRole("button", { name: "Sign in" });

    // The purge's own events are saved a second later: wait for a save after the sign-in screen.
    const before = saves().length;
    await waitFor(() => expect(saves().length).toBeGreaterThan(before), { timeout: 10_000 });
    expect(saves().filter((value) => value.includes(FIGURE))).toEqual([]);
    expect(window.localStorage.getItem(CACHE_KEY) ?? "").not.toContain(FIGURE);
  });
});
